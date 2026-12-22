"""Desktop notifications about the imports that nobody watches."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from beets.library import Library

from .config import added_since, organizer_library_db
from .importer import not_imported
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


def send(text: str) -> None:
    if text:
        try:
            subprocess.run(["notify-send", "--app-name=tunedex", "tunedex", text], check=False, timeout=10,
                           capture_output=True)
        except (OSError, subprocess.TimeoutExpired):
            pass  # No desktop: the log still has it all.


def import_and_notify(sources: list[Path], destination: Path, folders: list[Path], args, data_dir: Path,
                      known: frozenset[Path] = frozenset()) -> int:
    """importer.run, then a notification. `known`: folders whose missing match was reported before."""
    started = time.time()
    library_db = organizer_library_db(destination)
    code = 1
    try:
        code = run_import(sources, destination, folders, args, data_dir)
    finally:  # Also when it crashed.
        imported = {item.album_id for item in Library(str(library_db), directory=str(destination)).items(added_since(started))
                    } if library_db.exists() else set()
        waiting = [folder for folder in not_imported(folders, library_db.with_suffix(".state.pickle"))
                   if folder not in known and folder.is_dir() and not still_downloading(folder)]
        send(message(len(imported), len(waiting), code != 0))
    return code
