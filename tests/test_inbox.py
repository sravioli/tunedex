"""`tunedex inbox`: the folders that wait, those taken off the list, and the trash."""

import json
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from beets.library import Item, Library
from test_tunedex import noise

from tunedex import cli, config, discography, importer, inbox, soulseek, strays


@pytest.fixture
def places(tmp_path):
    """(library, database, source) with the album folders A, B, C and D/CD 1, D/CD 2."""
    source = tmp_path / "in"
    for name in ("A", "B", "C", "D/CD 1", "D/CD 2"):
        (source / name).mkdir(parents=True)
        (source / name / "1.flac").touch()
    config.save_user_settings({"library": str(tmp_path / "lib"), "source": str(source)})
    return tmp_path / "lib", config.organizer_library_db(tmp_path / "lib"), source


@pytest.fixture
def tunedex(monkeypatch, capfd):
    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["tunedex", "inbox", *map(str, arguments), "--json"])
        code = cli.main()
        out, err = capfd.readouterr()
        found = [json.loads(line) for line in out.splitlines()]
        return code, found[-1] if found else None, err
    return run


def test_folders_and_their_state(places, tunedex, tmp_path):
    _, db, source = places
    (source / "B/2.flac.part").touch()
    db.with_suffix(".import.log").write_text(f"skip {source}/C\n")
    code, result, _ = tunedex("--hide", source / "A", "--hide", str(source / "D") + "/")
    assert code == 0 and result["command"] == "inbox" and result["data"] == {"changed": [str(source / "A"), str(source / "D")]}
    assert tunedex("--hide", source / "A")[1]["data"] == {"changed": []}  # Already.
    states = {Path(row["path"]).name: row["state"] for row in tunedex()[1]["data"]["folders"]}
    assert states == {"A": "hidden", "B": "downloading", "C": "skipped", "D": "hidden"}
    assert tunedex("--show", source / "A")[1]["data"] == {"changed": [str(source / "A")]}
    assert (source / "A/1.flac").exists() and [folder.name for folder in inbox.hidden_folders(db)] == ["D"]
    (tmp_path / "other/E").mkdir(parents=True)
    (tmp_path / "other/E/1.flac").touch()
    paths = [row["path"] for row in tunedex("--source", tmp_path / "other")[1]["data"]["folders"] if row["state"] == "new"]
    assert paths == [str(tmp_path / "other/E")]


def test_wrong_use_changes_nothing(places, tunedex):
    _, db, source = places
    for words in (("--hide", source / "gone"), ("--hide", source), ("--show", source / "A"), ("--hide", source / "A", "--show", source / "A"),
                  ("--trash", source / "A"), ("--yes",), ("--trash", source.parent, "--yes")):
        code, result, err = tunedex(*words)
        assert (code, result) == (2, None) and err, words
    assert inbox.hidden_folders(db) == [] and (source / "A/1.flac").exists()


def test_trash(places, tunedex, monkeypatch):
    library, db, source = places
    monkeypatch.setattr(discography, "downloads_of", lambda folders, db: {folder.path: f"group {folder.path.name}" for folder in folders})
    trashed = Path(os.environ["XDG_DATA_HOME"], "Trash/files")
    monkeypatch.setattr(inbox, "send2trash", lambda path: (trashed.mkdir(parents=True, exist_ok=True), path.rename(trashed / path.name)))
    code, result, _ = tunedex("--trash", source / "A", "--dry-run")
    assert code == 0 and result["data"] == {"removed": [str(source / "A")], "dry_run": True} and (source / "A").exists()
    with importer.wait_for_lock(config.organizer_data_dir()):  # An import runs: this need not wait for it.
        code, result, _ = tunedex("--trash", source / "A", "--trash", source / "D", "--yes")
    assert code == 0 and result["data"] == {"removed": [str(source / "A"), str(source / "D")], "dry_run": False}
    assert (trashed / "D/CD 1/1.flac").exists() and not (source / "D").exists()
    assert discography.read_hidden(db) == {"group A", "group D"}  # tunedex does not get them again.


@pytest.mark.parametrize("why", ["still downloading", "queue of imports", "other albums"])
def test_what_the_trash_refuses(places, tunedex, why):
    _, db, source = places
    folder = source / "A"
    if why == "still downloading":
        (folder / "2.flac.part").touch()
    elif why == "queue of imports":
        inbox.queue_path(db).write_text(json.dumps([{"tool": "repair", "albums": ["x"]}, {"tool": "import", "folders": [str(source / "B"), str(folder)]}]))
    else:
        (folder / "Inside").mkdir()
        (folder / "Inside/1.flac").touch()
        config.save_user_settings({"source": [str(source), str(folder / "Inside")]})
    code, result, err = tunedex("--trash", folder, "--trash", source / "C", "--yes")
    # Sources in one another are refused before that.
    assert code != 0 and (result is None or why in result["error"]) and (folder / "1.flac").exists() and (source / "C").exists(), err


# ---- The downloads that are imported

@pytest.fixture
def imported(places, monkeypatch):
    """Five folders that beets has read. The library has the songs One, Two and Three; slskd lists all but that of the torrent."""
    library, db, source = places
    listed, removed = [], []

    class Fake(soulseek.Slskd):
        def transfers(self, timeout=0):
            return list(listed)

        def call(self, method, path, body=None, timeout=30):
            removed.append((method, path))
    monkeypatch.setattr(soulseek, "connect", lambda: Fake("", ""))
    trashed = source.parent / "trash"
    trashed.mkdir()
    monkeypatch.setattr(inbox, "send2trash", lambda path: path.rename(trashed / path.name))
    for name in "ABCD":
        shutil.rmtree(source / name)
    items = []
    for at, (folder, title) in enumerate({"one": "One", "two": "Two", "torrent": "Three", "lost": "Lost", "new": "One"}.items(), 1):
        noise(source / folder / f"{title}.flac", seconds=at, title=title)
        if folder != "torrent":
            listed.append({"id": folder, "username": "a b", "filename": rf"m\Art\Alb\{title}.flac", "size": (source / folder / f"{title}.flac").stat().st_size,
                           "state": "Completed, Succeeded", "batchId": folder})
        if folder in ("one", "two", "torrent"):
            path = library / f"{title}.flac"
            library.mkdir(exist_ok=True)
            shutil.copy(source / folder / path.name, path)
            items.append(Item(title=title, artist="Art", albumartist="Art", album="Alb", length=float(at), format="FLAC", path=os.fsencode(path)))
    Library(str(db), directory=str(library)).add_album(items)
    folders = [source / name for name in ("one", "two", "torrent", "lost")]
    strays.remember(db.with_suffix(".state.pickle"), folders)
    strays.write_contents(importer.contents_path(db), {str(folder): strays.folder_files(folder) for folder in folders})
    return SimpleNamespace(library=library, db=db, source=source, listed=listed, removed=removed,
                           there=lambda: sorted(folder.name for folder in source.iterdir()))


def test_clearing_takes_only_what_the_library_has(imported, tunedex):
    assert tunedex("--clear")[0] == 2 and tunedex("--clear", "--hide", imported.source / "one")[0] == 2
    data = {"removed": [str(imported.source / "one"), str(imported.source / "two")], "dry_run": True}
    assert tunedex("--clear", "--dry-run")[1]["data"] == data and len(imported.there()) == 5 and not imported.removed
    assert tunedex("--clear", "--yes")[1]["data"] == data | {"dry_run": False}
    # The song of "lost" is not in the library, "new" was not imported, and no one downloaded the torrent.
    assert imported.there() == ["lost", "new", "torrent"]
    assert imported.removed == [("DELETE", f"transfers/downloads/a%20b/{name}?remove=true") for name in ("one", "two")]
    assert tunedex("--clear", "--yes")[1]["data"] == {"removed": [], "dry_run": False}


def test_clearing_keeps_a_song_whose_file_left_the_library(imported, tunedex):
    (imported.library / "One.flac").unlink()
    assert tunedex("--clear", "--yes")[1]["data"]["removed"] == [str(imported.source / "two")]


def test_a_file_of_another_size_is_not_the_download(imported, tunedex):
    imported.listed[0]["size"] += 1
    assert tunedex("--clear", "--yes")[1]["data"]["removed"] == [str(imported.source / "two")]


def test_who_gave_a_suspect_song_stays_on_the_list(imported, tunedex):
    config.verdicts_path(imported.db).write_text(json.dumps({str(imported.library / "One.flac"): {"stamp": "", "notes": ["stops at 16.0 kHz"], "ok": False, "limit": 0}}))
    assert len(tunedex("--clear", "--yes")[1]["data"]["removed"]) == 2
    assert [path for _, path in imported.removed] == ["transfers/downloads/a%20b/two?remove=true"]  # Or tunedex would ask that person again.


@pytest.mark.parametrize("state", ["InProgress", "Completed, Errored"])
def test_an_album_that_still_lacks_songs_stays(imported, tunedex, state):
    """The record of a download knows its folder and the titles of MusicBrainz, also when the size is another one."""
    imported.listed[0]["size"] += 1
    attempt = {"title": "Alb", "artist": "Art", "live": False, "better": None, "batches": ["one"], "folders": ["one"], "repairs": 0, "repaired": 0,
               "songs": {imported.listed[0]["filename"]: [1, 1, "One", 1.0], r"m\Art\Alb\Four.flac": [1, 2, "Four", 9.0]}}
    discography.record_path(imported.db).write_text(json.dumps({"g": [attempt]}))
    imported.listed.append(imported.listed[0] | {"id": "four", "filename": r"m\Art\Alb\Four.flac", "state": state})
    assert tunedex("--clear", "--yes")[1]["data"]["removed"] == [str(imported.source / "two")]
    del attempt["songs"][r"m\Art\Alb\Four.flac"]
    discography.record_path(imported.db).write_text(json.dumps({"g": [attempt]}))
    assert tunedex("--clear", "--yes")[1]["data"]["removed"] == [str(imported.source / "one")]
    assert discography.read_hidden(imported.db) == {"g"} and imported.removed[-1][1].endswith("/one?remove=true")


def test_clearing_after_an_import(imported, monkeypatch, capsys):
    def finish():
        # The import itself has nothing to do: "new" is not in it.
        return importer.run([imported.source], imported.library, [imported.source / "one"], importer.Options(auto=True), config.organizer_data_dir())
    config.save_user_settings({"slskd_key": "k"})
    monkeypatch.setattr(importer, "lock_library", lambda *_: None)
    assert finish() == 0 and len(imported.there()) == 5  # Off, unless the person turns it on.
    config.save_user_settings({"clear_downloads": "yes"})
    assert finish() == 0 and imported.there() == ["lost", "new", "torrent"] and len(imported.removed) == 2
    monkeypatch.setattr(soulseek, "connect", lambda: (_ for _ in ()).throw(soulseek.SlskdError("off")))
    inbox.clear_after_import(imported.library, imported.db, [imported.source])
    assert "Cannot clear the imported downloads: off" in capsys.readouterr().err
