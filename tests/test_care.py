"""Files that belong to nothing, and sound that another program changed (007, story 7)."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from beets.library import Item, Library
from mediafile import Image, MediaFile
from PIL import Image as Picture
from test_groovedex import library_item, noise

from groovedex import albums, backup, care, check, cli, config, follow, replaced

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


@pytest.fixture
def groovedex(monkeypatch, capfd):
    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, arguments), "--json"])
        code = cli.main()
        out, err = capfd.readouterr()
        found = [json.loads(line) for line in out.splitlines()]
        return code, found[-1]["data"] if found else None, err
    return run


# ---- Leftovers

@pytest.fixture
def shelf(tmp_path):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    config.save_user_settings({"library": str(root), "source": str(root / "in")})
    library = Library(str(db), directory=str(root))
    album = library.add_album([library_item(root, "Art/Alb/1.flac", album="Alb")])
    album.artpath = os.fsencode(root / "Art/Alb/cover.jpg")
    album["extras"] = json.dumps(["booklet.pdf", "scans/back.jpg"])
    album.store()
    library.add_album([library_item(root, "Art/Bare/1.mp3", album="Bare")])
    return root, db


LEFT = ["Art/Alb/booklet.txt", "Art/Alb/cover.1.jpg", "Art/Alb/folder.jpg", "Art/Bare/back.jpg", "Empty/scans/back.jpg", "list.csv", "notes.txt"]
STAYS = ["Art/Alb/cover.jpg", "Art/Alb/booklet.pdf", "Art/Alb/scans/back.jpg", "Art/Alb/1.lrc", "Art/Alb/unknown.flac", "Art/Alb/other.DSF", "Art/Alb/2.flac.part",
         "Art/Bare/Folder.JPG", "Mine.m3u8", "Art/Mine.M3U", ".hidden", ".stfolder/x", "Art/._1.flac", "Thumbs.db", "Art/@eaDir/x.jpg", "Trip - missing.csv",
         "Other/Strange/CD 1/1.flac", "Other/Strange/CD 1/scans/back.jpg", "Other/Strange/cover.jpg", "in/Alb/cover.jpg"]


@pytest.fixture
def full(shelf):
    root, _ = shelf
    for name in (*LEFT, *STAYS):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(name)
    (root / "Trip - missing.csv").write_text("https://open.spotify.com/track/1\n")
    return shelf


def test_what_belongs_to_nothing(full, tmp_path):
    root, db = full
    assert [str(path.relative_to(root)) for path in care.leftovers(root, db)] == LEFT
    assert care.leftovers(root, tmp_path / "none.db") == []


def test_the_data_of_groovedex_may_be_in_the_library(shelf, tmp_path):
    db = tmp_path / "all.db"
    Library(str(db), directory=str(config.organizer_data_dir().parent))
    (config.organizer_data_dir() / "x.json").touch()
    assert not [path for path in care.leftovers(config.organizer_data_dir().parent, db) if path.is_relative_to(config.organizer_data_dir())]


def test_cleaning(full, groovedex, monkeypatch, tmp_path):
    root, _ = full
    trash = []

    def to_trash(path):
        if path.name == "notes.txt":
            raise PermissionError("no trash there")
        trash.append(str(path.relative_to(root)))
        path.rename(tmp_path / str(len(trash)))
    monkeypatch.setattr(care, "send2trash", to_trash)
    for words in (("--clean",), ("--yes",), ("--clean", "--fast"), ("--dry-run",)):  # Nobody can answer, or wrong use.
        assert groovedex("check", *words)[0] == 2, words
    code, data, _ = groovedex("check", "--clean", "--dry-run")
    assert (code, data) == (0, {"removed": [str(root / name) for name in LEFT], "dry_run": True}) and not trash
    code, data, _ = groovedex("check", "--clean", "--yes")
    assert code == 1 and data["removed"] == [str(root / name) for name in LEFT[:-1]] and trash == LEFT[:-1]
    assert all((root / name).exists() for name in (*STAYS, "notes.txt", "Art/Alb/1.flac", "Art/Bare/1.mp3"))
    (root / "notes.txt").unlink()
    assert groovedex("check", "--clean", "--yes")[:2] == (0, {"removed": [], "dry_run": False})


def test_no_is_no(full, monkeypatch, capsys):
    root, db = full
    monkeypatch.setattr(care.ask, "possible", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "")
    monkeypatch.setattr(care, "send2trash", lambda path: pytest.fail("not asked for"))
    with pytest.raises(care.ask.Declined):
        care.clean(root, db, config.organizer_data_dir(), yes=False, dry_run=False)
    assert str(root / "notes.txt") in capsys.readouterr().out  # The person sees them before the question.


def test_the_check_names_them(full, groovedex):
    _, data, _ = groovedex("check", "--fast")
    assert [one["path"] for one in data["warnings"] if one["kind"] == check.LEFT] == LEFT


# ---- Sums

@needs_ffmpeg
@pytest.mark.parametrize("kind", ["flac", "mp3", "m4a", "opus"])
def test_a_sum_is_of_the_sound_alone(tmp_path, kind):
    song, other = tmp_path / f"1.{kind}", tmp_path / f"2.{kind}"
    if kind in ("flac", "mp3"):
        noise(song)
        noise(other, seconds=2)
    else:
        for path, seconds in ((song, 1), (other, 2)):
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=d={seconds}", str(path)], check=True)
    before = care.sound(song)
    Picture.new("RGB", (400, 400), "red").save(tmp_path / "c.png")
    tags = MediaFile(song)
    tags.update({"title": "Other", "lyrics": "[00:01.00] La\n" * 500, "rg_track_gain": -3.0, "images": [Image((tmp_path / "c.png").read_bytes())]})
    tags.save()
    assert before and care.sound(song) == before != care.sound(other)
    song.write_bytes(b"no music")
    assert care.sound(song) is None is care.sound(tmp_path / "gone.mp3")


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    config.save_user_settings({"library": str(root)})
    for number, name in enumerate(("1.flac", "2.mp3"), 1):
        noise(root / "Art/Alb" / name, title=f"Song {number}", track=number)
    Library(str(db), directory=str(root)).add_album([Item.from_path(os.fsencode(path)) for path in sorted((root / "Art/Alb").iterdir())])

    def changed():
        found = []
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(check.records, "data", lambda **values: found.extend(values.get("warnings", ())))
            check.check_tracks(root)
        return [one["path"] for one in found if one["kind"] == check.FOREIGN]
    return SimpleNamespace(root=root, db=db, folder=root / "Art/Alb", changed=changed, library=lambda: Library(str(db), directory=str(root)),
                           sums=lambda: json.loads(care.sums_path(db).read_text()))


@needs_ffmpeg
def test_sound_of_another_program(world, groovedex, capfd):
    assert world.changed() == [] and len(world.sums()) == 2  # The first check takes them down.
    tags = MediaFile(world.folder / "2.mp3")
    tags.title = "By hand"
    tags.save()
    assert world.changed() == []
    for name in ("1.flac", "2.mp3"):
        noise(world.folder / name, seconds=2)
    assert world.changed() == ["Art/Alb/1.flac", "Art/Alb/2.mp3"] == world.changed()  # Until the person has said something.
    capfd.readouterr()
    assert groovedex("check", "--fine", "Art/Alb/2.mp3")[1] == {"changed": [str(world.folder / "2.mp3")]}
    assert groovedex("check", "--fine", world.folder / "2.mp3")[1] == {"changed": []}
    assert world.changed() == ["Art/Alb/1.flac"]


@needs_ffmpeg
def test_what_groovedex_exchanges_is_not_foreign(world):
    world.changed()
    old = world.folder / "1.flac"
    # An upgrade at the same place. Even with the old date: the song has left the library.
    replaced.keep(old, world.root, replaced.replaced_dir(world.db))
    assert list(world.sums()) == [str(world.folder / "2.mp3")]
    noise(old, seconds=2, title="Song 1", track=1)
    assert world.changed() == [] and len(world.sums()) == 2
    # The way back keeps the date.
    assert albums.manage_replaced(world.root, world.db, config.organizer_data_dir(), [Path("Art/Alb/1.flac")], [], yes=True) == 0
    assert MediaFile(old).length < 1.5 and world.changed() == []
    # Another date: a song that was removed and imported again without groovedex's own removal.
    item = next(item for item in world.library().items() if item.filepath == old)
    item.added += 5
    item.store()
    noise(old, seconds=2)
    assert world.changed() == []
    noise(old)
    assert world.changed() == ["Art/Alb/1.flac"]


@needs_ffmpeg
def test_a_rematch_takes_the_sums_along(world):
    world.changed()
    items = list(world.library().items())
    paths, sums = [item.filepath for item in items], world.sums()
    moved = [world.folder / "x.flac", world.folder / "y.mp3"]
    for item, target in zip(items, moved, strict=True):
        item.filepath.rename(target)
        item.path = os.fsencode(target)
        item.store()
    follow.moved(world.root, world.db, dict(zip(paths, moved, strict=True)))
    assert world.sums() == {str(new): sums[str(old)] for old, new in zip(paths, moved, strict=True)} and world.changed() == []
    noise(moved[0], seconds=2)
    assert world.changed() == ["Art/Alb/x.flac"]


@needs_ffmpeg
def test_records_of_songs_that_are_gone(world, tmp_path):
    world.changed()
    backup.create(world.root, world.db, tmp_path / "b.zip")
    before = world.sums()
    world.library().items().get().remove()
    world.changed()
    assert len(world.sums()) == 1
    backup.restore(world.root, world.db, tmp_path / "b.zip")
    assert world.sums() == before
