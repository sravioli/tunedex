"""`groovedex inbox`: the folders that wait, those taken off the list, and the trash."""

import json
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from beets.library import Item, Library
from test_groovedex import noise

from groovedex import cli, config, discography, importer, inbox, soulseek, strays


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
def groovedex(monkeypatch, capfd):
    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["groovedex", "inbox", *map(str, arguments), "--json"])
        code = cli.main()
        out, err = capfd.readouterr()
        found = [json.loads(line) for line in out.splitlines()]
        return code, found[-1] if found else None, err
    return run


def test_folders_and_their_state(places, groovedex, tmp_path):
    _, db, source = places
    (source / "B/2.flac.part").touch()
    db.with_suffix(".import.log").write_text(f"skip {source}/C\n")
    code, result, _ = groovedex("--hide", source / "A", "--hide", str(source / "D") + "/")
    assert code == 0 and result["command"] == "inbox" and result["data"] == {"changed": [str(source / "A"), str(source / "D")]}
    assert groovedex("--hide", source / "A")[1]["data"] == {"changed": []}  # Already.
    states = {Path(row["path"]).name: row["state"] for row in groovedex()[1]["data"]["folders"]}
    assert states == {"A": "hidden", "B": "downloading", "C": "skipped", "D": "hidden"}
    assert groovedex("--show", source / "A")[1]["data"] == {"changed": [str(source / "A")]}
    assert (source / "A/1.flac").exists() and [folder.name for folder in inbox.hidden_folders(db)] == ["D"]
    (tmp_path / "other/E").mkdir(parents=True)
    (tmp_path / "other/E/1.flac").touch()
    paths = [row["path"] for row in groovedex("--source", tmp_path / "other")[1]["data"]["folders"] if row["state"] == "new"]
    assert paths == [str(tmp_path / "other/E")]


def test_wrong_use_changes_nothing(places, groovedex):
    _, db, source = places
    for words in (("--hide", source / "gone"), ("--hide", source), ("--show", source / "A"), ("--hide", source / "A", "--show", source / "A"),
                  ("--trash", source / "A"), ("--yes",), ("--trash", source.parent, "--yes")):
        code, result, err = groovedex(*words)
        assert (code, result) == (2, None) and err, words
    assert inbox.hidden_folders(db) == [] and (source / "A/1.flac").exists()


def test_trash(places, groovedex, monkeypatch):
    library, db, source = places
    monkeypatch.setattr(discography, "downloads_of", lambda folders, db: {folder.path: f"group {folder.path.name}" for folder in folders})
    trashed = Path(os.environ["XDG_DATA_HOME"], "Trash/files")
    monkeypatch.setattr(inbox, "send2trash", lambda path: (trashed.mkdir(parents=True, exist_ok=True), path.rename(trashed / path.name)))
    code, result, _ = groovedex("--trash", source / "A", "--dry-run")
    assert code == 0 and result["data"] == {"removed": [str(source / "A")], "dry_run": True} and (source / "A").exists()
    with importer.wait_for_lock(config.organizer_data_dir()):  # An import runs: this need not wait for it.
        code, result, _ = groovedex("--trash", source / "A", "--trash", source / "D", "--yes")
    assert code == 0 and result["data"] == {"removed": [str(source / "A"), str(source / "D")], "dry_run": False}
    assert (trashed / "D/CD 1/1.flac").exists() and not (source / "D").exists()
    assert discography.read_hidden(db) == {"group A", "group D"}  # groovedex does not get them again.


@pytest.mark.parametrize("why", ["still downloading", "queue of imports", "other albums"])
def test_what_the_trash_refuses(places, groovedex, why):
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
    code, result, err = groovedex("--trash", folder, "--trash", source / "C", "--yes")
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


def test_clearing_takes_only_what_the_library_has(imported, groovedex):
    assert groovedex("--clear")[0] == 2 and groovedex("--clear", "--hide", imported.source / "one")[0] == 2
    data = {"removed": [str(imported.source / "one"), str(imported.source / "two")], "dry_run": True}
    assert groovedex("--clear", "--dry-run")[1]["data"] == data and len(imported.there()) == 5 and not imported.removed
    assert groovedex("--clear", "--yes")[1]["data"] == data | {"dry_run": False}
    # The song of "lost" is not in the library, "new" was not imported, and no one downloaded the torrent.
    assert imported.there() == ["lost", "new", "torrent"]
    assert imported.removed == [("DELETE", f"transfers/downloads/a%20b/{name}?remove=true") for name in ("one", "two")]
    assert groovedex("--clear", "--yes")[1]["data"] == {"removed": [], "dry_run": False}


def test_clearing_keeps_a_song_whose_file_left_the_library(imported, groovedex):
    (imported.library / "One.flac").unlink()
    assert groovedex("--clear", "--yes")[1]["data"]["removed"] == [str(imported.source / "two")]


def test_a_file_of_another_size_is_not_the_download(imported, groovedex):
    imported.listed[0]["size"] += 1
    assert groovedex("--clear", "--yes")[1]["data"]["removed"] == [str(imported.source / "two")]


def test_who_gave_a_suspect_song_stays_on_the_list(imported, groovedex):
    config.verdicts_path(imported.db).write_text(json.dumps({str(imported.library / "One.flac"): {"stamp": "", "notes": ["stops at 16.0 kHz"], "ok": False, "limit": 0}}))
    assert len(groovedex("--clear", "--yes")[1]["data"]["removed"]) == 2
    assert [path for _, path in imported.removed] == ["transfers/downloads/a%20b/two?remove=true"]  # Or groovedex would ask that person again.


@pytest.mark.parametrize("state", ["InProgress", "Completed, Errored"])
def test_an_album_that_still_lacks_songs_stays(imported, groovedex, state):
    """The record of a download knows its folder and the titles of MusicBrainz, also when the size is another one."""
    imported.listed[0]["size"] += 1
    attempt = {"title": "Alb", "artist": "Art", "live": False, "better": None, "batches": ["one"], "folders": ["one"], "repairs": 0, "repaired": 0,
               "songs": {imported.listed[0]["filename"]: [1, 1, "One", 1.0], r"m\Art\Alb\Four.flac": [1, 2, "Four", 9.0]}}
    discography.record_path(imported.db).write_text(json.dumps({"g": [attempt]}))
    imported.listed.append(imported.listed[0] | {"id": "four", "filename": r"m\Art\Alb\Four.flac", "state": state})
    assert groovedex("--clear", "--yes")[1]["data"]["removed"] == [str(imported.source / "two")]
    del attempt["songs"][r"m\Art\Alb\Four.flac"]
    discography.record_path(imported.db).write_text(json.dumps({"g": [attempt]}))
    assert groovedex("--clear", "--yes")[1]["data"]["removed"] == [str(imported.source / "one")]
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


# ---- Damaged songs

@pytest.fixture
def damaged(tmp_path, monkeypatch, capfd):
    """Four albums: a cut FLAC, a cut MP3 on its second disc, one that is fine, and a cut one outside of the sources."""
    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    source, root = tmp_path / "in", tmp_path / "lib"
    config.save_user_settings({"library": str(root), "source": str(source)})
    for name in ("Art/Flac/1.flac", "Art/Flac/2.flac", "Art/Mp3/CD 1/1.mp3", "Art/Mp3/CD 2/2.mp3", "Art/Fine/1.flac", "Far/1.flac"):
        album = name.split("/")[-2] if "Mp3" not in name else "Mp3"
        noise((source if name.startswith("Art") else tmp_path) / name, seconds=3, title=Path(name).stem, track=int(Path(name).stem), album=album)
    for path in (source / "Art/Flac/2.flac", tmp_path / "Far/1.flac"):
        path.write_bytes(path.read_bytes()[:-30000])
    cut = source / "Art/Mp3/CD 2/2.mp3"
    data = bytearray(cut.read_bytes())
    data[-9000:-4000] = b"\xff" * 5000
    cut.write_bytes(data[:-1000])
    tested, decode = [], importer.decode_error
    monkeypatch.setattr(importer, "decode_error", lambda path: tested.append(path.name) or decode(path))

    def run(*arguments):
        tested.clear()
        monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, arguments), "--json"])
        cli.main()
        out, err = capfd.readouterr()
        return json.loads(out.splitlines()[-1])["data"], err
    return SimpleNamespace(source=source, db=config.organizer_library_db(root), far=tmp_path / "Far", run=run, tested=tested, quick=("--as-is", "--no-lyrics", "--no-check"))


def test_a_damaged_song_stays_out(damaged):
    source, db = damaged.source, damaged.db
    flac, mp3 = str(source / "Art/Flac"), str(source / "Art/Mp3")
    left = [{"folder": flac, "reason": "damaged", "songs": ["2.flac"]}, {"folder": mp3, "reason": "damaged", "songs": ["CD 2/2.mp3"]}]
    data, _ = damaged.run("import", source, "--auto", "--dry-run", *damaged.quick)
    assert data["skipped"] == left and not importer.damage_path(db).exists()
    data, said = damaged.run("import", source, "--auto", *damaged.quick)
    assert data["skipped"] == left and [album["album"] for album in data["added"]] == ["Fine"] and len(damaged.tested) == 5
    assert flac in said and "2.flac: " in said and "--damaged" in said
    assert set(importer.read_damage(db)) == {flac, mp3}  # The imported one is done.
    # It stays in the Inbox, and is not read again and again.
    assert damaged.run("import", source, *damaged.quick)[0] == {"added": [], "skipped": left, "videos": [], "dry_run": False} and not damaged.tested
    assert damaged.run("inbox")[0]["folders"] == [{"path": flac, "state": "damaged"}, {"path": mp3, "state": "damaged"}]
    assert (status := damaged.run("status")[0])["damaged"] == 2 and status["waiting"] == status["skipped"] == 0
    rows = inbox.waiting(db, [source], [])
    assert [row["damaged"] for row in rows] == [["2.flac"], ["2.mp3"]]
    # Another copy of the song: only that one is tested.
    noise(source / "Art/Flac/2.flac", seconds=3, title="2", track=2, album="Flac")
    assert [row["damaged"] for row in inbox.waiting(db, [source], [])] == [[], ["2.mp3"]]
    data, _ = damaged.run("import", source, "--auto", *damaged.quick)
    assert [album["album"] for album in data["added"]] == ["Flac"] and damaged.tested == ["2.flac"]
    data, _ = damaged.run("import", source, "--auto", "--damaged", *damaged.quick)
    assert data["skipped"] == [] and [album["album"] for album in data["added"]] == ["Mp3"] and not damaged.tested
    assert importer.read_damage(db) == {} and damaged.run("inbox")[0]["folders"] == []


def test_a_damaged_folder_from_elsewhere_stays_in_the_inbox(damaged):
    """As the hook of qBittorrent brings it."""
    damaged.run("import", damaged.far, "--auto", *damaged.quick)
    assert {"path": str(damaged.far), "state": "damaged"} in damaged.run("inbox")[0]["folders"]
    noise(damaged.far / "1.flac", title="1", track=1, album="Far")
    assert {"path": str(damaged.far), "state": "new"} in damaged.run("inbox")[0]["folders"]


def test_new_songs_that_are_damaged(damaged):
    """beets knows the folder already: it must neither forget it nor take the new song for imported."""
    folder = damaged.source / "Art/Fine"
    damaged.run("import", damaged.source, "--only", folder, "--auto", *damaged.quick)
    shutil.copy(damaged.source / "Art/Flac/2.flac", folder / "2.flac")
    for _ in range(2):
        data, _ = damaged.run("import", damaged.source, "--only", folder, "--auto", *damaged.quick)
        assert [one["songs"] for one in data["skipped"]] == [["2.flac"]]
        assert {"path": str(folder), "state": "damaged"} in damaged.run("inbox")[0]["folders"]


def test_a_release_is_imported_whole_or_not(damaged, monkeypatch):
    monkeypatch.setattr(importer, "run_beets", lambda *_, **__: pytest.fail("the fine folder is not that release"))
    data, _ = damaged.run("import", damaged.source, "--only", damaged.source / "Art/Flac", "--only", damaged.source / "Art/Fine", "--release", "1c9f1380-2516-4fc9-a3e6-f9f61941d090")
    assert {Path(one["folder"]).name: one["songs"] for one in data["skipped"]} == {"Flac": ["2.flac"], "Fine": []}


# ---- Loose songs, and folders with songs of several albums

@pytest.fixture
def mixed(damaged):
    """In a source: an album folder, loose songs beside it, and a folder with songs of three albums."""
    shutil.rmtree(damaged.source)
    source = damaged.source
    noise(source / "Art/Fine/1.flac", title="Uno", track=1, album="Fine")
    noise(source / "Art/2.flac", title="Due", track=2, album="Fine")
    noise(source / "single.mp3", title="Lonely", track=1, album="Lonely")
    for n, album in enumerate(("Red", "Green", "Blue"), 1):
        noise(source / f"Mixed/{n}.flac", title=f"Of {album}", track=1, album=album)
    return damaged


def test_loose_songs_beside_folders(mixed, monkeypatch, tmp_path):
    source, db, single = mixed.source, mixed.db, mixed.source / "single.mp3"
    assert {row["path"] for row in mixed.run("inbox")[0]["folders"]} == {str(source / name) for name in ("Art/Fine", "Art/2.flac", "single.mp3", "Mixed")}
    [row] = [row for row in inbox.waiting(db, [source], []) if "Fine" in row["name"]]
    assert row["folders"] == [str(source / "Art/Fine"), str(source / "Art/2.flac")] and row["tracks"] == 2  # It belongs to that album.
    # Still on its way, hidden, shown again.
    part = source / "single.mp3.part"
    part.touch()
    assert {"path": str(single), "state": "downloading"} in mixed.run("inbox")[0]["folders"]
    part.unlink()
    mixed.run("inbox", "--hide", single)
    assert {"path": str(single), "state": "hidden"} in mixed.run("inbox")[0]["folders"]
    mixed.run("inbox", "--show", single)

    before = single.read_bytes()
    data, _ = mixed.run("import", source, "--only", source / "Art/Fine", "--only", single, "--auto", *mixed.quick)
    assert {album["album"] for album in data["added"]} == {"Fine", "Lonely"} and single.read_bytes() == before
    assert {row["path"] for row in mixed.run("inbox")[0]["folders"]} == {str(source / "Art/2.flac"), str(source / "Mixed")}
    # Now its album is in the library: it joins it, and so there is still one.
    [row] = [row for row in inbox.waiting(db, [source], strays.library_albums(db, tmp_path / "lib")) if row["name"] == "2.flac"]
    assert row["joins"] == "Art – Fine"
    mixed.run("import", source / "Art/2.flac", "--auto", *mixed.quick)
    songs = sorted((item.album, item.track, item.album_id) for item in Library(str(db), directory=str(tmp_path / "lib")).items())
    assert [song[:2] for song in songs] == [("Fine", 1), ("Fine", 2), ("Lonely", 1)] and songs[0][2] == songs[1][2]
    assert mixed.run("import", source, "--only", single, "--auto", *mixed.quick)[0]["added"] == []  # Known.

    trashed = []
    monkeypatch.setattr(inbox, "send2trash", lambda path: (trashed.append(path), path.unlink()))
    assert mixed.run("inbox", "--trash", single, "--yes")[0]["removed"] == [str(single)] and trashed == [single]


def test_a_damaged_loose_song(mixed, monkeypatch):
    single = mixed.source / "single.mp3"
    monkeypatch.setattr(importer, "decode_error", lambda _: "cut off")
    data, said = mixed.run("import", single, "--auto", *mixed.quick)
    assert data["skipped"] == [{"folder": str(single), "reason": "damaged", "songs": ["single.mp3"]}] and "single.mp3: cut off" in said
    assert {"path": str(single), "state": "damaged"} in mixed.run("inbox")[0]["folders"]


def test_a_song_that_comes_beside_an_imported_folder(tmp_path):
    """Its folder counts as imported, but this song was not in it then."""
    folder, db = tmp_path / "in/Art", tmp_path / "x.db"
    (folder / "Album").mkdir(parents=True)
    for name in ("1.flac", "Album/1.flac"):
        (folder / name).touch()
    strays.remember(db.with_suffix(".state.pickle"), [folder])
    strays.write_contents(importer.contents_path(db), {str(folder): ["1.flac"]})
    (folder / "2.flac").touch()
    waiting = importer.pending_albums([folder / "1.flac", folder / "2.flac"], db)[1]
    assert waiting == [folder / "2.flac"]


def test_a_folder_with_songs_of_three_albums(mixed, monkeypatch):
    source, db, folder = mixed.source, mixed.db, mixed.source / "Mixed"
    (folder / "rip.log").write_text("of which?")
    assert {row["name"]: row["albums"] for row in inbox.waiting(db, [source], [])}["Mixed"] == 3
    data, _ = mixed.run("import", folder, "--auto", "--by-tags", "--dry-run", *mixed.quick)
    assert len(data["added"]) == 3
    # Without a match for them, the folder waits, not its songs. MusicBrainz cannot be reached here.
    mixed.run("import", folder, "--auto", "--by-tags", "--no-lyrics", "--no-check")
    assert importer.skipped_albums(db.with_suffix(".import.log").read_text()) == [folder]
    data, _ = mixed.run("import", folder, "--auto", "--by-tags", *mixed.quick)
    assert sorted(album["album"] for album in data["added"]) == ["Blue", "Green", "Red"]
    assert str(folder) not in {row["path"] for row in mixed.run("inbox")[0]["folders"]} and folder in inbox.imported(db, [source])
    monkeypatch.setattr(sys, "argv", ["groovedex", "import", str(folder), "--by-tags", "--release", "1c9f1380-2516-4fc9-a3e6-f9f61941d090"])
    assert cli.main() == 2
