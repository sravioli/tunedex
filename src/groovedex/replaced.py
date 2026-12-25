"""The files that upgrades, `--force` and removals took out of a library: keep, list, restore, delete.

They are in the library's `.replaced` folder, at the path they had in the library. A record
next to it holds what the files themselves do not say: that path (a second copy gets another
name), whether the track is a vinyl rip, and what the check of its audio found.
"""

from __future__ import annotations

import errno
import filecmp
import json
import os
import shutil
from collections.abc import Iterable
from contextlib import contextmanager, suppress
from functools import lru_cache
from pathlib import Path

from beets import config
from beets.library import Album, Item, Library, ReadError
from beets.util import prune_dirs

from .care import Sums, sums_path
from .config import write_whole
from .fields import extras as extras_of
from .fields import marks, original
from .playlist import title_key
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


def write_record(folder: Path, record: dict[str, dict]) -> None:
    write_whole(_record_path(folder), json.dumps(record, ensure_ascii=False, indent=0))


def _verdicts(folder: Path) -> Verdicts:
    return Verdicts(folder.with_suffix(".audio.json"))  # config.verdicts_path


def _move(source: Path, target: Path) -> None:
    """Move a file, also to another disk. `target` is there only once it is whole."""
    try:
        return os.rename(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
    part = target.with_name(f".{os.getpid()}.part")
    try:
        shutil.copy2(source, part)
        os.replace(part, target)
    except BaseException:  # A full disk, Ctrl+C.
        part.unlink(missing_ok=True)
        raise
    try:
        source.unlink()
    except OSError:
        target.unlink()
        raise


def keep(source: Path, library: Path, folder: Path, item: Item | None = None, **more) -> Path:
    """Move a library file to `folder`, and return where it is now. `item`: its song, if it is one. `more`: for the record."""
    relative = source.relative_to(library) if source.is_relative_to(library) else Path(source.name)
    target = folder / relative
    stem, number = target.stem, 1
    while target.exists():
        target = target.with_stem(f"{stem}.{number}")
        number += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    _move(source, target)
    try:
        verdicts = _verdicts(folder)
        # Out of the library's record: another file takes this path, perhaps of the same length and rate.
        entry = verdicts.take(source)
        verdicts.save()
        sums = Sums(sums_path(folder))  # As `_verdicts`.
        if str(source) in sums.entries:
            sums.take(source)
            sums.save()
        write_record(folder, read_record(folder) | {
            str(target.relative_to(folder)): {"path": str(relative), "vinyl": bool(item and item.get("vinyl")), "verdict": entry} | ({"marks": given} if item and (given := marks(item)) else {}) | more})
    except OSError:  # A full disk: the caller does not know yet that the file has moved.
        _move(target, source)
        raise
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


def covers(folder: Path) -> list[Path]:
    """The covers in `folder`, the last one that was replaced at the end."""
    return [path for name, entry in read_record(folder).items() if entry.get("cover") and (path := folder / name).is_file()]


def extras(folder: Path) -> dict[Path, Path]:
    """The files in `folder` that had come along with an album, each with the place that the folder of that album had here."""
    return {path: path.parents[len(Path(entry["extra"]).parts) - 1] for name, entry in read_record(folder).items()
            if entry.get("extra") and (path := folder / name).is_file()}


def free_name(source: Path, folder: Path, name: str) -> str:
    """The name for `source` in `folder`: `name`, or another one if a file has it that is not the same."""
    target = Path(name)
    stem, number = target.stem, 1
    while os.path.lexists(folder / target) and not ((folder / target).is_file() and filecmp.cmp(source, folder / target, shallow=False)):
        target = target.with_stem(f"{stem}.{number}")
        number += 1
    return str(target)


def move_extras(source: Path, folder: Path, names: list[str]) -> list[str]:
    """Move what came along with an album to its new folder. Returns the names there."""
    now = []
    for name in names:
        old = source / name
        if source != folder and old.is_file():
            new = free_name(old, folder, name)
            (folder / new).parent.mkdir(parents=True, exist_ok=True)
            _move(old, folder / new)  # Over the same file, if it is there.
            _prune(old.parent, source)
            name = new
        if (folder / name).is_file():
            now.append(name)
    return list(dict.fromkeys(now))


def set_extras(album: Album, names: list[str]) -> None:
    if names != extras_of(album):
        album["extras"] = json.dumps(names, ensure_ascii=False)
        album.store(inherit=False)


def restore_extras(library: Library, root: Path, folder: Path, paths: list[Path]) -> list[Path]:
    """Bring back what had come along with albums that are here again. Returns the files that stay in `folder`, as their album is not here."""
    record, tracks, homeless = read_record(folder), Tracks(library.items()), []
    for path in paths:
        entry = record[str(path.relative_to(folder))]
        place = (root / original_path(path, folder, record)).parents[len(Path(entry["extra"]).parts) - 1]
        number = tracks.album_at.get(place) or tracks.album_of.get(entry.get("album"))
        if number is None:
            homeless.append(path)
            continue
        album = library.get_album(number)
        target = Path(os.fsdecode(album.item_dir()))
        name = free_name(path, target, entry["extra"])
        put_back(folder, path, target / name)
        set_extras(album, list(dict.fromkeys([*extras_of(album), name])))
    return homeless


def put_back(folder: Path, kept: Path, target: Path) -> None:
    """Move a file out of `folder` to `target`, and forget it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    _move(kept, target)
    record = read_record(folder)
    record.pop(str(kept.relative_to(folder)), None)
    write_record(folder, record)
    _prune(kept.parent, folder)


class Tracks:
    """The tracks of a library, to find the one that took the place of a replaced file."""

    def __init__(self, items: Iterable[Item]) -> None:
        self.by_song: dict[tuple, list[Item]] = {}
        self.album_at: dict[Path, int] = {}
        self.album_of: dict[str, int] = {}
        for item in items:
            # Other copies have the title from before a change by hand.
            for song in {self.song(item), (original(item, "disc") or 1, original(item, "track"), title_key(original(item, "title")))}:
                self.by_song.setdefault(song, []).append(item)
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


def _undo(folder: Path, record: dict, moves: list[tuple[Path, Path]], kept: list[tuple[Path, dict | None]]) -> None:
    """Take back `moves` (where a file is, where it was). `kept`: files of the library with their verdicts."""
    for current, before in reversed(moves):
        before.parent.mkdir(parents=True, exist_ok=True)
        _move(current, before)
        if current.is_relative_to(folder):
            _prune(current.parent, folder)
    verdicts = _verdicts(folder)
    for source, entry in kept:
        verdicts.put(source, entry)
    verdicts.save()
    write_record(folder, record)


def remove(library: Library, root: Path, folder: Path, album: Album) -> None:
    """Take an album out of the library at `root`: its files go to `folder`. All of it or nothing.
    Without beets' own `remove -d`, which deletes for good what no plugin has moved away before."""
    record = read_record(folder)
    # beets deletes nothing outside the library: that is a source of an import that was cut off.
    songs = [item for item in album.items() if item.filepath.is_relative_to(root)]
    cover, names = album.art_filepath, extras_of(album)
    undo: list[tuple[Path, Path]] = []
    kept: list[tuple[Path, dict | None]] = []
    try:
        for item in songs:
            if (source := item.filepath).exists():
                aside = keep(source, root, folder, item)
                undo.append((aside, source))
                kept.append((source, read_record(folder)[str(aside.relative_to(folder))]["verdict"]))
        with _all_or_nothing(library):
            album.remove(delete=False)
    except BaseException:
        _undo(folder, record, undo, kept)
        raise
    with suppress(OSError):  # It stays there then.
        if cover and cover.is_relative_to(root) and cover.is_file():
            keep(cover, root, folder, cover=True, album=album.mb_albumid or "")
    for parent in {item.filepath.parent for item in songs}:
        for path in (path for name in names if (path := parent / name).is_file()):
            with suppress(OSError):
                keep(path, root, folder, extra=str(path.relative_to(parent)), album=album.mb_albumid or "")
                _prune(path.parent, parent)
        prune_dirs(os.fsencode(parent), os.fsencode(root), clutter=config["clutter"].as_str_seq())


def restore(library: Library, root: Path, folder: Path, paths: list[Path], dry_run: bool = False) -> set[int]:
    """Put replaced files back into the library at `root`, and return the albums they are in now.

    The copy that took the place of a file goes to `folder` in turn. All files are restored or none.
    `dry_run`: only find out whether it can be done.
    """
    record, tracks = read_record(folder), Tracks(library.items())
    moves: list[tuple[Path, Item, Path, Item | None]] = []
    targets: set = set()  # The place, the song there, and the library's copy that each file takes the place of.
    for path in paths:
        try:
            old = Item.from_path(os.fsencode(path))
        except ReadError as exc:
            raise ValueError(f"cannot be read, so it stays there: {path}") from exc
        target = root / original_path(path, folder, record)
        now = tracks.now(old, target)
        taken = {target, (target.parent, *tracks.song(old)), *([now.id] if now is not None else [])}
        if taken & targets:
            raise ValueError(f"there are several old copies of {old.title}: restore one of them by itself")
        if target.exists() and (now is None or now.filepath != target):
            raise ValueError(f"another file is in the way: {target}")
        targets |= taken
        moves.append((path, old, target, now))
    if dry_run:
        return set()

    undo: list[tuple[Path, Path]] = []
    kept: list[tuple[Path, dict | None]] = []
    try:
        for path, _, target, now in moves:
            if now is not None and now.filepath.exists():
                source = now.filepath
                aside = keep(source, root, folder, now)
                undo.append((aside, source))
                kept.append((source, read_record(folder)[str(aside.relative_to(folder))]["verdict"]))
            target.parent.mkdir(parents=True, exist_ok=True)
            _move(path, target)
            undo.append((target, path))
        albums = _update_library(library, moves, record, folder, tracks)
    except BaseException:  # Also Ctrl+C: never leave an album half swapped.
        _undo(folder, record, undo, kept)
        raise

    verdicts = _verdicts(folder)
    for path, _, target, _ in moves:
        verdicts.put(target, record.get(str(path.relative_to(folder)), {}).get("verdict"))
        _prune(path.parent, folder)
    verdicts.save()
    gone = {str(path.relative_to(folder)) for path in paths}
    write_record(folder, {name: entry for name, entry in read_record(folder).items()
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
            if now is None:  # A new song in the database. One that is there has its own marks.
                item.update(record.get(str(path.relative_to(folder)), {}).get("marks", {}))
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
    write_record(folder, record)
