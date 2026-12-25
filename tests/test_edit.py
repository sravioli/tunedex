"""What a person changes by hand stays (007, story 5). beets and its plugins run in processes of their own, as they do for a person."""

import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
from beets.library import Item
from mediafile import MediaFile
from test_groovedex import noise, real_import

from groovedex import config, edit, fields, playlist, replaced

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    folder = root / "Art/2001 - Alb"
    for number, title in enumerate(("One", "Two"), 1):
        noise(folder / f"01-0{number} - {title}.flac", title=title, track=number, tracktotal=2, disc=1, genres=["Rock"], original_year=2001)
    fields.open_library(root, db).add_album([Item.from_path(os.fsencode(path)) for path in sorted(folder.iterdir())])
    playlist.smart(root, db)
    (root / "Mine.m3u8").write_text("Art/2001 - Alb/01-01 - One.flac\n")

    def groovedex(*words, code=0) -> dict:
        run = subprocess.run([sys.executable, "-c", "import sys; from groovedex.cli import main; sys.exit(main())", *map(str, words), "--library", str(root), "--json"],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL)
        assert run.returncode == code, run.stdout + run.stderr
        return json.loads(run.stdout.splitlines()[-1]) if code != 2 else {"error": run.stderr}

    def child(code: str) -> str:
        """Python with beets of its own. `beets` in it stands for MusicBrainz: it changes the library as mbsync would."""
        start = f"""
import os, sys
from pathlib import Path
from groovedex import albums, config, edit, fields, importer
root, db, data = Path({str(root)!r}), Path({str(db)!r}), config.organizer_data_dir()
def beets(command, **_):
    if "mbsync" in command:
        database = Path([line for line in open(command[command.index("-c") + 1]) if line.startswith("library: ")][0].partition(": ")[2].strip().strip('"'))
        for item in fields.open_library(root, database).items():
            item.title, item.genres = ("One", "Two")[item.track - 1] + " (MusicBrainz)", ["Pop"]
            if "-W" not in command: item.write()
            item.store()
    return 0
albums.run_beets = importer.run_beets = beets
"""
        run = subprocess.run([sys.executable, "-c", start + code], capture_output=True, text=True)
        assert run.returncode == 0, run.stdout + run.stderr
        return run.stdout
    return SimpleNamespace(root=root, db=db, folder=folder, groovedex=groovedex, child=child, tmp=tmp_path,
                           songs=lambda: sorted(fields.open_library(root, db).items(), key=lambda item: item.track))


def test_a_song_and_what_follows_it(world):
    result = world.groovedex("album", "edit", world.folder, "title=Uno: 1", "genres=Jazz; Soul", "--song", 1, "--dry-run")
    assert result["data"]["changed"] == [{"song": "One", "fields": [{"name": "title", "from": "One", "to": "Uno: 1"}, {"name": "genres", "from": ["Rock"], "to": ["Jazz", "Soul"]}]}]
    assert world.songs()[0].title == "One" and result["data"]["dry_run"]
    world.groovedex("album", "edit", world.folder, "title=Uno: 1", "genres=Jazz; Soul", "--song", 1)
    song, other = world.songs()
    assert song.filepath == world.folder / "01-01 - Uno_ 1.flac" and song.filepath.exists() and other.title == "Two" and not other.get("edited")
    assert MediaFile(song.filepath).title == "Uno: 1" and MediaFile(song.filepath).genres == ["Jazz", "Soul"]
    assert (world.root / "Mine.m3u8").read_text() == "Art/2001 - Alb/01-01 - Uno_ 1.flac\n" and (world.root / "Genre - Soul.m3u8").exists()
    world.groovedex("album", "edit", world.folder, "--reset", "title", "--reset", "genres", "--song", "1-1")
    song = world.songs()[0]
    assert (song.title, song.genres, song.get("edited")) == ("One", ["Rock"], None) and song.filepath.name == "01-01 - One.flac"
    assert MediaFile(song.filepath).title == "One"


def test_an_album_moves(world):
    (world.folder / "cover.jpg").write_bytes(b"x")
    album = fields.open_library(world.root, world.db).albums().get()
    album.artpath = os.fsencode(world.folder / "cover.jpg")
    album.store()
    result = world.groovedex("album", "edit", world.folder, "albumartist=Arto", "year=1999")
    new = world.root / "Arto/1999 - Alb"
    assert result["data"]["folder"] == str(new) and {path.name for path in new.iterdir()} == {"01-01 - One.flac", "01-02 - Two.flac", "cover.jpg"}
    assert not world.folder.exists() and (world.root / "Mine.m3u8").read_text() == "Arto/1999 - Alb/01-01 - One.flac\n"
    assert MediaFile(new / "01-01 - One.flac").albumartist == "Arto" and MediaFile(new / "01-01 - One.flac").original_year == 1999
    world.groovedex("album", "edit", new, "--reset", "albumartist", "--reset", "year")
    assert world.folder.is_dir() and all(not song.get("edited") and song.original_year == 2001 for song in world.songs())


def test_a_place_that_is_taken(world):
    before = [dict(song) for song in world.songs()]
    (world.folder / "01-01 - Uno.flac").touch()
    (world.root / "Arto/2001 - Alb").mkdir(parents=True)
    (world.root / "Arto/2001 - Alb/x.flac").touch()
    for words in (("title=Uno", "--song", 1), ("albumartist=Arto",)):
        assert "nothing was changed" in world.groovedex("album", "edit", world.folder, *words, code=1)["error"]
    assert [dict(song) for song in world.songs()] == before and (world.folder / "01-01 - One.flac").exists()


@pytest.mark.parametrize(("words", "said"), [
    (("title=X",), "--song"), (("album=X", "--song", 1), "leave --song out"), (("colour=red",), "cannot be changed"), (("year=soon",), "not a number"),
    (("title=", "--song", 1), "not a value"), (("title=A\nB", "--song", 1), "not a value"), (("title=X", "--song", 9), "no song 9"), ((), "nothing to change"), (("title",), "NAME=VALUE")])
def test_wrong_values(world, words, said):
    assert said in world.groovedex("album", "edit", world.folder, *words, code=2)["error"]


def test_new_tags_leave_what_was_changed(world):
    world.groovedex("album", "edit", world.folder, "title=Mine", "--song", 1)
    world.child("assert albums.update_tags(root, db, data, dry_run=True) == 0")
    assert [song.title for song in world.songs()] == ["Mine", "Two"]
    # A stop between the new tags and the changes by hand: the next run sets them.
    world.child("""
beets(["mbsync", "-c", str(config.write_config(root, db))])
assert [item.title for item in fields.open_library(root, db).items("track:1")] == ["One (MusicBrainz)"]
assert albums.update_tags(root, db, data) == 0""")
    one, two = world.songs()
    assert (one.title, two.title, one.genres) == ("Mine", "Two (MusicBrainz)", ["Pop"]) and MediaFile(one.filepath).title == "Mine"
    world.groovedex("album", "edit", world.folder, "--reset", "title", "--song", 1)
    assert world.songs()[0].title == "One (MusicBrainz)"


def test_a_rematch_leaves_what_was_changed(world):
    world.groovedex("album", "edit", world.folder, "title=Mine", "--song", 1)
    world.groovedex("mark", world.folder, "--rating", 4, "--favorite")
    world.child("""
release = "1c9f1380-2516-4fc9-a3e6-f9f61941d090"
def rematch(command, **_):
    if "import" in command:
        library = fields.open_library(root, db)
        for item in library.items():
            item.title = ("One", "Two")[item.track - 1] + " (live)"
            item.store()
            item.write()
        album = library.albums().get()
        album.mb_albumid = release
        album.store()
    return 0
albums.run_beets = importer.run_beets = rematch
albums.lyrics_pass, albums.run_check = lambda *_, **__: True, lambda *_, **__: 0
assert albums.rematch(root, db, data, Path(%r), release, 1) == 0""" % str(world.folder))
    assert [(song.title, song.rating, song.favorite) for song in world.songs()] == [("Mine", 4, True), ("Two (live)", 4, True)]


@pytest.mark.parametrize("force", [False, True])
def test_a_better_copy_gets_marks_and_changes(tmp_path, force):
    """The import itself, by beets: also of an album that has another name now."""
    root, db = tmp_path / "lib", tmp_path / "b.db"
    for number, title in enumerate(("One", "Two"), 1):
        noise(tmp_path / "A" / f"{number}.flac", title=title, track=number)
        noise(tmp_path / "B" / f"{number}.flac", 24, title=title, track=number)
    assert real_import(tmp_path, tmp_path / "A").wait(60) == 0
    library = fields.open_library(root, db)
    album = library.albums().get()
    for item in album.items():
        if item.track == 1:
            item.update({"rating": 5, "plays": 7})
            edit._edit(item, "title", "Uno")
        edit._edit(item, "album", "Mine")
        item.store()
    edit._album_takes(album, list(album.items()))
    run = real_import(tmp_path, tmp_path / "B", force=force)
    assert run.wait(60) == 0, run.stdout.read()
    library = fields.open_library(root, db)
    one, two = sorted(library.items(), key=lambda item: item.track)
    assert (one.bitdepth, two.bitdepth) == (24, 24) and len(library.albums()) == 1
    assert (one.rating, one.plays, fields.edits(one)["title"]["to"], two.get("rating")) == (5, 7, "Uno", None)
    edit.restore_edits(library)
    assert [(item.title, item.album) for item in sorted(library.items(), key=lambda item: item.track)] == [("Uno", "Mine"), ("Two", "Mine")]
    assert library.albums().get().album == "Mine"


def test_removal_and_restore(world):
    world.groovedex("album", "edit", world.folder, "title=Mine", "--song", 1)
    world.groovedex("mark", world.folder / "01-01 - Mine.flac", "--rating", 3)
    world.groovedex("album", "remove", world.folder, "--yes")
    world.groovedex("replaced", "--restore", "Art")
    one, two = world.songs()
    assert (one.title, one.rating, fields.edits(one)["title"]["was"], two.get("rating")) == ("Mine", 3, "One", None)
    world.groovedex("album", "edit", world.folder, "--reset", "title", "--song", 1)
    assert world.songs()[0].title == "One"


def test_an_old_copy_from_before_the_change(world):
    """It was replaced, then its song got another name: it comes back under that name."""
    song = world.songs()[0]
    old = song.filepath.with_name("old.flac")
    shutil.copy(song.filepath, old)
    replaced.keep(old, world.root, replaced.replaced_dir(world.db))
    world.groovedex("album", "edit", world.folder, "title=Mine", "--song", 1)
    world.groovedex("replaced", "--restore", world.folder.relative_to(world.root) / "old.flac")
    one, two = world.songs()
    assert (one.title, one.filepath.name, two.title) == ("Mine", "01-01 - Mine.flac", "Two") and MediaFile(one.filepath).title == "Mine"


def test_stars_and_hearts(world):
    assert len(world.groovedex("mark", world.folder, "--rating", 5, "--favorite")["data"]["songs"]) == 2
    world.groovedex("mark", world.folder / "01-01 - One.flac", "--rating", 0, "--no-favorite")
    one, two = world.songs()
    assert (one.get("rating"), one.get("favorite"), two.rating, two.favorite) == (None, None, 5, True)
    world.groovedex("mark", world.tmp, "--rating", 5)  # The library is in there.
    assert "not a song" in world.groovedex("mark", world.folder / "gone.flac", "--rating", 5, code=2)["error"]
    world.groovedex("mark", world.folder, "--rating", 6, code=2)


def test_tags_of_another_program(world):
    world.groovedex("album", "edit", world.folder, "title=Mine", "--song", 1)
    one, two = world.songs()
    for song, title in ((one, "Theirs"), (two, "Dos")):
        media = MediaFile(song.filepath)
        media.title = title
        media.save()
        os.utime(song.filepath, (song.mtime + 10, song.mtime + 10))
    listed = world.groovedex("tags", "--from-files")["data"]["changed"]
    assert [one["fields"] for one in listed] == [[{"name": "title", "from": "Mine", "to": "Theirs"}], [{"name": "title", "from": "Two", "to": "Dos"}]]
    assert [song.title for song in world.songs()] == ["Mine", "Two"]
    away = two.filepath.rename(world.tmp / "away.flac")
    world.groovedex("tags", "--from-files", "--yes")
    assert [song.title for song in world.songs()] == ["Theirs", "Two"] and fields.edits(world.songs()[0])["title"] == {"to": "Theirs", "was": "One"}
    away.rename(two.filepath)
    world.groovedex("tags", "--from-files", "--yes")
    assert world.groovedex("tags", "--from-files")["data"]["changed"] == [] and world.songs()[1].title == "Dos"


def test_an_edit_waits_for_the_import(world):
    lock = world.child("lock = importer.lock_library(root, db, data); print(Path(lock.name))").strip()
    import fcntl
    with open(lock, "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        run = subprocess.Popen([sys.executable, "-c", "import sys; from groovedex.cli import main; sys.exit(main())", "mark", str(world.folder), "--favorite", "--library", str(world.root)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with pytest.raises(subprocess.TimeoutExpired):
            run.wait(3)
        assert world.songs()[0].get("favorite") is None
    assert run.wait(30) == 0 and world.songs()[0].favorite


def test_values_are_checked_in_one_place():
    assert edit.parsed("genres", " Rock ;; Metal ") == ["Rock", "Metal"] and edit.parsed("year", "1999") == 1999
