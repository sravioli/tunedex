"""`groovedex album remove`, `album rematch`, `tags` and `replaced`: change albums that are in the library already."""

from __future__ import annotations

import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from beets.library import Album, Library

from . import ask, follow, playlist, records, replaced
from .check import run_check
from .config import BEET, Failed, elsewhere, make_config, run_beets, write_config
from .fields import open_library
from .importer import level_albums, lock_library, preview_albums
from .lyrics import lyrics_pass

RELEASE_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def album_in(library: Library, folder: Path) -> Album:
    """The album whose files are in `folder`. By folder, as beets gives the ID of a removed album to a new one."""
    folder = folder.expanduser().resolve()
    ids = {item.album_id for item in library.items() if item.album_id and item.filepath.parent.resolve() == folder}
    if len(ids) != 1:
        raise ValueError(f"no album of the library is in {folder}" if not ids else f"several albums are in {folder}")
    return library.get_album(ids.pop())


def remove_albums(root: Path, library_db: Path, album_ids: list[int]) -> list[int]:
    """Remove albums; their files go to the .replaced folder. Returns those that could not be removed."""
    library, failed = Library(str(library_db), directory=str(root)), []
    for album_id in album_ids:
        try:
            replaced.remove(library, root, replaced.replaced_dir(library_db), library.get_album(album_id))
        except OSError as exc:
            print(exc, file=sys.stderr)
            album = library.get_album(album_id)
            records.problem("not removed", album and album.items()[0].filepath.parent, str(exc))
            failed.append(album_id)
    follow.moved(root, library_db)
    return failed


def remove(root: Path, library_db: Path, data_dir: Path, folder: Path, yes: bool, dry_run: bool = False) -> int:
    if not yes and not dry_run:
        ask.need("use --yes, or --dry-run")
    lock = lock_library(root, library_db, data_dir)  # noqa: F841 (held until this process exits)
    album = album_in(Library(str(library_db), directory=str(root)), folder)
    name = f"{album.albumartist} - {album.album}"
    records.data(dry_run=dry_run)
    if dry_run:
        records.data(removed=[str(folder)])
        print(f"Would remove {name} ({len(album.items())} songs). Its files would go to {replaced.replaced_dir(library_db)}")
        return 0
    if not yes:
        ask.confirm(f"Remove {name}? Its files go to {replaced.replaced_dir(library_db)}", "use --yes", "Nothing removed.")
    if remove_albums(root, library_db, [album.id]):
        print(f"Could not remove {name}.", file=sys.stderr)
        return 1
    records.data(removed=[str(folder)])
    print(f"Removed {name}. `groovedex replaced --restore` can put it back.")
    return 0


def rematch(root: Path, library_db: Path, data_dir: Path, folder: Path, release: str, lyrics_jobs: int,
            dry_run: bool = False) -> int:
    """Tag an album of the library again, as another MusicBrainz release."""
    if not (found := RELEASE_ID.search(release.lower())):
        raise ValueError(f"not a MusicBrainz release ID or link: {release}")
    release = found[0]
    records.data(dry_run=dry_run)
    lock = lock_library(root, library_db, data_dir)  # noqa: F841 (held until this process exits)
    library = Library(str(library_db), directory=str(root))
    album = album_in(library, folder)
    name = f"{album.albumartist} - {album.album}"
    if album.mb_albumid == release:
        print(f"{name} is that release already.")
        records.data(album={"artist": album.albumartist, "album": album.album, "folder": str(folder)})
        return 0
    if any(other.mb_albumid == release for other in library.albums()):
        raise ValueError("the library has that release already: remove one of the two albums instead")
    if dry_run:
        # The preview gives the album for the result, too.
        if preview_albums(sorted({item.filepath.parent for item in album.items()}), root, auto=True, release=release):
            raise Failed(f"{name}: MusicBrainz did not give that release. Try again in a minute.")
        print(f"{name} would become that release. Nothing was changed.")
        return 0
    before = follow.places(album.items())

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".yaml", prefix="groovedex-run-") as run_config:
        run_config.write(make_config(root, library_db, auto=True, chosen=True, rematch=True))
        run_config.flush()
        code = run_beets([*BEET, "-c", run_config.name, "import", "-L", "--search-id", release, f"id:{album.id}"])
        # beets exits with 0 when it found no release, too.
        library = Library(str(library_db), directory=str(root))
        new = next((other for other in library.albums() if other.mb_albumid == release), None)
        if new is None:
            raise Failed(f"{name} was not changed: MusicBrainz did not give that release. Try again in a minute.")
        # The import keeps the cover it has, which may be that of the other release.
        cover = run_beets([*BEET, "-c", run_config.name, "fetchart", "-f", f"id:{new.id}"])

    from .edit import set_again  # It needs this module.
    by_hand = set_again(root, library_db)
    items = list(new.items())
    follow.moved(root, library_db, follow.changes(before, items))
    config_path = write_config(root, library_db)
    late = {"the match": code == 0, "the cover": cover == 0, "the changes by hand": by_hand, "the loudness": level_albums(config_path, library, {new.id})}
    for step in (step for step, worked in late.items() if not worked):
        records.problem("step failed", items[0].filepath.parent, f"beets reported an error: {step}")
    records.data(album={"artist": new.albumartist, "album": new.album, "folder": str(items[0].filepath.parent)})
    print(f"\n{name} is now {new.albumartist} - {new.album}, {len(items)} track(s).")
    if len(items) < len(before):
        print(f"{len(before) - len(items)} track(s) are not on that release and stay in the old album.")
    paths = [item.filepath for item in items]
    worked = lyrics_pass(config_path, paths, lyrics_jobs, False) and all(late.values())
    if not worked:
        print("The match is changed, but beets reported an error in a later step, see above.", file=sys.stderr)
    return int(run_check(data_dir, root, paths) != 0 or not worked)


def update_tags(root: Path, library_db: Path, data_dir: Path, folder: Path | None = None, dry_run: bool = False) -> int:
    """Take the tags of all albums, or of the one in `folder`, from MusicBrainz again. The files keep their places."""
    records.data(dry_run=dry_run)
    lock = lock_library(root, library_db, data_dir)  # noqa: F841 (held until this process exits)
    query = []
    if folder:
        album = album_in(Library(str(library_db), directory=str(root)), folder)
        if not album.mb_albumid or elsewhere(album.mb_albumid):
            raise Failed(f"{album.albumartist} - {album.album} has no MusicBrainz match: choose one with `groovedex album rematch`")
        query = [f"id:{album.id}"]

    def songs(database: Path) -> dict[int, dict]:
        """The tags of each song that have a value."""
        return {item.id: {name: value for name, value in dict(item).items() if value and name != "mtime"}
                for item in Library(str(database), directory=str(root)).items()}
    before = songs(library_db)
    with tempfile.TemporaryDirectory(prefix="groovedex-tags-") as temp:
        database, said = library_db, Path(temp) / "said.txt"
        if dry_run:  # beets changes a copy of the database, and no file.
            database = Path(temp) / library_db.name
            with closing(sqlite3.connect(library_db)) as old, closing(sqlite3.connect(database)) as new:
                old.backup(new)
        config_path = write_config(root, database)
        print("Asking MusicBrainz, about one second for each album...", flush=True)
        with said.open("w") as errors:
            code = run_beets([*BEET, "-c", str(config_path), "mbsync", "-M", *(["-W"] if dry_run else []), *query], stderr=errors)
        lines = said.read_text(errors="replace").splitlines()
        from .edit import restore_edits, set_again  # It needs this module.
        by_hand = True
        if dry_run:
            restore_edits(open_library(root, database))
        else:
            by_hand = set_again(root, database)
        after = songs(database)
    print(*lines, sep="\n", file=sys.stderr)
    # beets ends with 0 after these, too.
    unanswered = [found[1] for line in lines if (found := re.search(r"Release ID (?!https:|\d+ )\S+ not found for album (.+)", line))]
    unwritten = [line for line in lines if "error writing" in line]
    for name in unanswered:
        records.problem("service", None, f"MusicBrainz did not give the release of {name}")
    for line in unwritten:
        records.problem("step failed", None, line)
    if code:
        records.problem("step failed", None, f"beets reported an error (exit code {code})")
    if not by_hand:
        records.problem("step failed", None, "some changes by hand could not be set again")
    changed = sum(before.get(song) != tags for song, tags in after.items())
    records.data(songs=changed)
    if not dry_run:
        playlist.refresh(root, library_db)  # The genres may be others.
    print(f"\n{'Would change' if dry_run else 'Changed'} the tags of {changed} song(s).")
    if unanswered:
        print(f"MusicBrainz did not give the release of {len(unanswered)} album(s), try again later:", *(f"  {name}" for name in unanswered), sep="\n")
    return int(bool(code or unanswered or unwritten or not by_hand))


def manage_replaced(root: Path, library_db: Path, data_dir: Path, restore: list[Path], delete: list[Path], yes: bool,
                    dry_run: bool = False) -> int:
    """List the replaced files, or restore or delete some: files, or folders with all they hold."""
    folder = replaced.replaced_dir(library_db)

    def chosen(paths: list[Path]) -> list[Path]:
        found: set[Path] = set()
        for path in paths:
            path = Path(os.path.abspath(folder / path.expanduser()))  # Also relative to the folder.
            inside = {file for file in (*replaced.audio_files(folder), *replaced.covers(folder), *replaced.extras(folder)) if file == path or path in file.parents}
            if not inside:
                raise ValueError(f"no replaced files in {path}")
            found |= inside
        return sorted(found)

    if delete and not yes and not dry_run:
        ask.need("use --yes, or --dry-run")
    if not restore and not delete:
        albums: dict[Path, list[str]] = {}
        for path, item in replaced.files(folder).items():
            records.data(files=[str(path.relative_to(folder))])
            albums.setdefault(path.parent.relative_to(folder), []).append(f"    {path.name} ({item.format} {item.bitdepth}/{item.samplerate})")
        for album, names in albums.items():
            print(f"  {album}", *names, sep="\n")
        for path in replaced.covers(folder):
            records.data(covers=[str(path.relative_to(folder))])
            print(f"  {path.relative_to(folder)} (cover)")
        for path in replaced.extras(folder):
            records.data(extras=[str(path.relative_to(folder))])
            print(f"  {path.relative_to(folder)} (came along with the album)")
        print(f"\n{sum(map(len, albums.values()))} song(s) in {folder}. --restore puts them back, --delete removes them for good.")
        return 0

    lock = lock_library(root, library_db, data_dir)  # noqa: F841 (held until this process exits)
    paths = chosen(delete or restore)
    pictures = [path for path in replaced.covers(folder) if path in paths]
    if restore:  # Of a whole folder only the cover that it had last: an album has one.
        named = {Path(os.path.abspath(folder / path.expanduser())) for path in restore}
        last = {path.parent: path for path in pictures}
        pictures = [path for path in pictures if path in named or path == last[path.parent] and named.isdisjoint(pictures)]
    others = [path for path in replaced.extras(folder) if path in paths]
    songs = [path for path in paths if path not in replaced.covers(folder) and path not in others]
    paths = [*songs, *pictures, *others]
    names = [str(path.relative_to(folder)) for path in paths]
    records.data(dry_run=dry_run)
    if dry_run:
        if restore:
            replaced.restore(Library(str(library_db), directory=str(root)), root, folder, songs, dry_run=True)
        records.data(**{"deleted" if delete else "restored": names})
        print(f"Would {'delete for good' if delete else 'restore'} ({len(paths)}):", *(f"  {name}" for name in names), sep="\n")
        return 0
    if delete:
        if not yes:
            ask.confirm(f"Delete {len(paths)} file(s) for good?", "use --yes", "Nothing deleted.")
        replaced.delete(folder, paths)
        records.data(deleted=names)
        print(f"Deleted {len(paths)} file(s).")
        return 0
    library = Library(str(library_db), directory=str(root))
    changed = replaced.restore(library, root, folder, songs) if songs else set()
    follow.moved(root, library_db)
    worked = level_albums(write_config(root, library_db), library, changed)
    if not worked:
        records.problem("step failed", None, "beets reported an error: the loudness of the albums")
    from .edit import set_again  # It needs this module.
    worked &= set_again(root, library_db)  # The old copy may have the tags from before a change by hand.
    if pictures:
        from .covers import restore as restore_cover  # It needs this module.
        for path in pictures:
            if not restore_cover(root, library_db, path):
                names.remove(str(path.relative_to(folder)))
                worked = False
    if others:
        for path in replaced.restore_extras(open_library(root, library_db), root, folder, others):
            records.problem("step failed", path, "the album of this file is not in the library")
            names.remove(str(path.relative_to(folder)))
            worked = False
    records.data(restored=names)
    print(f"Restored {len(names)} file(s). The copies that had taken their place are in {folder} now.")
    return int(not worked)
