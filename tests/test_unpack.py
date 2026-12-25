"""Zips in a source (007, story 8). Each is the word of a stranger."""

import json
import shutil
import stat
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_groovedex import noise

from groovedex import cli, config, fields, importer, inbox, matches, scan, strays, unpack
from groovedex.config import Failed

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
QUICK = ("--auto", "--as-is", "--no-lyrics", "--no-check")


def make(path: Path, files: dict, **more) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", **more) as file:
        for name, data in files.items():
            file.writestr(name, data)
    return path


def refused(tmp_path, archive: Path) -> str:
    """The reason. Nothing may be left, and nothing may be outside."""
    before = {path for path in tmp_path.rglob("*") if "x.unpacked" not in path.parts}
    with unpack.Space(tmp_path / "x.db") as space:
        with pytest.raises(Failed) as caught:
            space.add(archive)
        assert not list(space.home.iterdir())
    assert before == {path for path in tmp_path.rglob("*") if "x.unpacked" not in path.parts}
    return str(caught.value)


@pytest.mark.parametrize("name", ["../1.flac", "a/../../1.flac", "/tmp/1.flac", "..\\1.flac", "C:\\1.flac", "a/.."])
def test_a_name_that_leads_elsewhere(tmp_path, name):
    assert "another place" in refused(tmp_path, make(tmp_path / "a.zip", {"0.flac": b"", name: b"x"}))


def test_links_and_encrypted_ones(tmp_path):
    link = zipfile.ZipInfo("1.flac")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    assert "a link" in refused(tmp_path, make(tmp_path / "a.zip", {link: b"/etc/passwd"}))
    locked = make(tmp_path / "b.zip", {"1.flac": b"x"})
    data = bytearray(locked.read_bytes())
    data[data.index(b"PK\x01\x02") + 8] |= 1
    locked.write_bytes(data)
    assert scan.zip_songs(locked) == 1 and "encrypted" in refused(tmp_path, locked)


def test_too_many_too_large_and_no_room(tmp_path, monkeypatch):
    archive = make(tmp_path / "a.zip", {f"{n}.flac": b"0" * 1000 for n in range(5)}, compression=zipfile.ZIP_DEFLATED)
    monkeypatch.setattr(unpack, "MAX_FILES", 4)
    assert "more than 4 files" in refused(tmp_path, archive)
    monkeypatch.undo()
    monkeypatch.setattr(unpack, "MAX_BYTES", 4999)
    assert "too large" in refused(tmp_path, archive)
    monkeypatch.undo()
    monkeypatch.setattr(shutil, "disk_usage", lambda _: SimpleNamespace(free=4000))
    assert "not enough space" in refused(tmp_path, archive)


def test_a_zip_that_lies_about_its_size(tmp_path, monkeypatch):
    archive = make(tmp_path / "a.zip", {"1.flac": b"0" * 50_000}, compression=zipfile.ZIP_DEFLATED)
    data = bytearray(archive.read_bytes())
    for mark, at in ((b"PK\x01\x02", 24), (b"PK\x03\x04", 22)):
        start = data.index(mark) + at
        data[start:start + 4] = (10).to_bytes(4, "little")
    archive.write_bytes(data)
    refused(tmp_path, archive)
    # What is written counts, whatever `zipfile` makes of the size.
    monkeypatch.setattr(unpack, "_checked", lambda infos: [(SimpleNamespace(filename="1.flac", file_size=1), ("1.flac",))])
    monkeypatch.setattr(zipfile.ZipFile, "open", lambda *_: open("/dev/zero", "rb"))
    monkeypatch.setattr(unpack, "MAX_BYTES", 3 * unpack.CHUNK)
    assert "larger than it says" in refused(tmp_path, archive)


def test_broken_ones_and_two_files_of_one_name(tmp_path):
    (tmp_path / "a.zip").write_bytes(b"PK no zip")
    assert "cannot be unpacked" in refused(tmp_path, tmp_path / "a.zip") and scan.zip_songs(tmp_path / "a.zip") == 0
    with pytest.warns(UserWarning, match="Duplicate"):
        with zipfile.ZipFile(tmp_path / "b.zip", "w") as file:
            file.writestr("1.flac", b"a")
            file.writestr("1.flac", b"b")
    assert "cannot be unpacked" in refused(tmp_path, tmp_path / "b.zip")
    assert "no songs" in refused(tmp_path, make(tmp_path / "c.zip", {"readme.txt": b""}))


def test_only_music_comes_out_and_nothing_stays(tmp_path):
    archive = make(tmp_path / "Art - Alb.zip", {"Alb/1.flac": b"1", "Alb/cover.jpg": b"2", "Alb/run.exe": b"3", "__MACOSX/Alb/._1.flac": b"4", "Alb/rip.log": b"5"})
    dead = tmp_path / "x.unpacked/dead"
    dead.mkdir(parents=True)
    with unpack.Space(tmp_path / "x.db") as space:
        assert not dead.exists()  # A killed run left it.
        [folder] = space.add(archive)
        assert folder.name == "Alb" and sorted(path.name for path in folder.iterdir()) == ["1.flac", "cover.jpg", "rip.log"]
        with unpack.Space(tmp_path / "x.db"):
            assert folder.exists()  # Another run does not take it away.
    assert not list((tmp_path / "x.unpacked").iterdir())
    with pytest.raises(KeyboardInterrupt), unpack.Space(tmp_path / "x.db") as space:
        space.add(archive)
        raise KeyboardInterrupt
    assert not list((tmp_path / "x.unpacked").iterdir())


@pytest.fixture
def world(tmp_path, monkeypatch, capfd):
    source, root = tmp_path / "in", tmp_path / "lib"
    config.save_user_settings({"library": str(root), "source": str(source)})
    for name, album in (("one/1.flac", "Alb"), ("two/A/1.flac", "First"), ("two/B/1.flac", "Second")):
        noise(tmp_path / name, title=f"Song of {album}", track=1, album=album)
    (tmp_path / "one/rip.log").write_text("log")
    zips = []
    for name, folder in (("Art - Alb", "one"), ("Two", "two")):
        source.mkdir(exist_ok=True)
        zips.append(Path(shutil.make_archive(str(source / name), "zip", tmp_path / folder)))
    db = config.organizer_library_db(root)

    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, arguments), "--json"])
        code = cli.main()
        out, err = capfd.readouterr()
        return code, json.loads(out.splitlines()[-1])["data"] if out else None, out + err
    return SimpleNamespace(source=source, root=root, db=db, zips=zips, run=run, library=lambda: fields.open_library(root, db))


@needs_ffmpeg
def test_a_zip_is_imported_like_a_folder(world):
    one, two = world.zips
    before = {path: path.read_bytes() for path in world.zips}
    rows = {row["path"]: row["state"] for row in world.run("inbox")[1]["folders"]}
    assert rows == {str(one): "new", str(two): "new"}
    [row] = [row for row in inbox.waiting(world.db, [world.source], []) if row["name"] == one.name]
    assert (row["artist"], row["album"], row["tracks"], row["zip"]) == ("Art", "Alb", 1, True)

    code, data, _ = world.run("import", world.source, "--dry-run", *QUICK)
    assert code == 0 and len(data["added"]) == 3 and not world.root.exists()
    code, data, said = world.run("import", world.source, *QUICK)
    assert code == 0 and sorted(album["album"] for album in data["added"]) == ["Alb", "First", "Second"]
    progress = {record["path"] for record in map(json.loads, (line for line in said.splitlines() if line.startswith('{"v"'))) if record["type"] == "progress"}
    assert progress == {str(one), str(two)}  # Never the folder that is gone.
    assert {path: path.read_bytes() for path in world.zips} == before and not list(world.db.with_suffix(".unpacked").iterdir())
    assert {bytes(item["source_path"]).decode() for item in world.library().items()} == {str(one), str(two)}
    [album] = [album for album in world.library().albums() if album.album == "Alb"]
    assert fields.extras(album) == ["rip.log"]
    assert world.run("album", "info", album.items()[0].filepath.parent)[1]["album"]["sources"] == [str(one)]

    # Not offered again, and known as imported.
    assert world.run("inbox")[1]["folders"] == [] and set(inbox.imported(world.db, [world.source])) == set(world.zips)
    assert str(one) in strays.read_contents(importer.contents_path(world.db))
    code, data, _ = world.run("import", world.source, *QUICK)
    assert code == 0 and data["added"] == []
    trashed = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(inbox, "send2trash", lambda path: (trashed.append(path), Path(path).unlink()))
        assert world.run("inbox", "--trash", one, "--yes")[1]["removed"] == [str(one)] and trashed == [one]


@needs_ffmpeg
def test_a_zip_named_by_itself_and_one_that_is_refused(world):
    bad = make(world.source / "bad.zip", {"../1.flac": b"x"})
    code, data, said = world.run("import", bad, *QUICK)
    assert code == 1 and data["added"] == [] and "another place" in said
    assert {row["path"] for row in world.run("inbox")[1]["folders"]} >= {str(bad)}
    code, data, _ = world.run("import", world.source, *QUICK)  # The others go in all the same.
    assert code == 1 and len(data["added"]) == 3
    code, data, _ = world.run("import", world.zips[0], *QUICK, "--force")
    assert code == 0 and len(data["added"]) == 1 and world.zips[0].exists()


@needs_ffmpeg
def test_a_zip_with_a_damaged_song_or_without_a_match(world, monkeypatch):
    one = world.zips[0]
    tested = []
    monkeypatch.setattr(importer, "decode_error", lambda path: tested.append(path) or "cut off")
    code, data, _ = world.run("import", one, *QUICK)
    assert data["skipped"] == [{"folder": str(one), "reason": "damaged", "songs": ["1.flac"]}] and len(tested) == 1
    assert {"path": str(one), "state": "damaged"} in world.run("inbox")[1]["folders"]
    assert world.run("import", one, *QUICK)[1]["skipped"] and len(tested) == 1  # It is the same zip.
    # MusicBrainz cannot be reached here: no match. The log names the zip.
    code, data, _ = world.run("import", one, "--auto", "--damaged", "--no-lyrics", "--no-check")
    assert importer.skipped_albums(world.db.with_suffix(".import.log").read_text()) == [one] and ".unpacked" not in world.db.with_suffix(".import.log").read_text()


@needs_ffmpeg
def test_the_matches_of_a_zip(world, monkeypatch):
    monkeypatch.setattr(matches, "find", lambda items, folders, *_: [])
    monkeypatch.setattr(matches, "load_beets", lambda _: None)
    code, data, _ = world.run("album", "matches", world.zips[0], "--song-list")
    assert code == 0 and "1. Song of Alb - Art" in data["song_list"]


@needs_ffmpeg
def test_a_stop_leaves_nothing(world, monkeypatch):
    def stop(*_, **__):
        assert list(world.db.with_suffix(".unpacked").iterdir())
        raise KeyboardInterrupt
    monkeypatch.setattr(importer, "run_beets", stop)
    code, _, _ = world.run("import", world.source, *QUICK)
    assert code == 130 and not list(world.db.with_suffix(".unpacked").iterdir()) and len(world.run("inbox")[1]["folders"]) == 2
