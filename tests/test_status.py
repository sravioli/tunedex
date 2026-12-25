"""`groovedex status`: what needs attention, from the saved records alone."""

import json
import os
import socket
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest
from beets.library import Item, Library

from groovedex import cli, config, discography, soulseek
from groovedex.playlist import Wanted

ALBUM, OTHER, THIRD, FOURTH = (f"1c9f1380-2516-4fc9-a3e6-f9f61941d09{n}" for n in range(4))


@pytest.fixture
def status(tmp_path, monkeypatch, capfd):
    """Runs `groovedex status`. Returns its code, its data and its text. The network and slskd are out of reach."""
    def no(*_, **__):
        pytest.fail("status asks nobody")
    monkeypatch.setattr(socket.socket, "connect", no)
    monkeypatch.setattr(soulseek, "connect", no)
    monkeypatch.setattr(discography, "editions", no)
    config.save_user_settings({"library": str(tmp_path / "lib"), "source": [str(tmp_path / "in"), str(tmp_path / "usb")], "slskd_key": "k"})

    def run(*arguments):
        found = []
        for more in ((), ("--json",)):
            monkeypatch.setattr(sys, "argv", ["groovedex", "status", *map(str, arguments), *more])
            code = cli.main()
            found.append(capfd.readouterr())
        return code, json.loads(found[1].out)["data"] if found[1].out else None, "".join(found[0])
    return run


def song(root: Path, title: str, **fields) -> Item:
    return Item(title=title, artist="Muse", albumartist="Muse", album="Showbiz", length=200.0, format="FLAC", bitdepth=16, samplerate=44100,
                path=os.fsencode(root / f"{title}.flac"), **fields)


@pytest.fixture
def filled(tmp_path):
    """Something of each kind, with what must not count next to it."""
    root, source = tmp_path / "lib", tmp_path / "in"
    root.mkdir()
    (tmp_path / "usb").mkdir()
    for name in ("New", "Newer", "Skipped", "Hidden", "Coming"):
        (source / "Muse" / name).mkdir(parents=True)
        (source / "Muse" / name / "1.flac").touch()
    (source / "Muse/Coming/2.flac.part").touch()
    db = config.organizer_library_db(root)
    library = Library(str(db), directory=str(root))
    library.add_album([song(root, title, mb_releasegroupid=ALBUM) for title in ("Sunburn", "Uno", "Fake", "Fine")])
    db.with_suffix(".import.log").write_text(f"skip {source}/Muse/Skipped\n")
    config.verdicts_path(db).write_text(json.dumps({
        str(root / f"{title}.flac"): {"stamp": "", "notes": ["bad"], "ok": ok} for title, ok in (("Fake", False), ("Fine", True), ("Gone", False))}))
    listed = config.missing_list(db)
    listed.parent.mkdir()
    listed.write_text('"Track Name","Artist Name(s)","Album Name"\n"Uno","Muse","Showbiz"\n"Lost","Muse","Showbiz"\n"Rare","Muse","Showbiz"\n')
    discography.set_hidden(db, {str(source / "Muse/Hidden"), "Muse / Showbiz / Off", THIRD}, True)
    asked = {title: vars(Wanted(title, ["Muse"], "Showbiz", 200.0, "")) for title in ("Rare", "Uno", "Off", "Elsewhere")}
    looking = {f"Muse / Showbiz / {title}": {"title": title, "artist": "Muse", "album": "Showbiz", "song": wanted, "last": 0}
               for title, wanted in asked.items()}  # Uno has come since, Off is hidden, Elsewhere was in a file of the person.
    looking |= {group: {"title": "T", "artist": "Muse", "live": False, "last": 0} for group in (ALBUM, OTHER, THIRD)}  # The first one has come since.
    discography.looking_path(db).write_text(json.dumps(looking))

    def attempt(title, repairs, better=None, **more):
        return {"title": "T", "artist": "Muse", "live": False, "better": better, "songs": {f"m\\{title}.flac": [1, 1, title, 200.0]},
                "batches": [], "repairs": repairs, "repaired": 0, "folders": ["New"]} | more
    discography.record_path(db).write_text(json.dumps({
        FOURTH: [attempt("Gone", 1)],  # Asked for again, and not here: the one that counts.
        ALBUM: [attempt("Uno", 2)],  # In the library now.
        f"{FOURTH[:-1]}4": [attempt("Gone", 0)],  # On its way.
        f"{FOURTH[:-1]}5": [attempt("Gone", 1, settled=True)],
        f"{FOURTH[:-1]}6": [attempt("1", 1)],  # In a source.
        THIRD: [attempt("Gone", 1)]}))
    return root, source, db


def test_six_parts_and_a_command_for_each(status, filled):
    code, data, text = status()
    assert code == 0 and data == {"waiting": 2, "skipped": 1, "damaged": 0, "missing": 2, "suspect": 1, "failed_downloads": 4, "new_releases": None, "auto": False}
    for number, words in (("2", "groovedex inbox"), ("1", "groovedex import --skipped"), ("2", "groovedex download"),
                          ("1", "groovedex download --suspects"), ("4", "groovedex download --repair"), ("off", "groovedex auto --on")):
        assert any(number in line and line.endswith(words) for line in text.splitlines()), (words, text)


def test_nothing_to_do(status, tmp_path):
    for name in ("lib", "in", "usb"):
        (tmp_path / name).mkdir()
    code, data, text = status()
    assert code == 0 and data == {"waiting": 0, "skipped": 0, "damaged": 0, "missing": None, "suspect": 0, "failed_downloads": 0, "new_releases": None, "auto": False}
    assert "Nobody has looked" in text and "groovedex download --list" in text and "drive" not in text
    listed = config.missing_list(config.organizer_library_db(tmp_path / "lib"))
    listed.parent.mkdir()
    listed.write_text('"Track Name","Artist Name(s)","Album Name"\n')
    assert status()[1]["missing"] == 0


def test_the_automatic_import(status, tmp_path, monkeypatch):
    monkeypatch.setattr(cli.auto, "is_on", lambda: True)
    code, data, text = status()
    assert code == 0 and data["auto"] is True and "groovedex auto --off" in text


def test_a_drive_that_is_not_connected(status, filled, tmp_path):
    root, source, _ = filled
    root.rename(tmp_path / "away")
    source.rename(tmp_path / "away-too")
    code, data, text = status()
    assert code == 0 and data["suspect"] == 1 and data["missing"] == 2 and data["waiting"] == 0
    assert all(f"{folder} is not there" in text for folder in (root, source)) and not root.exists()


def test_nothing_set_up(status):
    config.CONFIG_PATH.unlink()
    code, data, text = status()
    assert code == 2 and data is None and "groovedex setup" in text


def test_1000_albums(status, tmp_path):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    Library(str(db), directory=str(root))._close()
    with closing(sqlite3.connect(db)) as database:
        database.executemany("INSERT INTO albums (id, albumartist, album, mb_releasegroupid, added) VALUES (?, ?, ?, ?, 1)", [
            (number, f"Artist {number % 200}", f"Album {number}", f"{number:08d}{ALBUM[8:]}") for number in range(1, 1001)])
        database.executemany("INSERT INTO items (album_id, path, title, artist, albumartist, album, track, tracktotal, length, format, bitdepth, samplerate) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, 13, 200, 'FLAC', 16, 44100)", [
                                 (album, f"{album}/{track}.flac".encode(), f"Song {track}", *[f"Artist {album % 200}"] * 2, f"Album {album}", track)
                                 for album in range(1, 1001) for track in range(1, 13)])
        database.commit()
    config.verdicts_path(db).write_text(json.dumps({
        str(root / f"{album}/{track}.flac"): {"stamp": "", "notes": ["bad"] if track == 1 else [], "ok": False} for album in range(1, 1001) for track in range(1, 13)}))
    listed = config.missing_list(db)
    listed.parent.mkdir()
    listed.write_text('"Track Name","Artist Name(s)","Album Name"\n' + "".join(f'"Song 13","Artist {album % 200}","Album {album}"\n' for album in range(1, 1001)))
    discography.record_path(db).write_text(json.dumps({f"{number:08d}{ALBUM[8:]}": [{
        "title": "T", "live": False, "better": None, "songs": {"13.flac": [1, 13, "Song 13", 200.0]}, "batches": [], "repairs": 1, "repaired": 0}]
        for number in range(1, 101)}))
    start = time.monotonic()
    data = status()[1]  # Runs it twice.
    assert data == {"waiting": 0, "skipped": 0, "damaged": 0, "missing": 1000, "suspect": 1000, "failed_downloads": 100, "new_releases": None, "auto": False}
    assert (time.monotonic() - start) / 2 < 1.5  # And half a second to start Python.
