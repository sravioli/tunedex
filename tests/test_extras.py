"""What lies beside the songs comes along, and follows the album (007, story 8)."""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_groovedex import noise

from groovedex import care, cli, config, fields, importer, replaced

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
QUICK = ("--auto", "--as-is", "--no-lyrics", "--no-check")
NAMES = ["booklet.pdf", "notes.txt", "rip.1.log", "rip.cue", "rip.log", "Scans/back.jpg", "Scans/list.m3u"]


def make(tmp_path, monkeypatch, capfd):
    source, root = tmp_path / "in", tmp_path / "lib"
    config.save_user_settings({"library": str(root), "source": str(source)})
    db = config.organizer_library_db(root)

    def run(*arguments, code=0):
        monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, arguments), "--json"])
        ended = cli.main()
        out, err = capfd.readouterr()
        assert ended == code, err
        return json.loads(out.splitlines()[-1])["data"] if out else err

    def album():
        return fields.open_library(root, db).albums().get()

    def home() -> Path:
        return Path(os.fsdecode(album().item_dir()))

    def here() -> list[str]:
        """What the album says it has: all of it must be there, and nothing else but songs."""
        names, folder = fields.extras(album()), home()
        assert set(names) == {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file() and path.suffix != ".flac"}
        assert care.leftovers(root, db) == [] and len([path for path in root.rglob("*") if path.is_file()]) == len(names) + len(album().items())
        return sorted(names, key=str.lower)
    return SimpleNamespace(source=source, root=root, db=db, run=run, album=album, home=home, here=here, kept=replaced.replaced_dir(db))


@pytest.fixture
def world(tmp_path, monkeypatch, capfd):
    """An album of two discs with a log for each, a booklet above them, and what stays behind."""
    here = make(tmp_path, monkeypatch, capfd)
    folder = here.source / "Art/Alb"
    for disc in (1, 2):
        noise(folder / f"CD {disc}/1.flac", title=f"Song {disc}", track=1, disc=disc)
        (folder / f"CD {disc}/rip.log").write_text(f"log {disc}")
    (folder / "Scans/deep").mkdir(parents=True)
    for name in ("booklet.pdf", "notes.txt", "CD 1/rip.cue", "Scans/back.jpg", "Scans/list.m3u", "Scans/setup.exe", "cover.png", "x.sfv", ".hidden.txt", "Other/a.jpg"):
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(name)
    (tmp_path / "secret.txt").write_text("secret")
    (folder / "link.txt").symlink_to(tmp_path / "secret.txt")
    here.folder = folder
    return here


def contents(folder: Path) -> dict:
    return {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def test_what_comes_along_and_where_it_goes(world):
    before = contents(world.source)
    world.run("import", world.source, *QUICK)
    assert contents(world.source) == before
    assert world.here() == NAMES
    assert {(world.home() / name).read_text() for name in ("rip.log", "rip.1.log")} == {"log 1", "log 2"}
    assert world.run("album", "info", world.home())["album"]["extras"] == fields.extras(world.album())
    # The same again: nothing twice. The better copy brings one more, and takes over what the old one had.
    (world.folder / "more.txt").write_text("more")
    world.run("import", world.source, *QUICK, "--force")
    names = sorted([*NAMES, "more.txt"], key=str.lower)
    assert world.here() == names
    better = world.source / "Art/Better"
    for disc in (1, 2):
        noise(better / f"{disc}.flac", 24, title=f"Song {disc}", track=1, disc=disc)
    (better / "notes.txt").write_text("other notes")
    world.run("import", world.source, *QUICK)
    assert {item.bitdepth for item in world.album().items()} == {24} and world.here() == sorted([*names, "notes.1.txt"], key=str.lower)

    # A change by hand, and a match of the songs that are here (`import -L`), give the folder another name.
    old = world.home()
    world.run("album", "edit", old, "album=Else")
    assert world.home() != old and not old.exists() and len(world.here()) == 9
    old = world.home()
    library = fields.open_library(world.root, world.db)
    for item in library.items():
        item["album"], item["edited"] = "Third", ""
        item.store()
        item.write()
    album = library.albums().get()
    album["album"] = "Third"
    album.store()
    settings = config.write_config(world.root, world.db, rematch=True, as_is=True)
    assert importer.run_beets([*config.BEET, "-c", str(settings), "import", "-L", f"id:{album.id}"]) == 0
    assert world.home() != old and not old.exists() and len(world.here()) == 9

    # Out of the library, and back.
    old, names = world.home(), world.here()
    world.run("album", "remove", old, "--yes")
    assert not old.exists() and world.album() is None
    listed = world.run("replaced")
    assert len(listed["extras"]) >= 9 and not set(listed["extras"]) & set(listed["files"])
    place = old.relative_to(world.root)
    assert len(world.run("replaced", "--restore", place)["restored"]) == 11
    assert world.home() == old and world.here() == names and not (world.kept / place).exists()


def test_an_extra_without_its_album_stays(world):
    world.run("import", world.source, *QUICK)
    place = world.home().relative_to(world.root)
    world.run("album", "remove", world.home(), "--yes")
    assert world.run("replaced", "--restore", place / "notes.txt", code=1)["restored"] == [] and (world.kept / place / "notes.txt").exists()
    assert world.run("replaced", "--delete", place / "notes.txt", "--yes")["deleted"] == [str(place / "notes.txt")]
    assert not (world.kept / place / "notes.txt").exists()


def test_a_move_takes_them_out_of_the_source(world):
    world.run("import", world.source, *QUICK, "--move")
    assert world.here() == NAMES and (world.folder / "cover.png").exists()
    assert not [name for name in NAMES if (world.folder / name).exists()]


@pytest.mark.skipif(not os.access("/dev/shm", os.W_OK), reason="needs a disk without reflinks")
def test_a_disk_without_reflinks(monkeypatch, capfd):
    with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
        world = make(Path(folder), monkeypatch, capfd)
        noise(world.source / "Art/Alb/1.flac", title="One", track=1)
        (world.source / "Art/Alb/rip.log").write_text("log")
        world.run("import", world.source, *QUICK)
        assert world.here() == ["rip.log"]
