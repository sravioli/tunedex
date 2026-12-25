"""What has to follow when songs of the library get another place: what is known about their sound, and the playlists."""

from __future__ import annotations

import os
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path

from beets.library import Item, Library, ReadError

from . import playlist, records, replaced
from .care import Sums, sums_path
from .config import verdicts_path
from .spectrum import Verdicts


def places(items: Iterable[Item]) -> dict[int, Path]:
    """Where each file is, by its inode: beets may give the song another ID when it moves the file."""
    found = {}
    for item in items:
        try:
            found[item.filepath.stat().st_ino] = item.filepath
        except OSError:
            pass  # The file is gone: `check` says so.
    return found


def changes(before: dict[int, Path], items: Iterable[Item]) -> dict[Path, Path]:
    """The files of `before` that have another place now: old path to new path."""
    return {before[inode]: path for inode, path in places(items).items() if before.get(inode, path) != path}


def moved(library: Path, library_db: Path, moves: dict[Path, Path] | None = None) -> None:
    """Call this at the end of each command that moves, replaces or removes songs. `moves`: old path to new path.
    Without it, only songs that took the place of a replaced file, or came back, are found."""
    if moves:
        for known in (Verdicts(verdicts_path(library_db)), Sums(sums_path(library_db))):
            entries = {new: known.take(old) for old, new in moves.items()}  # All before the first `put`: songs may swap their names.
            for path, entry in entries.items():
                if entry:
                    known.put(path, entry)
            known.save()
    _change_lines(library, library_db, moves or {})
    playlist.refresh(library, library_db)


def _change_lines(library: Path, library_db: Path, moves: dict[Path, Path]) -> None:
    """In the playlists that are not smart, name the songs where they are now. All else in them stays."""
    folder = replaced.replaced_dir(library_db)
    record = replaced.read_record(folder)
    tracks = None

    def now(path: Path) -> Path | None:
        nonlocal tracks
        if path in moves:
            return moves[path]
        if path.exists() or not path.is_relative_to(library):
            return None
        relative = str(path.relative_to(library))
        for name in (name for name, entry in record.items() if (entry.get("path") or name) == relative):
            tracks = tracks or replaced.Tracks(Library(str(library_db), directory=str(library)).items())
            with suppress(ReadError):  # The kept file was deleted, or cannot be read.
                if (item := tracks.now(Item.from_path(os.fsencode(folder / name)), path)) and item.filepath.exists():
                    return item.filepath
        return None

    for file in sorted(library.glob("*.m3u*")):
        if playlist.is_smart(file):
            continue
        try:
            playlist.change_lines(file, now)
        except OSError as exc:
            records.note("playlist", f"{file.name} still names songs where they were: {exc}")
