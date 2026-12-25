"""Downloads: only the right song, no asking again and again, and nothing forgotten."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from beets.library import Item, Library

from groovedex import cli, config, discography, fingerprint, hires, missing, soulseek, ui
from groovedex.playlist import Wanted
from groovedex.soulseek import Copy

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
    monkeypatch.setattr(sys, "argv", ["groovedex", "download", "--from", str(mine), "--library", str(root)])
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
    assert agent.startswith("groovedex/") and "@" not in agent


def person_runs(monkeypatch, *words) -> int:
    monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, words)])
    return cli.main()


def test_hiding_a_download_ends_the_daily_search(slskd, library, monkeypatch, capsys):
    root, db, source = library
    albums = [{"id": GROUP, "title": "Showbiz", "kind": "Albums"}]
    discography.download(albums, root, db, [source])  # Nobody shares it.
    assert set(discography.read_looking(db)) == {GROUP}
    assert person_runs(monkeypatch, "download", "--hide", GROUP, "--library", root) == 0
    assert discography.read_looking(db) == {} and discography.read_hidden(db) == {GROUP}
    slskd.searches.clear()
    monkeypatch.setattr(time, "time", lambda now=time.time: now() + 25 * 3600)
    assert discography.repair(root, db, [source]) == 0 and slskd.searches == []
    assert discography.read_hidden(db) == {GROUP}  # The repair does not bring it back,
    discography.download(albums, root, db, [source])  # the person does.
    assert discography.read_hidden(db) == set() and set(discography.read_looking(db)) == {GROUP}
    assert person_runs(monkeypatch, "download", "--hide", "nothing", "--library", root) == 2


def missing_songs(monkeypatch, *titles, error=""):
    rows = "\n".join(f"Muse - Showbiz\t{number}\t{title}\tMuse\tShowbiz\t3:20\trec\tMuse\t\t" for number, title in enumerate(titles, 2))
    monkeypatch.setattr(missing.subprocess, "run", lambda *_, **__: subprocess.CompletedProcess([], 0, rows, error))


def test_one_list_of_missing_songs(slskd, library, tmp_path, monkeypatch, capsys):
    root, db, source = library
    monkeypatch.chdir(tmp_path)
    (tmp_path / "missing.csv").write_text("mine")  # Not groovedex's, though it has that name.
    ours = config.missing_list(db)
    assert person_runs(monkeypatch, "download", "--only=x", "--library", root) == 2  # Nobody has looked yet.
    missing_songs(monkeypatch, "Fillip", "Falling")
    assert person_runs(monkeypatch, "download", "--list", "--library", root, "--no-fingerprint") == 0
    assert "Fillip" in ours.read_text() and "Falling" in ours.read_text() and (tmp_path / "missing.csv").read_text() == "mine"
    missing_songs(monkeypatch, "Fillip", error="Error: no answer")
    assert person_runs(monkeypatch, "download", "--list", "--library", root, "--no-fingerprint") == 1 and "Falling" in ours.read_text()  # A search that failed leaves it.
    missing_songs(monkeypatch, "Fillip")
    assert person_runs(monkeypatch, "download", "--list", "--library", root, "--no-fingerprint", "--live", "-o", tmp_path / "copy.csv") == 0
    assert ours.read_text() == (tmp_path / "copy.csv").read_text() and "Falling" not in ours.read_text()
    site = ui.Site(root, [source], None)
    assert [song["title"] for song in site.wanted()] == ["Fillip"]
    assert person_runs(monkeypatch, "download", "--from", ours, "--library", root) == 1 and len(slskd.searches) >= 1  # Looked for, but nobody shares it.
    assert set(discography.read_looking(db)) == {"Muse / Showbiz / Fillip"}
    missing_songs(monkeypatch)
    assert person_runs(monkeypatch, "download", "--list", "--library", root, "--no-fingerprint") == 0
    assert ours.read_text().count("\n") == 1 and "Track Name" in ours.read_text() and site.wanted() == []  # Looked for, and nothing is missing.


def test_two_marks_at_once_lose_nothing():
    names = [f"Artist - {number}" for number in range(40)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda name: hires.mark([name], True), names))
    assert sorted(hires.recorded_no_hires()) == sorted(names)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda name: hires.mark([name], False), names[1:]))
    assert hires.recorded_no_hires() == names[:1]


def test_an_artist_that_was_opened_is_remembered(library, monkeypatch, capsys):
    root, _, _ = library
    artist = {"id": GROUP, "name": "Muse", "type": "Group", "country": "GB"}
    monkeypatch.setattr(discography, "_get", lambda path, **_: artist)
    monkeypatch.setattr(discography, "albums_by", lambda *_: [])
    person_runs(monkeypatch, "discography", GROUP, "--library", root)
    assert discography.recent_artists() == [{"id": GROUP, "name": "Muse", "details": ["Group", "GB"]}]


@pytest.fixture
def lacks_two(slskd, library, monkeypatch):
    """A library that lacks two songs, and somebody at the terminal who answers with the last of `answers`."""
    from groovedex import ask
    root, db, _ = library
    config.save_user_settings({"library": str(root), "slskd_key": "k"})
    missing_songs(monkeypatch, "Fillip", "Falling")
    asked, answers = [], []
    monkeypatch.setattr(ask, "possible", lambda: bool(answers))
    monkeypatch.setattr("builtins.input", lambda question: asked.append((question, list(slskd.searches))) or answers[-1])
    return slskd, db, asked, answers


def test_download_shows_what_it_found_and_asks(lacks_two, monkeypatch, capsys):
    slskd, db, asked, answers = lacks_two
    answers.append("n")
    assert person_runs(monkeypatch, "download", "--no-fingerprint") == 1
    out = capsys.readouterr().out
    assert "Fillip" in out and "Falling" in out and out.endswith("Nothing downloaded.\n")
    assert [(question.strip(), before) for question, before in asked] == [("Download 2 song(s)? [y/N]", [])] and slskd.searches == []
    answers.append("y")
    slskd.shared = ["Fillip", "Falling"]
    assert person_runs(monkeypatch, "download", "--no-fingerprint") == 0 and sorted(slskd.searches) == ["Falling", "Fillip"]


def test_download_with_yes_leaves_out_what_was_hidden(lacks_two, monkeypatch, capsys):
    slskd, db, asked, _ = lacks_two
    slskd.shared = ["Fillip", "Falling"]
    discography.set_hidden(db, {"Muse / Showbiz / Fillip"}, True)
    assert person_runs(monkeypatch, "download", "--no-fingerprint", "--yes") == 0 and slskd.searches == ["Falling"] and not asked
    assert discography.read_hidden(db) == {"Muse / Showbiz / Fillip"}
    missing_songs(monkeypatch)
    assert person_runs(monkeypatch, "download", "--no-fingerprint", "--yes") == 0 and "Nothing to download" in capsys.readouterr().out


def test_download_only_a_song_of_the_last_search(lacks_two, tmp_path, monkeypatch, capsys):
    slskd, db, asked, _ = lacks_two
    song = "Muse / Showbiz / Fillip"
    assert person_runs(monkeypatch, "download", "--only", song) == 2 and "download --list" in capsys.readouterr().err
    assert person_runs(monkeypatch, "download", "--list", "--no-fingerprint", "--output", tmp_path / "mine.csv") == 0 and slskd.searches == []
    monkeypatch.setattr(missing, "print_missing_tracks", lambda *_, **__: pytest.fail("a new search"))
    slskd.shared = ["Fillip", "Falling"]
    assert person_runs(monkeypatch, "download", "--only", song) == 0 and slskd.searches == ["Fillip"]
    slskd.searches.clear()
    assert person_runs(monkeypatch, "download", "--from", tmp_path / "mine.csv", "--only", "Muse / Showbiz / Falling") == 0
    assert slskd.searches == ["Falling"] and not asked  # The person named them.


def test_download_without_a_terminal_ends_before_the_search(lacks_two, monkeypatch, capsys):
    monkeypatch.setattr(missing, "print_missing_tracks", lambda *_, **__: pytest.fail("a search for nothing"))
    assert person_runs(monkeypatch, "download") == 2
    err = capsys.readouterr().err
    assert "--yes" in err and "--list" in err
    monkeypatch.setattr(soulseek, "connect", lambda: (_ for _ in ()).throw(config.Failed("no key")))
    assert person_runs(monkeypatch, "download", "--yes") == 1 and "no key" in capsys.readouterr().err


def test_repair_says_nothing_if_nothing_is_to_do(lacks_two, monkeypatch, capsys):
    slskd, *_ = lacks_two
    assert person_runs(monkeypatch, "download", "--repair") == 0
    assert capsys.readouterr() == ("", "") and slskd.searches == []


def test_the_albums_that_the_library_lacks(tmp_path, monkeypatch, capfd):
    """Of all artists. One that MusicBrainz does not answer for is named, and the others go on."""
    from requests.exceptions import ConnectionError as NoConnection
    from requests.exceptions import HTTPError
    root, db = tmp_path / "lib", config.organizer_library_db(tmp_path / "lib")
    root.mkdir()
    db.parent.mkdir(parents=True, exist_ok=True)
    config.save_user_settings({"library": str(root)})
    ids = {name: f"{at}c9f1380-2516-4fc9-a3e6-f9f61941d090" for at, name in enumerate(("Air", "Low", "Muse", "Tool"), 1)}
    library = Library(str(db), directory=str(root))
    for name, one in ids.items():
        library.add_album([Item(title="Uno", album="Mine", artist=name, albumartist=name, mb_albumartistid=one, mb_albumartistids=[one], track=1, length=200.0, path=os.fsencode(root / name / "01.flac"))])
    broken: dict[str, Exception] = {}

    def ask_now(path, artist, **_):
        if artist in broken:
            raise broken[artist]
        groups = [{"id": f"{artist[0]}{kind}", "title": title, "primary_type": kind, "first_release_date": "1999"} for kind, title in (("Album", "Mine"), ("Album2", "Other"), ("EP", "Short"), ("Single", "Song"))]
        groups[1]["primary_type"] = "Album"
        return {"release_group_count": 4, "release_groups": groups}
    monkeypatch.setattr(discography, "ask_now", ask_now)

    def lacks(*words):
        code = person_runs(monkeypatch, "discography", "--all", "--json", *words)
        found = [json.loads(line) for line in capfd.readouterr().out.splitlines()]
        return code, [(one["artist"], one["title"]) for one in found[-1]["data"]["albums"]], [one["text"] for one in found if one["type"] == "problem"]
    broken[ids["Low"]] = HTTPError("503")
    assert lacks() == (1, [("Air", "Other"), ("Muse", "Other"), ("Tool", "Other")], ["MusicBrainz: Low"])
    broken.clear()
    assert lacks("--eps", "--singles") == (0, [(name, title) for name in ids for title in ("Other", "Short", "Song")], [])
    # No connection: the others would wait as long. What is saved counts all the same.
    monkeypatch.setattr(discography, "saved", lambda question: None if ids["Muse"] in question or ids["Tool"] in question else (ask_now("", question.partition("artist=")[2][:36]), False) if "release-group" in question else None)
    broken[ids["Muse"]] = NoConnection("off")
    assert lacks() == (1, [("Air", "Other"), ("Low", "Other")], ["MusicBrainz: Muse", "MusicBrainz: Tool"])
