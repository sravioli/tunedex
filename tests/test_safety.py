"""Music is never lost: removal, replacement, restore, a stop halfway, a drive that is not there."""

import errno
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from beets.library import Item, Library
from mediafile import MediaFile
from test_groovedex import flac, noise, real_import

from groovedex import albums, auto, backup, config, dedupe, importer, notify, replaced

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def groovedex(*arguments, **options) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", "import sys; from groovedex.cli import main; sys.exit(main())", *map(str, arguments)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL, **options)


@pytest.fixture
def shelf(tmp_path):
    """A library with an album of two songs: its folder, its database, the album's folder."""
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    folder = root / "Muse/2015 - Drones"
    library = Library(str(db), directory=str(root))
    library.add_album([Item.from_path(os.fsencode(flac(folder / f"01-0{n} - {title}.flac", 44100, title=title, track=n,
                                                       album="Drones", albumartist="Muse")))
                       for n, title in enumerate(("Psycho", "Mercy"), 1)])
    return root, db, folder


def count(db: Path, root: Path) -> int:
    return len(Library(str(db), directory=str(root)).items())


def test_removed_album_goes_to_the_replaced_files_and_back(shelf):
    root, db, folder = shelf
    (folder / "cover.jpg").write_bytes(b"x")
    library = Library(str(db), directory=str(root))
    album = library.albums().get()
    album.artpath = os.fsencode(folder / "cover.jpg")
    album.store()
    assert albums.remove(root, db, config.organizer_data_dir(), folder, yes=True) == 0
    kept = replaced.replaced_dir(db)
    assert len(replaced.files(kept)) == 2 and count(db, root) == 0
    assert root.is_dir() and not folder.exists()
    replaced.restore(Library(str(db), directory=str(root)), root, kept, sorted(replaced.files(kept)))
    assert count(db, root) == 2 and len(list(folder.glob("*.flac"))) == 2


def test_removal_that_fails_changes_nothing(shelf, monkeypatch):
    root, db, folder = shelf
    keep, calls = replaced.keep, []

    def second_fails(*args, **options):
        calls.append(args)
        if len(calls) == 2:
            raise OSError(errno.ENOSPC, "No space left on device")
        return keep(*args, **options)
    monkeypatch.setattr(replaced, "keep", second_fails)
    assert albums.remove(root, db, config.organizer_data_dir(), folder, yes=True) == 1
    assert count(db, root) == 2 and len(list(folder.glob("*.flac"))) == 2
    assert not replaced.files(replaced.replaced_dir(db)) and not replaced.read_record(replaced.replaced_dir(db))


def everything(*folders: Path) -> dict[str, bytes]:
    """All files and folders, but for the lock and beets' own notes, which hold nothing of the library."""
    return {str(path): path.read_bytes() if path.is_file() else b"" for folder in folders for path in sorted(folder.rglob("*"))
            if not path.name.endswith((".lock", "-lock", "-wal", "-shm"))}


@pytest.mark.parametrize("command", ["remove", "rematch", "replaced --restore", "replaced --delete", "backup --restore", "lyrics", "playlist",
                                     "playlist, new"])
def test_a_dry_run_changes_nothing(shelf, tmp_path, monkeypatch, capsys, command):
    from groovedex import cli, lyrics
    root, db, folder = shelf
    data = config.organizer_data_dir()
    backup.run(root, db, tmp_path / "old.zip", None)
    old = flac(replaced.replaced_dir(db) / "Muse/2015 - Drones/01-01 - Psycho.flac", 44100, title="Psycho", track=1, album="Drones", albumartist="Muse")
    (tmp_path / "Mine.csv").write_text('"Track Name","Artist Name(s)","Album Name"\n"Psycho","Muse","Drones"\n"Lost","Muse","Drones"\n')
    if command == "playlist":
        (root / "Mine.m3u8").write_text("#EXTM3U\nother.flac\n")
    release = "1c9f1380-2516-4fc9-a3e6-f9f61941d090"

    def beets(arguments, **_):
        """What beets does in the preview: a database of its own, and where the album would go."""
        settings = Path(arguments[arguments.index("-c") + 1])
        assert settings.is_relative_to(tempfile.gettempdir()) and not settings.is_relative_to(tmp_path) and "write: no" in settings.read_text()
        if "import" in arguments:
            assert arguments[-3:] == ["--search-id", release, str(folder)]
            settings.with_name("library.planned.json").write_text(json.dumps([{"artist": "Muse", "album": "Other", "folder": "/x"}]))
        return 0
    monkeypatch.setattr(importer, "run_beets", beets)
    monkeypatch.setattr(albums, "run_beets", lambda *_, **__: pytest.fail("this changes the library"))
    song = lyrics.Found("lrclib", "lrclib", "[00:01.00] New words")
    monkeypatch.setattr(lyrics, "search", lambda *_: (song, True))
    monkeypatch.setattr(lyrics.time, "sleep", lambda _: None)
    words = {"remove": ["album", "remove", folder], "rematch": ["album", "rematch", folder, "--release", release], "replaced --restore": ["replaced", "--restore", old],
             "replaced --delete": ["replaced", "--delete", old], "backup --restore": ["backup", "--restore", tmp_path / "old.zip"],
             "lyrics": ["lyrics"], "playlist": ["playlist", tmp_path / "Mine.csv"], "playlist, new": ["playlist", tmp_path / "Mine.csv"]}[command]
    config.save_user_settings({"library": str(root)})
    monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, words), "--dry-run"])  # Without --yes, and nobody can answer.
    before = everything(root, tmp_path, data)
    assert cli.main() == 0, capsys.readouterr()
    assert everything(root, tmp_path, data) == before
    said = "".join(capsys.readouterr())
    assert ("ould" in said or "Nothing was written" in said) and {"remove": "Drones", "rematch": "would become", "lyrics": "2 new or better", "playlist": "+ Muse - Psycho",
                                            "playlist, new": "Lost"}.get(command, "") in said, said


def test_a_dry_run_finds_what_would_fail(shelf, tmp_path):
    root, db, folder = shelf
    data = config.organizer_data_dir()
    (tmp_path / "bad.zip").write_text("no zip")
    with pytest.raises(ValueError, match="not a groovedex backup"):
        backup.run(root, db, None, tmp_path / "bad.zip", dry_run=True)
    for restore, delete in (([Path("gone")], []), ([], [Path("gone")])):
        with pytest.raises(ValueError, match="no replaced files"):
            albums.manage_replaced(root, db, data, restore, delete, yes=False, dry_run=True)
    with pytest.raises(ValueError):
        albums.remove(root, db, data, root / "gone", yes=False, dry_run=True)


@pytest.mark.parametrize("command", [["album", "remove", "{folder}", "--library={root}", "--yes"], ["dedupe", "--library={root}", "--yes"],
                                     ["import", "{source}", "--library={root}", "--auto", "--no-lyrics"], ["lyrics", "--library={root}"],
                                     ["album", "rematch", "{folder}", "--library={root}", "--release=1c9f1380-2516-4fc9-a3e6-f9f61941d090"],
                                     ["replaced", "--library={root}", "--restore=Old"], ["check", "--library={root}"],
                                     ["check", "--library={root}", "--clean", "--yes"]])
def test_nothing_changes_while_the_drive_is_not_there(shelf, tmp_path, command):
    root, db, folder = shelf
    root.rename(tmp_path / "unplugged")
    root.mkdir()
    flac(tmp_path / "in/Other/01.flac", 44100, title="Other", track=1)
    flac(old := replaced.replaced_dir(db) / "Old/1.flac", 44100, title="Old", track=1)
    run = groovedex(*(part.format(folder=folder, root=root, source=tmp_path / "in") for part in command))
    output = run.communicate(timeout=60)[0]
    assert run.returncode == 1 and "drive" in output, output
    assert count(db, root) == 2 and not list(root.iterdir()) and old.exists()


@needs_ffmpeg
def test_force_deletes_nothing_if_the_plugin_does_not_load(tmp_path):
    noise(tmp_path / "A/1.flac", title="One", track=1)
    noise(tmp_path / "B/1.flac", 24, title="One", track=1)
    assert real_import(tmp_path, tmp_path / "A").wait(60) == 0
    (song,) = (tmp_path / "lib").rglob("*.flac")
    before = song.read_bytes()
    real_import(tmp_path, tmp_path / "B", plugins="inline", force=True).wait(60)
    kept = [path.read_bytes() for path in (*(tmp_path / "lib").rglob("*.flac"), *(tmp_path / "b.replaced").rglob("*.flac"))]
    assert before in kept


def test_full_disk_leaves_no_half_file(tmp_path, monkeypatch):
    root, folder = tmp_path / "lib", tmp_path / "x.replaced"
    song = root / "A/1.flac"
    song.parent.mkdir(parents=True)
    song.write_bytes(b"x" * 1000)

    def other_disk(*_):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    def full(source, target, **_):
        Path(target).write_bytes(b"x" * 10)
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(os, "rename", other_disk)
    copyfile = shutil.copyfile
    monkeypatch.setattr(shutil, "copyfile", full)
    with pytest.raises(OSError, match="No space"):
        replaced.keep(song, root, folder)
    assert song.stat().st_size == 1000 and not [path for path in folder.rglob("*") if path.is_file()]
    monkeypatch.setattr(shutil, "copyfile", copyfile)
    assert replaced.keep(song, root, folder).stat().st_size == 1000 and not song.exists()


def test_two_old_copies_of_one_song_are_not_restored_together(shelf):
    root, db, folder = shelf
    kept = replaced.replaced_dir(db)
    # From before the album folder had another name, and the same release.
    tags = dict(title="Psycho", track=1, album="Drones", albumartist="Muse", mb_albumid="r")
    library = Library(str(db), directory=str(root))
    for item in library.items():
        item.mb_albumid = "r"
        item.store()
    old = [replaced.keep(flac(root / f"Muse/{name}/01-01 - Psycho.flac", rate, **tags), root, kept)
           for name, rate in (("Drones", 48000), ("Drones (2015)", 96000))]
    with pytest.raises(ValueError, match="several old copies"):
        replaced.restore(library, root, kept, old)
    assert all(path.exists() for path in old) and count(db, root) == 2


def titled(*titles, total=0):
    return [SimpleNamespace(title=title, albumtotal=total or len(titles), trackdisambig="", format="FLAC", bitdepth=16,
                            samplerate=44100, bitrate=0) for title in titles]


def test_dedupe_lists_an_album_once_and_never_loses_a_song_unsaid():
    library = {1: ("Standard", "Muse", titled("a", "b")), 2: ("Other", "Muse", titled("b", "c")), 3: ("Deluxe", "Muse", titled("a", "b", "c", "d"))}
    rows = dedupe.redundant_albums(library, prefer="standard")
    assert [row[0] for row in rows] == [3]
    # The deluxe edition has the songs of the single, but goes too: then the single stays.
    library = {1: ("Standard", "Muse", titled("a", "b")), 2: ("Single", "Muse", titled("x")), 3: ("Deluxe", "Muse", titled("a", "b", "x"))}
    chosen, dropped = dedupe.with_a_copy([(3, 1, [], ["x"]), (2, 3, [], [])], library)
    assert [row[0] for row in chosen] == [3] and [row[0] for row in dropped] == [2]
    chosen, dropped = dedupe.with_a_copy([(1, 3, [], []), (3, 1, [], ["x"])], library)  # Each stands in for the other.
    assert len(chosen) == len(dropped) == 1
    # A chain is fine when the last album has the songs.
    library = {1: ("Single", "Muse", titled("a")), 2: ("Album", "Muse", titled("a", "b")), 3: ("Deluxe", "Muse", titled("a", "b", "c"))}
    chosen, dropped = dedupe.with_a_copy(dedupe.redundant_albums(library), library)
    assert {row[0] for row in chosen} == {1, 2} and not dropped


def test_dedupe_removes_only_the_chosen_ones(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    library = Library(str(db), directory=str(root))
    for album, titles, total in (("Whole", "abcd", 4), ("Part", "ab", 5), ("Small", "c", 1), ("Twin", "d", 1), ("Twin 2", "xy", 2), ("Twin 3", "xy", 2)):
        library.add_album([Item(title=title, album=album, artist="Muse", albumartist="Muse", track=number, tracktotal=total,
                                path=os.fsencode(flac(root / album / f"{title}.flac", 44100, title=title))) for number, title in enumerate(titles, 1)])

    def remove(*names, force=False, **options):
        return dedupe.run(root, db, tmp_path, dry_run=False, force=force, yes=True, fingerprints=False, only=[root / name for name in names], **options)
    everything = sorted(root.rglob("*.flac"))
    for names, force, why in ((["Whole"], True, "no longer a duplicate"), (["Small", "Whole"], False, "no longer a duplicate"), (["gone"], False, "no longer"),
                              (["Small", "Part"], False, "reason to keep Muse - Part")):
        with pytest.raises(config.Failed, match=why):
            remove(*names, force=force)
        assert sorted(root.rglob("*.flac")) == everything, names  # All of them, or none.
    both = {album.album: album.id for album in library.albums()}
    with monkeypatch.context() as two:  # Each stands in for the other.
        two.setattr(dedupe, "redundant_albums", lambda *_: [(both["Twin 2"], both["Twin 3"], [], []), (both["Twin 3"], both["Twin 2"], [], [])])
        with pytest.raises(config.Failed, match="the same songs"):
            remove("Twin 2", "Twin 3", force=True)
    assert remove("Small") == 0
    assert not (root / "Small").exists() and (root / "Twin/d.flac").exists() and (root / "Part").exists()
    assert remove("Part", force=True) == 0 and not (root / "Part").exists() and (root / "Twin 3").exists()
    assert sorted(path.name for path in replaced.files(replaced.replaced_dir(db))) == ["a.flac", "b.flac", "c.flac"]


@needs_ffmpeg
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_a_stop_by_the_system_is_like_ctrl_c(tmp_path, name):
    for number in range(8):
        noise(tmp_path / f"A{number}/1.flac", seconds=60, title="One", track=1, album=f"Alb{number}")
    run = real_import(tmp_path, *(tmp_path / f"A{number}" for number in range(8)),
                      plugins="quality_upgrade,inline,replaygain,clean_stop")
    deadline = time.time() + 30
    while not list((tmp_path / "lib").rglob("*.flac")) and time.time() < deadline:
        time.sleep(0.02)
    run.send_signal(getattr(signal, name))
    time.sleep(0.05)
    run.send_signal(signal.SIGTERM)  # systemd and groovedex both send it.
    try:
        output = run.communicate(timeout=20)[0]
    finally:
        run.kill()
    assert run.returncode >= 0, output  # Not killed by the signal.
    assert len(list((tmp_path / "lib").rglob("*.flac"))) < 8


def test_run_beets_passes_the_stop_on(tmp_path):
    """Only groovedex gets the signal: the program it waits for must end by itself, and the code is 130."""
    clean, ready = tmp_path / "clean", tmp_path / "ready"
    child, parent = tmp_path / "child.py", tmp_path / "parent.py"
    child.write_text(f"""
import signal, sys, time
from pathlib import Path
def stop(*_):
    Path({str(clean)!r}).touch()
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
Path({str(ready)!r}).touch()
time.sleep(10)
""")
    parent.write_text(f"""
import sys
from groovedex import cli, config
cli.command("beets", "")(lambda: config.run_beets([sys.executable, {str(child)!r}]))
sys.argv = ["groovedex", "beets"]
sys.exit(cli.main())
""")
    run = subprocess.Popen([sys.executable, parent], stderr=subprocess.DEVNULL)
    deadline = time.time() + 10
    while not ready.exists() and time.time() < deadline:
        time.sleep(0.02)
    run.terminate()
    assert run.wait(8) == 130 and clean.exists()


def test_an_import_stopped_before_the_first_album_says_so(tmp_path, monkeypatch):
    source, root = tmp_path / "in/A", tmp_path / "lib"
    flac(source / "1.flac", 44100, title="One", track=1)

    def stopped(*_, **__):
        raise KeyboardInterrupt
    monkeypatch.setattr(importer, "run_beets", stopped)
    assert importer.run([source.parent], root, [source], importer.Options(auto=True), config.organizer_data_dir()) == 130


def test_a_stopped_automatic_import_is_tried_again_soon(tmp_path, monkeypatch):
    source, root = tmp_path / "in/A", tmp_path / "lib"
    flac(source / "1.flac", 44100, title="One", track=1)
    monkeypatch.setattr(auto, "QUIET", -1)
    sent, code = [], 130
    monkeypatch.setattr(notify, "send", sent.append)
    monkeypatch.setattr(notify, "run_import", lambda *_: code)
    db = config.organizer_library_db(root)
    assert auto.run([source.parent], root, importer.Options(), config.organizer_data_dir()) == 130
    assert not auto.record_path(db).exists() and not any("problems" in text for text in sent)
    code = 1
    auto.run([source.parent], root, importer.Options(), config.organizer_data_dir())
    assert auto.record_path(db).exists() and "problems" in sent[-1]


def test_backup_has_the_record_of_the_replaced_files(shelf, tmp_path):
    root, db, folder = shelf
    kept = replaced.replaced_dir(db)
    replaced.keep(folder / "01-01 - Psycho.flac", root, kept, vinyl=True)
    backup.create(root, db, tmp_path / "b.zip")
    record = kept.with_name(kept.name + ".json")
    first = json.loads(record.read_text())
    record.unlink()
    backup.restore(root, db, tmp_path / "b.zip")
    assert json.loads(record.read_text()) == first
    # What was replaced since the backup keeps its entry, also with a backup of an older version, which has no record.
    replaced.keep(folder / "01-02 - Mercy.flac", root, kept)
    both = json.loads(record.read_text())
    backup.restore(root, db, tmp_path / "b.zip")
    assert json.loads(record.read_text()) == both
    import zipfile
    with zipfile.ZipFile(tmp_path / "b.zip") as archive, zipfile.ZipFile(tmp_path / "old.zip", "w") as old:
        for name in archive.namelist():
            if "replaced" not in name:
                old.writestr(name, archive.read(name))
    backup.restore(root, db, tmp_path / "old.zip")
    assert json.loads(record.read_text()) == both


@needs_ffmpeg
def test_a_video_named_like_a_song_is_left_out(tmp_path, capsys):
    from groovedex import check, scan, strays
    folder = tmp_path / "A"
    noise(folder / "1.flac", title="One", track=1)
    cover = tmp_path / "cover.png"
    make = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    subprocess.run([*make, "-i", folder / "1.flac", "-metadata", "title=Two", "-metadata", "track=2", folder / "2.m4a"], check=True)
    subprocess.run([*make, "-f", "lavfi", "-i", "color=red:s=64x64:d=1", "-frames:v", "1", cover], check=True)
    subprocess.run([*make, "-i", folder / "2.m4a", "-i", cover, "-map", "0", "-map", "1", "-c", "copy", "-disposition:v", "attached_pic",
                    "-metadata", "title=Three", "-metadata", "track=3", folder / "3.m4a"], check=True)
    subprocess.run([*make, "-f", "lavfi", "-i", "testsrc=d=1:s=64x64:r=5", "-i", folder / "2.m4a", "-c:v", "mpeg4", "-c:a", "copy",
                    "-metadata", "title=Film", "-metadata", "track=4", "-f", "mp4", folder / "4.m4a"], check=True)
    assert [path.name for path in sorted(folder.iterdir()) if scan.is_video(path)] == ["4.m4a"]  # A cover is no video.
    assert "Film" not in [track.title for track in strays.read_folder(folder).tracks]
    run = real_import(tmp_path, folder, plugins="no_videos,quality_upgrade,inline")
    assert run.wait(60) == 0, run.stdout.read()
    titles = {item.title for item in Library(str(tmp_path / "b.db"), directory=str(tmp_path / "lib")).items()}
    assert titles == {"One", "Two", "Three"} and (folder / "4.m4a").exists()
    check.check_tracks(folder)
    assert "FAILED: a video, not a song (1):\n  4.m4a" in capsys.readouterr().out


@needs_ffmpeg
def test_an_mp3_named_flac_never_gets_in(tmp_path):
    noise(tmp_path / "A/1.flac", title="One", track=1)
    noise(tmp_path / "A/2.mp3", title="Two", track=2)
    (tmp_path / "A/2.mp3").rename(tmp_path / "A/2.flac")
    assert real_import(tmp_path, tmp_path / "A").wait(60) == 0
    assert [item.title for item in Library(str(tmp_path / "b.db"), directory=str(tmp_path / "lib")).items()] == ["One"]


def test_songs_that_were_not_copied_are_not_touched(tmp_path, monkeypatch):
    """beets failed in the middle, for example on a full disk: its database already has the songs that it did not copy,
    with their path in the source. The steps after the import must leave those files alone."""
    root, source = tmp_path / "lib", tmp_path / "in"
    library = Library(str(config.organizer_library_db(root)), directory=str(root))
    for album, folders in (("Half", (root, source)), ("None", (source, source / "CD2"))):
        items = []
        for number, folder in enumerate(folders, 1):
            path = folder / album / f"{number}.mp3"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"")
            items.append(Item(path=str(path).encode(), title=str(number), album=album, albumartist="A", rg_track_gain=-5.0))
        library.add_album(items)
    ran = []
    monkeypatch.setattr(importer, "run_beets", lambda command, **_: ran.append(command) or 0)
    monkeypatch.setattr(importer, "lyrics_pass", lambda config_path, paths, *_: ran.append(paths) or True)
    monkeypatch.setattr(importer, "run_check", lambda data_dir, destination, paths: ran.append(paths) or 0)
    monkeypatch.setattr(importer, "print_missing_tracks", lambda *_, **__: 0)
    monkeypatch.setattr(Item, "from_path", lambda path: Item(path=path))
    db, new = config.organizer_library_db(root), root / "Half/1.mp3"
    assert importer.gather_albums(tmp_path / "c", db, root, 0) and importer.level_album_gain(tmp_path / "c", db, root, 0)
    assert ran == []
    assert importer.write_late_gain(tmp_path / "c", library, 0)
    assert [command[-1] for command in ran] == ["id:1"]
    ran.clear()
    importer.finish_new_tracks(importer.Options(), root, db, tmp_path / "c", tmp_path, 0, interrupted=False, failed=True)
    assert ran == [[new], [new]]
    assert [album["album"] for album in importer.albums_added(db, root, 0)] == ["Half"]


def test_a_source_that_is_not_there(shelf, tmp_path):
    root, db, _ = shelf
    config.save_user_settings({"library": str(root), "source": str(tmp_path / "gone")})
    before = everything(root, config.organizer_data_dir())
    for command in (["auto"], ["import", tmp_path / "gone", "--auto"], ["inbox"]):
        run = groovedex(*command)
        output = run.communicate(timeout=60)[0]
        assert run.returncode in (1, 2) and str(tmp_path / "gone") in output and "Traceback" not in output, output
    assert everything(root, config.organizer_data_dir()) == before


def many(tmp_path, count=12) -> list[str]:
    """A source of albums that take a while, and the command that imports them."""
    noise(tmp_path / "one.flac", seconds=60, title="One", track=1)
    for number in range(10, 10 + count):
        (folder := tmp_path / f"in/Art/A{number}").mkdir(parents=True)
        media = MediaFile(shutil.copy(tmp_path / "one.flac", folder / "1.flac"))
        media.album = f"Alb{number}"
        media.save()
    return ["import", tmp_path / "in", "--library", tmp_path / "lib", "--as-is", "--no-lyrics", "--no-check"]


def imported(tmp_path) -> list[str]:
    """The albums of the library. Each has one whole file there, and there is no other file."""
    root = tmp_path / "lib"
    items = list(Library(str(config.organizer_library_db(root)), directory=str(root)).items())
    assert sorted(item.filepath for item in items) == sorted(root.rglob("*.flac"))
    assert all(MediaFile(item.filepath).length > 59 for item in items)
    return sorted(item.album for item in items)


@needs_ffmpeg
@pytest.mark.parametrize("both", [False, True])
def test_a_killed_import_goes_on(tmp_path, both):
    """`both`: beets too, as when the power fails. Otherwise beets still works, and the next import must wait for it."""
    command = many(tmp_path)
    before = everything(tmp_path / "in")
    run = subprocess.Popen([sys.executable, "-c", "import sys; from groovedex.cli import main; sys.exit(main())", *map(str, command), "--json"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    lines = []
    while (line := run.stdout.readline()) and '"step": "done"' not in line:
        lines.append(line)
    assert line
    [beets] = map(int, Path(f"/proc/{run.pid}/task/{run.pid}/children").read_text().split())
    os.kill(beets, signal.SIGSTOP)  # So that it is still there, whatever this computer does meanwhile.
    (os.killpg if both else os.kill)(run.pid, signal.SIGKILL)
    second = groovedex(*command)
    output = second.stdout.readline()
    if not both:
        while "Waiting for another" not in output and (more := second.stdout.readline()):
            output += more
        os.kill(beets, signal.SIGCONT)
    output += second.communicate(timeout=90)[0]
    assert second.returncode == 0 and ("Waiting for another" in output) == (not both), output
    assert run.wait(10) == -signal.SIGKILL and '"result"' not in "".join([*lines, run.stdout.read()])  # Nothing says that it worked.
    run.stdout.close()
    assert imported(tmp_path) == [f"Alb{number}" for number in range(10, 22)] and everything(tmp_path / "in") == before


def small_disk(size: int):
    """No file may grow past `size`: a write then fails, as on a full disk."""
    import resource
    return {"preexec_fn": lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))}


@needs_ffmpeg
def test_an_import_to_a_full_disk(tmp_path):
    command = many(tmp_path, 2)
    before = everything(tmp_path / "in")
    run = groovedex(*command, "--json", **small_disk(500_000))
    output = run.communicate(timeout=60)[0]
    assert run.returncode == 1 and "Traceback" not in output and '"outcome": "ok"' not in output, output
    assert '"problem": "not imported"' in output and not list((tmp_path / "lib").rglob("*.flac")), output
    assert everything(tmp_path / "in") == before
    run = groovedex(*command)
    output = run.communicate(timeout=60)[0]
    assert run.returncode == 0 and imported(tmp_path) == ["Alb10", "Alb11"], output


@pytest.mark.parametrize("command", [
    ["config", "keep=clean"], ["backup"], ["playlist", "{tmp}/Mine.csv"], ["hi-res", "--hide", "Muse - Drones"], ["inbox", "--hide", "{tmp}/in/Other"],
    ["check", "--fine", "{folder}/01-01 - Psycho.flac"], ["album", "remove", "{folder}", "--yes"], ["replaced", "--restore", "Old", "--yes"],
    ["backup", "--restore", "{tmp}/old.zip"], ["import", "{tmp}/in", "--as-is"]])
def test_a_full_disk_changes_nothing(shelf, tmp_path, command):
    root, db, folder = shelf
    flac(tmp_path / "in/Other/01.flac", 44100, title="Other", track=1)
    flac(replaced.replaced_dir(db) / "Old/1.flac", 44100, title="Old", track=1)
    (tmp_path / "Mine.csv").write_text('"Track Name","Artist Name(s)","Album Name"\n"Psycho","Muse","Drones"\n')
    config.save_user_settings({"library": str(root), "source": str(tmp_path / "in")})
    config.verdicts_path(db).write_text(json.dumps({str(folder / "01-01 - Psycho.flac"): {"stamp": "s", "notes": ["x"], "ok": False, "limit": 0}}))
    backup.run(root, db, tmp_path / "old.zip", None)
    places = (root, tmp_path / "in", config.CONFIG_PATH.parent, config.organizer_data_dir())
    before = everything(*places)
    run = groovedex(*(word.format(tmp=tmp_path, folder=folder) for word in command), **small_disk(0))
    output = run.communicate(timeout=60)[0]
    assert run.returncode == 1 and "Traceback" not in output, output
    after = everything(*places)
    assert {name: data for name, data in after.items() if data} == {name: data for name, data in before.items() if data}, output
    assert not {name for name in after.keys() - before.keys() if Path(name).is_file()}, output


def test_what_changed_since_it_was_listed(shelf, tmp_path):
    root, db, folder = shelf
    config.save_user_settings({"library": str(root), "source": str(tmp_path)})
    folder.rename(moved := folder.with_name("Renamed"))
    before = everything(root, config.organizer_data_dir())
    for command in (["album", "remove", folder, "--yes"], ["album", "rematch", folder, "--release", "1c9f1380-2516-4fc9-a3e6-f9f61941d090"],
                    ["dedupe", "--yes", "--no-fingerprint", "--only", folder], ["inbox", "--trash", tmp_path / "in/Gone", "--yes"],
                    ["replaced", "--restore", "Gone"], ["replaced", "--delete", "Gone", "--yes"], ["import", tmp_path / "in/Gone", "--auto"]):
        run = groovedex(*command)
        output = run.communicate(timeout=60)[0]
        assert run.returncode in (1, 2) and "Traceback" not in output, output
        assert everything(root, config.organizer_data_dir()) == before and moved.is_dir(), output


@needs_ffmpeg
@pytest.mark.parametrize("closed", ["stdout", "stderr"])
def test_a_reader_that_goes_away(tmp_path, closed):
    """`groovedex import ... | head -1`, and a page that ended: the work goes on, and the code is that of the work."""
    command = many(tmp_path, 4)
    for again in (command, ["check", "--library", tmp_path / "lib", "--fast"]):
        run = subprocess.Popen([sys.executable, "-c", "import sys; from groovedex.cli import main; sys.exit(main())", *map(str, again), *["--json"] * (closed == "stderr")],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        getattr(run, closed).close()
        with getattr(run, {"stdout": "stderr", "stderr": "stdout"}[closed]) as other:
            said = other.read()
        assert run.wait(60) == int(again[0] == "check") and "Traceback" not in said and "Broken" not in said and "Exception" not in said, said
        assert closed == "stdout" or json.loads(said.splitlines()[-1])["type"] == "result"
    assert imported(tmp_path) == ["Alb10", "Alb11", "Alb12", "Alb13"]


@needs_ffmpeg
def test_what_version_0_4_0_left_works(tmp_path, monkeypatch):
    """Its settings, database, records and backup, made here by its own code (FR-024)."""
    old = subprocess.run(["git", "-C", Path(__file__).parents[1], "archive", "v0.4.0", "src"], capture_output=True)
    if old.returncode:
        pytest.skip("needs the tag v0.4.0")
    (tmp_path / "0.4.0").mkdir()
    subprocess.run(["tar", "-x", "-C", tmp_path / "0.4.0"], input=old.stdout, check=True)
    (tmp_path / "0.4.0/src/tunedex-0.4.0.dist-info").mkdir()  # It asks for its version.
    (tmp_path / "0.4.0/src/tunedex-0.4.0.dist-info/METADATA").write_text("Metadata-Version: 2.1\nName: tunedex\nVersion: 0.4.0\n")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "0.4.0/src"))

    def before(code: str, *arguments, end: int = 0) -> None:
        run = subprocess.run([sys.executable, "-c", f"import sys\nfrom pathlib import Path\nimport tunedex\nassert '0.4.0' in tunedex.__file__\n{code}",
                              *map(str, arguments)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        assert run.returncode == end, run.stdout + run.stderr
    command = "from tunedex.cli import main\nsys.exit(main())"
    root, source = tmp_path / "lib", tmp_path / "in"
    for album, titles in {"Kept": ["One", "Two"], "Gone": ["Three"], "Hidden": ["Four"], "Later": ["Five"]}.items():
        for number, title in enumerate(titles, 1):
            noise(source / f"Art/{album}/{number}.flac", title=title, track=number, album=album, artist="Art", albumartist="Art")
    settings = config.CONFIG_PATH.parent.with_name("tunedex") / "config.toml"  # Its name then.
    settings.parent.mkdir(parents=True)
    settings.write_text("# Mine\n")
    before("from tunedex.config import save_user_settings as save\nsave({'library': sys.argv[1], 'source': [sys.argv[2]], 'keep': 'clean', "
           "'slskd_key': 'secret-key', 'slskd_url': 'http://127.0.0.1:9'})", root, source)
    before(command, "import", source, root, "--as-is", "--no-lyrics", "--no-check", "--only", source / "Art/Kept", "--only", source / "Art/Gone")
    before(command, "check", root, end=1)  # No covers.
    (gone,) = {path.parent for path in root.rglob("*.flac") if "Gone" in str(path)}
    before(command, "remove", gone, root, "--yes")
    db = config.organizer_library_db(root)
    new, data = db.parent, db.parent.with_name("tunedex")
    new.rmdir()
    before("""
import json
from tunedex import auto, discography, hires
from tunedex.config import verdicts_path
db, hidden, song = map(Path, sys.argv[1:])
hires.record_no_hires(["Art - Kept"], set())
discography.set_hidden(db, {str(hidden)}, True)
verdicts = json.loads(verdicts_path(db).read_text())
verdicts[str(song)] |= {"notes": ["stops at 16.0 kHz"], "ok": False}
verdicts_path(db).write_text(json.dumps(verdicts))
discography.looking_path(db).write_text(json.dumps({"Art / Kept / Lost": {"title": "Lost", "artist": "Art", "album": "Kept", "last": 1}}))
db.with_suffix(".queue.json").write_text(json.dumps([{"tool": "download", "songs": ["Art / Kept / Lost"], "title": "Lost", "art": ""}]))
""", data / db.name, source / "Art/Hidden", song := next(root.rglob("*One.flac")))
    before(command, "backup", root)
    settings.parent.rename(config.CONFIG_PATH.parent)  # As install.sh does.
    data.rename(new)
    (saved,) = config.output_dir(db).glob("tunedex-backup-*.zip")

    monkeypatch.delenv("PYTHONPATH")
    monkeypatch.setenv("BROWSER", "true")
    from groovedex import ui

    def now(*arguments) -> None:
        run = groovedex(*arguments)
        output = run.communicate(timeout=60)[0]
        assert run.returncode == 0, output

    def all_there():
        state = ui.Site(root, [source], None).state()
        assert [(album["album"], album["tracks"]) for album in state["albums"]] == [("Kept", 2)]
        assert [Path(suspect["path"]) for suspect in state["suspects"]] == [song] and state["unchecked"] == 0
        assert [folder["name"] for folder in state["hidden"]] == ["Hidden"] and state["noHires"] == ["Art - Kept"]
        assert [row["title"] for row in state["looking"]] == ["Lost"] and [row["album"] for row in state["replaced"]] == ["Gone"]
        assert {row["name"] for row in state["waiting"]} == {"Later"}  # What was imported is not offered again.
        assert state["settings"]["values"]["keep"] == "clean" and state["settings"]["values"]["slskd_key"] is True
    all_there()
    now("status")
    now("config", "prefer=standard")
    assert config.CONFIG_PATH.read_text().startswith("# Mine\n") and config.user_setting("slskd_key") == "secret-key"
    # The new version goes on where the old one stopped, and its backup brings the old state back.
    old_file = next(iter(replaced.files(replaced.replaced_dir(db))))
    now("replaced", "--restore", old_file, "--yes")
    now("import", source, "--only", source / "Art/Later", "--as-is", "--no-lyrics", "--no-check")
    now("hi-res", "--show", "Art - Kept")
    assert count(db, root) == 4
    now("backup", "--restore", saved)
    assert count(db, root) == 2 and config.NO_HIRES_PATH.read_text().split("\n")[0] == "Art - Kept"
