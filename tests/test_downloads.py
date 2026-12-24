"""Downloads: only the right song, no asking again and again, and nothing forgotten."""

from __future__ import annotations

import json
import os
import sys
import time

import pytest
from beets.library import Item, Library

from tunedex import cli, config, discography, fingerprint, soulseek
from tunedex.playlist import Wanted
from tunedex.soulseek import Copy

GROUP = "1c9f1380-2516-4fc9-a3e6-f9f61941d090"


def copy(filename: str, user: str = "a", seconds: int = 200) -> Copy:
    return Copy(user, filename, 1, 16, 44100, seconds, True, 1)


@pytest.fixture
def slskd(monkeypatch):
    """A slskd whose people share `shared` (titles of Muse - Showbiz); downloads end with `ends`."""
    class Fake(soulseek.Slskd):
        shared: list[str] = []
        ends = "InProgress"
        searches: list[str] = []
        listed: list[dict] = []

        def find(self, artist, words):
            self.searches.append(words)
            return [copy(rf"m\Muse\Showbiz\0{n} {title}.flac", user) for user in "abcdefgh" for n, title in enumerate(self.shared, 1)]

        def transfers(self, timeout=0):
            return list(self.listed)

        def download(self, copies, folder, batch=None):
            self.listed.extend({"id": str(len(self.listed)), "username": one.user, "filename": one.filename, "batchId": batch,
                                "state": self.ends} for one in copies)

        def cancel(self, files):
            pass
    fake = Fake("", "")
    fake.shared, fake.searches, fake.listed = [], [], []
    monkeypatch.setattr(soulseek, "connect", lambda: fake)
    monkeypatch.setattr(discography, "editions", lambda group: (discography.Edition("Showbiz", "Muse", "1999", "CD", 1, (
        discography.Track(1, 1, "Sunburn", 200.0),)),))
    return fake


@pytest.fixture
def library(tmp_path):
    """(library folder, database, source folder), with one album in the library."""
    root = tmp_path / "lib"
    root.mkdir()
    (tmp_path / "src").mkdir()
    (root / "o.flac").touch()
    db = config.organizer_library_db(root)
    db.parent.mkdir(parents=True, exist_ok=True)
    Library(str(db), directory=str(root)).add_album([Item(title="Other", album="Showbiz", artist="Muse", albumartist="Muse", length=200.0,
                                                          path=os.fsencode(root / "o.flac"))])
    return root, db, tmp_path / "src"


@pytest.mark.parametrize("name", [
    "02 You", "02. You", "02 - You", "You", "Radiohead - You", "Radiohead - 02 - You", "Radiohead - Pablo Honey - 02 - You", "1-02 You",
    "A2 You", "A2. You", "CD1-02 You", "Radiohead - 1993 - Pablo Honey - 02 You", "The Radiohead - 02 - You", "02_-_You",
    "02 - Radiohead feat. Someone - You", "Radiohead-Pablo Honey-02-You (Remastered)"])
def test_names_that_are_the_song(name):
    file = copy(rf"m\Radiohead\Pablo Honey (Deluxe)\{name}.flac")
    assert soulseek.choose(Wanted("You", ["Radiohead"], "Pablo Honey", 200.0, ""), [file], set()) == [file]


@pytest.mark.parametrize("name", [
    "02 Thinking of You", "Radiohead - 02 - Thinking of You", "02 (Thinking of) You", "Radiohead - Thinking of - You", "02 Without You",
    "You and You", "Other Band - 02 - You"])
def test_names_that_only_end_like_the_song(name):
    song = Wanted("You", ["Radiohead"], "Pablo Honey", 200.0, "")
    path = rf"m\Radiohead\Pablo Honey\{name}.flac"
    assert soulseek.choose(song, [copy(path)], set()) == []
    # Nor does such a download count as the one of the song.
    assert soulseek.progress(song, [{"filename": path, "state": "InProgress"}]) is None


def test_a_set_of_albums_may_name_itself():
    song = Wanted("Guerrilla Radio", ["Rage Against the Machine"], "The Battle of Los Angeles", 200.0, "")
    name = "Rage Against the Machine_Renegades + The Battle of Los Angeles"
    for folder in ("Rage Against the Machine - Album - Renegades + The Battle of Los Angeles", r"Renegades + The Battle of Los Angeles (2010)\CD 02"):
        file = copy(rf"m\{folder}\{name}_02-02_Guerrilla Radio.flac")
        assert soulseek.choose(song, [file], set()) == [file]
    assert soulseek.choose(song, [copy(rf"m\Other\{name}_02-02_Guerrilla Radio.flac")], set()) == []


def test_the_artist_with_a_guest_is_the_same_artist():
    song = Wanted("DEATHCAMP", ["Tyler, The Creator feat. Cole Alexander"], "Cherry Bomb", 200.0, "")
    file = copy(r"m\Tyler\Cherry Bomb\Tyler, The Creator - 01 - DEATHCAMP.flac")
    assert soulseek.choose(song, [file], set()) == [file]


def test_an_album_that_never_arrives_is_asked_for_hourly(slskd, library):
    root, db, source = library
    slskd.shared, slskd.ends = ["Sunburn"], "Completed, Errored"
    discography.download([{"id": GROUP, "title": "Showbiz", "kind": "Albums"}], root, db, [source])

    def searches(later: float = 0) -> int:
        record = discography.read_record(db)
        record[GROUP][-1]["repaired"] -= later
        discography.record_path(db).write_text(json.dumps(record))
        slskd.searches.clear()
        discography.repair(root, db, [source])
        return len(slskd.searches)
    assert searches() == 1  # The first other copy at once.
    assert searches() == 0 and searches() == 0
    assert searches(later=3601) == 1 and searches() == 0
    assert searches(later=3601) == 1
    assert searches(later=3601) == 0 and searches(later=24 * 3600) == 1  # After three tries once a day.


def a_day_later(db):
    looking = discography.read_looking(db)
    discography.looking_path(db).write_text(json.dumps({name: one | {"last": time.time() - 25 * 3600} for name, one in looking.items()}))


def test_daily_search_keeps_the_songs_of_a_list_of_your_own(slskd, library, tmp_path, monkeypatch):
    root, db, source = library
    mine = tmp_path / "mine.csv"  # Not the missing.csv of the page.
    mine.write_text('"Track Name","Artist Name(s)","Album Name","Duration (ms)"\n"Fillip","Muse","Showbiz","200000"\n"Uno","Muse","Showbiz","200000"\n')
    monkeypatch.setattr(sys, "argv", ["tunedex", "download", str(mine), str(root)])
    cli.main()
    a_day_later(db)
    slskd.searches.clear()
    discography.repair(root, db, [source])
    assert sorted(slskd.searches) == ["Fillip", "Uno"] and len(discography.read_looking(db)) == 2

    # One came in another way, on another album; the other one is shared now.
    Library(str(db), directory=str(root)).add(Item(title="Fillip", album="Best of", artist="Muse", length=201.0, path=b"/x.flac"))
    slskd.shared = ["Uno"]
    a_day_later(db)
    slskd.searches.clear()
    discography.repair(root, db, [source])
    assert slskd.searches == ["Uno"] and discography.read_looking(db) == {}


def test_a_song_of_another_artist_is_not_the_missing_one(tmp_path):
    path = tmp_path / "missing.csv"
    path.write_text('"Track Name","Artist Name(s)","Album Name"\n"Intro","Muse","Greatest Hits"\n')

    def lacks(**tags):
        return len(soulseek.songs_of(path, [Item(title="Intro", album="Greatest Hits", **tags)]))
    assert lacks(artist="Queen", albumartist="Queen") == 1
    assert lacks(artist="Muse", albumartist="Various Artists") == 0 and lacks(artist="Muse feat. X", albumartist="Muse") == 0
    assert lacks(artist="", albumartist="") == 1


def test_acoustid_cannot_hang(monkeypatch, tmp_path):
    asked = {}
    monkeypatch.setattr(fingerprint, "fingerprint", lambda path: (200.0, "x"))
    monkeypatch.setattr(fingerprint.acoustid, "lookup", lambda *args, **options: asked.update(options) or {"results": []})
    fingerprint.recordings(tmp_path / "a.flac")
    assert asked["timeout"] == 15


def test_musicbrainz_is_told_who_asks():
    discography._api.cache_clear()
    agent = discography._api().session.headers["User-Agent"]
    assert agent.startswith("tunedex/") and "@" not in agent
