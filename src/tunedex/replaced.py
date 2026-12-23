"""The files that upgrades, `--force` and removals took out of a library: keep, list, restore, delete.

They are in the library's `.replaced` folder, at the path they had in the library. A record
next to it holds what the files themselves do not say: that path (a second copy gets another
name), whether the track is a vinyl rip, and what the check of its audio found.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterable
from contextlib import contextmanager, suppress
from functools import lru_cache
from pathlib import Path

from beets.library import Item, Library, ReadError

from .playlist import title_key, write_atomically
from .scan import audio_files
from .spectrum import Verdicts


def replaced_dir(library_db: Path) -> Path:
    return library_db.with_suffix(".replaced")


def _record_path(folder: Path) -> Path:
    return folder.with_name(folder.name + ".json")


def read_record(folder: Path) -> dict[str, dict]:
    try:
        return json.loads(_record_path(folder).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _write_record(folder: Path, record: dict[str, dict]) -> None:
    write_atomically(_record_path(folder), json.dumps(record, ensure_ascii=False, indent=0))


def _verdicts(folder: Path) -> Verdicts:
    return Verdicts(folder.with_suffix(".audio.json"))  # config.verdicts_path


def keep(source: Path, library: Path, folder: Path, *, vinyl: bool = False) -> Path:
    """Move a library file to `folder`, and return where it is now."""
    relative = source.relative_to(library) if source.is_relative_to(library) else Path(source.name)
    target = folder / relative
    stem, number = target.stem, 1
    while target.exists():
        target = target.with_stem(f"{stem}.{number}")
        number += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(source, target)
    verdicts = _verdicts(folder)
    # Out of the library's record: another file takes this path, perhaps of the same length and rate.
    entry = verdicts.take(source)
    verdicts.save()
    _write_record(folder, read_record(folder) | {
        str(target.relative_to(folder)): {"path": str(relative), "vinyl": vinyl, "verdict": entry}})
    return target


@lru_cache(maxsize=5000)
def _tags(path: Path, mtime: float) -> Item | None:  # mtime: a changed file is read again.
    try:
        return Item.from_path(os.fsencode(path))
    except ReadError:
        return None


def files(folder: Path) -> dict[Path, Item]:
    """The files in `folder` with their tags. One that cannot be read is left out."""
    found = {}
    for path in sorted(audio_files(folder)):
        with suppress(FileNotFoundError):  # It may be on its way back to the library.
            if item := _tags(path, path.stat().st_mtime):
                found[path] = item
    return found


class Tracks:
    """The tracks of a library, to find the one that took the place of a replaced file."""

    def __init__(self, items: Iterable[Item]) -> None:
        self.by_song: dict[tuple, list[Item]] = {}
        self.album_at: dict[Path, int] = {}
        self.album_of: dict[str, int] = {}
        for item in items:
            self.by_song.setdefault(self.song(item), []).append(item)
            if item.album_id:
                self.album_at[item.filepath.parent] = item.album_id
                if item.mb_albumid:
                    self.album_of[item.mb_albumid] = item.album_id

    @staticmethod
    def song(item: Item) -> tuple:
        return item.disc or 1, item.track, title_key(item.title)

    def now(self, old: Item, target: Path) -> Item | None:
        """The library's copy of the track `old`, which was at `target`."""
        return next((item for item in self.by_song.get(self.song(old), [])
                     if item.filepath.parent == target.parent
                     or (old.mb_albumid and item.mb_albumid == old.mb_albumid)), None)

    def album(self, old: Item, target: Path) -> int | None:
        return self.album_at.get(target.parent) or self.album_of.get(old.mb_albumid)


def original_path(path: Path, folder: Path, record: dict[str, dict]) -> Path:
    """Where the file was, relative to the library."""
    relative = path.relative_to(folder)
    return Path(record.get(str(relative), {}).get("path") or relative)


def _prune(directory: Path, top: Path) -> None:
    """Remove `directory` and its parents below `top` while they are empty."""
    while directory != top and directory.is_relative_to(top):
        try:
            directory.rmdir()
        except FileNotFoundError:
            pass  # Removed for the file before this one.
        except OSError:
            return  # Not empty.
        directory = directory.parent


def restore(library: Library, root: Path, folder: Path, paths: list[Path]) -> set[int]:
    """Put replaced files back into the library at `root`, and return the albums they are in now.

    The copy that took the place of a file goes to `folder` in turn. All files are restored or none.
    """
    record, tracks = read_record(folder), Tracks(library.items())
    moves: list[tuple[Path, Item, Path, Item | None]] = []
    targets: set[tuple] = set()
    for path in paths:
        old = Item.from_path(os.fsencode(path))
        target = root / original_path(path, folder, record)
        now = tracks.now(old, target)
        song = (target.parent, *tracks.song(old))
        if song in targets:
            raise ValueError(f"there are several old copies of {old.title}: restore one of them by itself")
        if target.exists() and (now is None or now.filepath != target):
            raise ValueError(f"another file is in the way: {target}")
        targets.add(song)
        moves.append((path, old, target, now))

    undo: list[tuple[Path, Path]] = []
    kept: list[tuple[Path, dict | None]] = []
    try:
        for path, _, target, now in moves:
            if now is not None and now.filepath.exists():
                source = now.filepath
                aside = keep(source, root, folder, vinyl=bool(now.get("vinyl")))
                undo.append((aside, source))
                kept.append((source, read_record(folder)[str(aside.relative_to(folder))]["verdict"]))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(path, target)
            undo.append((target, path))
        albums = _update_library(library, moves, record, folder, tracks)
    except BaseException:  # Also Ctrl+C: never leave an album half swapped.
        for current, before in reversed(undo):
            before.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(current, before)
        verdicts = _verdicts(folder)
        for source, entry in kept:
            verdicts.put(source, entry)
        verdicts.save()
        _write_record(folder, record)
        raise

    verdicts = _verdicts(folder)
    for path, _, target, _ in moves:
        verdicts.put(target, record.get(str(path.relative_to(folder)), {}).get("verdict"))
        _prune(path.parent, folder)
    verdicts.save()
    gone = {str(path.relative_to(folder)) for path in paths}
    _write_record(folder, {name: entry for name, entry in read_record(folder).items()
                           if name not in gone or (folder / name).exists()})
    return albums


@contextmanager
def _all_or_nothing(library: Library):
    with library.transaction():
        try:
            yield
        except BaseException:
            library._connection().rollback()  # beets itself commits what was done until the error.
            raise


def _update_library(library: Library, moves: list, record: dict, folder: Path, tracks: Tracks) -> set[int]:
    albums: set[int] = set()
    new_albums: dict[Path, list[Item]] = {}
    with _all_or_nothing(library):
        for path, old, target, now in moves:
            item = now if now is not None else old
            item.path = os.fsencode(target)
            item.read()
            if record.get(str(path.relative_to(folder)), {}).get("vinyl"):
                item["vinyl"] = "yes"
            elif "vinyl" in item:
                del item["vinyl"]
            if now is not None:
                item.store()
                albums.add(item.album_id)
            elif album_id := tracks.album(old, target):
                item.album_id = album_id
                library.add(item)
                albums.add(album_id)
            else:
                new_albums.setdefault(target.parent, []).append(item)
        for items in new_albums.values():
            albums.add(library.add_album(items).id)
    return albums


def delete(folder: Path, paths: list[Path]) -> None:
    """Delete replaced files for good."""
    record = read_record(folder)
    for path in paths:
        path.unlink()
        record.pop(str(path.relative_to(folder)), None)
        _prune(path.parent, folder)
    _write_record(folder, record)
