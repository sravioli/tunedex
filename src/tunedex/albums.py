"""`tunedex remove`, `rematch` and `replaced`: change an album that is in the library already."""

from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

from beets.library import Album, Library

from . import replaced
from .check import run_check
from .config import BEET, make_config, run_beets, user_setting, verdicts_path, write_config
from .importer import level_albums, wait_for_lock
from .lyrics import lyrics_pass
from .spectrum import Verdicts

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
    with tempfile.TemporaryDirectory(prefix="tunedex-remove-") as temp_name:
        config_path = Path(temp_name) / "beets.yaml"
        # force: quality_upgrade keep_all moves every removed file to `replaced` instead of deleting it.
        config_path.write_text(make_config(root, library_db, force=True), encoding="utf-8")
        # -p: only quality_upgrade, which keeps the files; -f: the caller has asked.
        return [album_id for album_id in album_ids
                if run_beets([*BEET, "-c", str(config_path), "-p", "quality_upgrade",
                              "remove", "-a", "-d", "-f", f"id:{album_id}"])]


def confirm(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:  # No terminal (e.g. a script): never remove without an answer.
        return False


def remove(root: Path, library_db: Path, data_dir: Path, folder: Path, yes: bool) -> int:
    lock = wait_for_lock(data_dir)  # noqa: F841 (held until this process exits)
    album = album_in(Library(str(library_db), directory=str(root)), folder)
    name = f"{album.albumartist} - {album.album}"
    if not yes and not confirm(f"Remove {name}? Its files go to {replaced.replaced_dir(library_db)}"):
        print("Nothing removed.")
        return 1
    if remove_albums(root, library_db, [album.id]):
        print(f"Could not remove {name}.", file=sys.stderr)
        return 1
    print(f"Removed {name}. `tunedex replaced` can put it back.")
    return 0


def rematch(root: Path, library_db: Path, data_dir: Path, folder: Path, release: str, lyrics_jobs: int) -> int:
    """Tag an album of the library again, as another MusicBrainz release."""
    if not (found := RELEASE_ID.search(release.lower())):
        raise ValueError(f"not a MusicBrainz release ID or link: {release}")
    release = found[0]
    lock = wait_for_lock(data_dir)  # noqa: F841 (held until this process exits)
    library = Library(str(library_db), directory=str(root))
    album = album_in(library, folder)
    name = f"{album.albumartist} - {album.album}"
    if album.mb_albumid == release:
        print(f"{name} is that release already.")
        return 0
    if any(other.mb_albumid == release for other in library.albums()):
        raise ValueError("the library has that release already: remove one of the two albums instead")
    # beets moves the files within the library and gives them new IDs; their inodes stay.
    before = {item.filepath.stat().st_ino: item.filepath for item in album.items() if item.filepath.exists()}

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".yaml", prefix="tunedex-run-") as run_config:
        run_config.write(make_config(root, library_db, auto=True, chosen=True, rematch=True,
                                     genius_token=user_setting("genius_token")))
        run_config.flush()
        code = run_beets([*BEET, "-c", run_config.name, "import", "-L", "--search-id", release, f"id:{album.id}"])
        # beets exits with 0 when it found no release, too.
        library = Library(str(library_db), directory=str(root))
        new = next((other for other in library.albums() if other.mb_albumid == release), None)
        if new is None:
            print(f"{name} was not changed: MusicBrainz did not give that release. Try again in a minute.", file=sys.stderr)
            return code or 1
        # The import keeps the cover it has, which may be that of the other release.
        run_beets([*BEET, "-c", run_config.name, "fetchart", "-f", f"id:{new.id}"])

    items = list(new.items())
    verdicts = Verdicts(verdicts_path(library_db))
    moved = [(item.filepath, verdicts.take(old)) for item in items if item.filepath.exists()
             and (old := before.get(item.filepath.stat().st_ino)) and old != item.filepath]
    for path, entry in moved:
        verdicts.put(path, entry)
    verdicts.save()
    config_path = write_config(root, library_db)
    level_albums(config_path, library, {new.id})
    print(f"\n{name} is now {new.albumartist} - {new.album}, {len(items)} track(s).")
    if len(items) < len(before):
        print(f"{len(before) - len(items)} track(s) are not on that release and stay in the old album.")
    paths = [item.filepath for item in items]
    lyrics_pass(config_path, paths, lyrics_jobs, False)
    return run_check(data_dir, root, paths)


def manage_replaced(root: Path, library_db: Path, data_dir: Path, restore: list[Path], delete: list[Path], yes: bool) -> int:
    """List the replaced files, or restore or delete some: files, or folders with all they hold."""
    folder = replaced.replaced_dir(library_db)

    def chosen(paths: list[Path]) -> list[Path]:
        found: set[Path] = set()
        for path in paths:
            path = Path(os.path.abspath(folder / path.expanduser()))  # Also relative to the folder.
            inside = {file for file in replaced.audio_files(folder) if file == path or path in file.parents}
            if not inside:
                raise ValueError(f"no replaced files in {path}")
            found |= inside
        return sorted(found)

    if not restore and not delete:
        albums: dict[Path, list[str]] = {}
        for path, item in replaced.files(folder).items():
            albums.setdefault(path.parent.relative_to(folder), []).append(f"    {path.name} ({item.format} {item.bitdepth}/{item.samplerate})")
        for album, names in albums.items():
            print(f"  {album}", *names, sep="\n")
        print(f"\n{sum(map(len, albums.values()))} file(s) in {folder}. --restore puts them back, --delete removes them for good.")
        return 0

    lock = wait_for_lock(data_dir)  # noqa: F841 (held until this process exits)
    if delete:
        paths = chosen(delete)
        if not yes and not confirm(f"Delete {len(paths)} file(s) for good?"):
            print("Nothing deleted.")
            return 1
        replaced.delete(folder, paths)
        print(f"Deleted {len(paths)} file(s).")
        return 0
    paths = chosen(restore)
    library = Library(str(library_db), directory=str(root))
    changed = replaced.restore(library, root, folder, paths)
    level_albums(write_config(root, library_db), library, changed)
    print(f"Restored {len(paths)} file(s). The copies that had taken their place are in {folder} now.")
    return 0
