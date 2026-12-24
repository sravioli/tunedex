"""Desktop notifications about the imports that nobody watches."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .config import organizer_library_db
from .importer import Options, albums_added, not_imported
from .importer import run as run_import
from .scan import still_downloading


def message(imported: int, waiting: int, failed: bool) -> str:
    """What to say about an import; "" if it is not worth a notification."""
    parts = []
    if imported:
        parts.append(f"Added music to {imported} album{'s' * (imported != 1)}")
    if waiting:
        parts.append(f"{waiting} folder{'s' * (waiting != 1)} not imported: choose the match in tunedex ui")
    if failed:
        parts.append("There were problems, see the log")
    return ". ".join(parts)


def news(releases: list[dict]) -> str:
    """What to say about new releases; "" if there is none."""
    names = [f"{release['title']} by {release['artist']}" for release in releases]
    return f"New: {', '.join(names[:3])}{f' and {len(names) - 3} more' if len(names) > 3 else ''}" if names else ""


def send(text: str) -> None:
    if text:
        try:
            subprocess.run(["notify-send", "--app-name=tunedex", "tunedex", text], check=False, timeout=10,
                           capture_output=True)
        except (OSError, subprocess.TimeoutExpired):
            pass  # No desktop: the log still has it all.


def import_and_notify(sources: list[Path], destination: Path, folders: list[Path], options: Options, data_dir: Path,
                      known: frozenset[Path] = frozenset(), report=None) -> int:
    """importer.run, then a notification. `known`: folders whose missing match was reported before.
    `report` gets the names of the albums, the folders without a match, and whether there were problems."""
    library_db = organizer_library_db(destination)
    code = 1
    try:
        code = run_import(sources, destination, folders, options, data_dir)
    except KeyboardInterrupt:
        code = 130
        raise
    finally:  # Also when it crashed.
        # `started` is not set if it ended before it imported anything.
        added = albums_added(library_db, destination, options.started) if options.started else []
        imported = sorted(f"{album['album']} by {album['artist']}" if album["album"] else "A song" for album in added)
        waiting = [folder for folder in not_imported(folders, library_db.with_suffix(".state.pickle"))
                   if folder not in known and folder.is_dir() and not still_downloading(folder)]
        failed = code not in (0, 130)  # A stop, as by a shutdown, is no problem.
        send(message(len(imported), len(waiting) if code != 130 else 0, failed))
        if report:
            report(imported, waiting if code != 130 else [], failed)
    return code
