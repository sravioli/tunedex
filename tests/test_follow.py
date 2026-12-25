"""The playlists follow the songs (007, story 1)."""

import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from beets.library import Item, Library
from test_groovedex import flac, library_item

from groovedex import albums, backup, config, dedupe, follow, importer, playlist, records, replaced
from groovedex.spectrum import Verdicts

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
RELEASE = "1c9f1380-2516-4fc9-a3e6-f9f61941d090"
# As another program writes it: Windows line ends, a comment, a stream, a name that is not UTF-8.
FOREIGN = b"#EXTM3U\r\n#EXTINF:60,Muse - One\r\nMuse/Drones/1.flac\r\n# mine\r\nhttp://radio/x\r\nzo\xe8.flac\r\n\r\nMuse/Drones/2.flac"


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    folder = root / "Muse/Drones"
    library = Library(str(db), directory=str(root))
    album = library.add_album([Item.from_path(os.fsencode(flac(folder / f"{n}.flac", 44100, title=title, track=n, genres=["Rock"])))
                               for n, title in enumerate(("One", "Two"), 1)])
    playlist.smart(root, db)
    (root / "Spotify.m3u8").write_text("#EXTM3U\n#PLAYLIST:Spotify\n#EXTINF:0,Muse - Two\nMuse/Drones/2.flac\n")
    (root / "Mine.m3u8").write_bytes(FOREIGN)
    return SimpleNamespace(root=root, db=db, folder=folder, album=album, data=config.organizer_data_dir(),
                           library=lambda: Library(str(db), directory=str(root)))


def songs(root: Path, name: str) -> list[str]:
    return [line for line in (root / f"{name}.m3u8").read_text(errors="replace").splitlines() if line and not line.startswith("#")]


def smart_lines_are_files(root: Path) -> bool:
    return all((root / line).is_file() for path in root.glob("*.m3u8") if playlist.is_smart(path) for line in songs(root, path.stem))


def beets_that_moves(world, monkeypatch, moves: dict[str, str]):
    """In place of `beet import -L`: another release, other names, new IDs."""
    def beets(command, **_):
        if "import" in command:
            library = world.library()
            old = list(library.items())
            library.albums().get().remove(delete=False, with_items=True)
            fresh = []
            for item in old:
                target = world.root / moves.get(item.filepath.name, item.filepath.name)
                target.parent.mkdir(exist_ok=True)
                os.rename(item.filepath, target.with_name("." + target.name))
                fresh.append((target, item.title, item.track))
            for target, *_ in fresh:
                os.rename(target.with_name("." + target.name), target)
            made = library.add_album([Item(path=os.fsencode(target), title=title, track=track, length=1, album="Other", albumartist="Muse", genres=["Metal"])
                                      for target, title, track in fresh])
            made.mb_albumid = RELEASE
            made.store()
        return 0
    for module in (albums, importer):
        monkeypatch.setattr(module, "run_beets", beets)
    monkeypatch.setattr(albums, "lyrics_pass", lambda *_, **__: True)
    monkeypatch.setattr(albums, "run_check", lambda *_, **__: 0)


@needs_ffmpeg
def test_a_rematch_takes_all_playlists_with_it(world, monkeypatch):
    beets_that_moves(world, monkeypatch, {"1.flac": "Muse/Other/2.flac", "2.flac": "Muse/Other/1.flac"})
    assert albums.rematch(world.root, world.db, world.data, world.folder, RELEASE, 1) == 0
    assert (world.root / "Mine.m3u8").read_bytes() == FOREIGN.replace(b"Muse/Drones/1.flac", b"Muse/Other/X").replace(
        b"Muse/Drones/2.flac", b"Muse/Other/1.flac").replace(b"/X", b"/2.flac")
    assert songs(world.root, "Spotify") == ["Muse/Other/1.flac"]
    assert sorted(songs(world.root, "Genre - Metal")) == ["Muse/Other/1.flac", "Muse/Other/2.flac"] and smart_lines_are_files(world.root)
    assert not (world.root / "Genre - Rock.m3u8").exists()


def test_songs_that_swap_their_names(tmp_path):
    """Neither the verdict nor the line of one may end at the other."""
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    Library(str(db), directory=str(root)).add_album([library_item(root, "1.flac"), library_item(root, "2.flac")])
    verdicts = Verdicts(config.verdicts_path(db))
    verdicts.put(root / "1.flac", {"stamp": "a", "notes": [], "ok": True})
    verdicts.save()
    (root / "Mine.m3u").write_text(f"1.flac\n{root}/2.flac\n")
    follow.moved(root, db, {root / "1.flac": root / "2.flac", root / "2.flac": root / "1.flac"})
    assert (root / "Mine.m3u").read_text() == f"2.flac\n{root}/1.flac\n"
    assert set(Verdicts(config.verdicts_path(db)).entries) == {str(root / "2.flac")}


@needs_ffmpeg
def test_removal_and_restore(world):
    assert albums.remove(world.root, world.db, world.data, world.folder, yes=True) == 0
    assert songs(world.root, playlist.LATEST) == [] and smart_lines_are_files(world.root)
    # What is not smart keeps its lines: the songs come back to that place.
    assert (world.root / "Mine.m3u8").read_bytes() == FOREIGN and songs(world.root, "Spotify") == ["Muse/Drones/2.flac"]
    assert albums.manage_replaced(world.root, world.db, world.data, [Path("Muse")], [], yes=True) == 0
    assert songs(world.root, playlist.LATEST) == ["Muse/Drones/1.flac", "Muse/Drones/2.flac"]
    assert (world.root / "Mine.m3u8").read_bytes() == FOREIGN


@needs_ffmpeg
def test_an_upgrade_to_another_format_and_back(world):
    """The song is 2.mp3 in the library, then 2.flac takes its place, then the person wants the old one again."""
    library, kept = world.library(), replaced.replaced_dir(world.db)
    item = next(item for item in library.items() if item.track == 2)
    old = item.filepath.with_suffix(".mp3")
    flac(old, 44100, title="Two", track=2)
    better = item.filepath
    (world.root / "Mine.m3u8").write_bytes(FOREIGN.replace(b"2.flac", b"2.mp3"))
    replaced.keep(old, world.root, kept)
    importer.finish_new_tracks(importer.Options(no_lyrics=True, no_check=True), world.root, world.db, world.root, world.root, 0.0,
                               interrupted=False, failed=False)
    assert (world.root / "Mine.m3u8").read_bytes() == FOREIGN
    assert albums.manage_replaced(world.root, world.db, world.data, [Path("Muse/Drones/2.mp3")], [], yes=True) == 0
    assert not better.exists() and songs(world.root, "Mine")[-1] == "Muse/Drones/2.mp3" == songs(world.root, "Spotify")[0]
    assert smart_lines_are_files(world.root)


@needs_ffmpeg
def test_dedupe_tags_and_backup(world, monkeypatch, tmp_path):
    saved = tmp_path / "all.zip"
    assert backup.run(world.root, world.db, saved, None) == 0
    assert albums.remove_albums(world.root, world.db, [world.album.id]) == [] and dedupe.remove_albums is albums.remove_albums
    assert songs(world.root, playlist.LATEST) == []
    assert albums.manage_replaced(world.root, world.db, world.data, [Path("Muse")], [], yes=True) == 0

    def other_genre(*_, **__):
        for item in world.library().items():
            item.genres = ["Jazz"]
            item.store()
        return 0
    monkeypatch.setattr(albums, "run_beets", other_genre)
    assert albums.update_tags(world.root, world.db, world.data) == 0
    assert len(songs(world.root, "Genre - Jazz")) == 2 and not (world.root / "Genre - Rock.m3u8").exists()
    assert backup.run(world.root, world.db, None, saved) == 0
    assert (world.root / "Genre - Rock.m3u8").exists() and not (world.root / "Genre - Jazz.m3u8").exists()


def test_a_playlist_that_cannot_be_written_is_a_note(tmp_path, monkeypatch, capfd):
    import json
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    Library(str(db), directory=str(root)).add_album([library_item(root, "1.flac")])
    (root / "Mine.m3u8").write_text("0.flac\n")

    def full(*_):
        raise OSError("No space left on device")
    monkeypatch.setattr(playlist, "write_whole", full)
    with records.recording("album rematch", True):
        follow.moved(root, db, {root / "0.flac": root / "1.flac"})
        assert records.result(0) == 0
    result = json.loads(capfd.readouterr().out)
    assert result["outcome"] == "ok" and result["notes"] == [
        {"kind": "playlist", "text": "Mine.m3u8 still names songs where they were: No space left on device"}]
    assert (root / "Mine.m3u8").read_text() == "0.flac\n"


def test_what_an_import_moved(tmp_path):
    """gather_albums moves songs that were there before: by the inode, as in `importer.run`."""
    root = tmp_path / "lib"
    library = Library(str(tmp_path / "x.db"), directory=str(root))
    library.add_album([library_item(root, "a/1.flac"), library_item(root, "a/2.flac")])
    before = follow.places(library.items())
    item = library.items().get()
    (root / "b").mkdir()
    os.rename(item.filepath, root / "b/1.flac")
    old, item.path = item.filepath, os.fsencode(root / "b/1.flac")
    item.store()
    library.add_album([library_item(root, "c/3.flac")])
    assert follow.changes(before, library.items()) == {old: root / "b/1.flac"}
