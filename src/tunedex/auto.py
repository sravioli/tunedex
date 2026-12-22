"""`tunedex auto`: import what arrives in the source folders, from a systemd user timer."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import strays
from .config import organizer_library_db
from .importer import pending_albums
from .notify import import_and_notify
from .scan import albums_of, audio_files, still_downloading

RETRY = 24 * 60 * 60  # Seconds until skipped folders get another try: MusicBrainz may have been down.
QUIET = 30 * 60  # Seconds without a new file, so an album is not imported halfway through its download.
UNIT = "tunedex-auto"


def last_change(folder: Path) -> float:
    """When a file last appeared or changed. ctime: a moved file keeps its old mtime."""
    return max(path.stat().st_ctime for path in (folder, *audio_files(folder)))


def record_path(library_db: Path) -> Path:
    return library_db.with_suffix(".auto.json")


def due(pending: list[Path], library_db: Path, now: float) -> list[Path]:
    """The folders to import now: none unless one has files that no automatic import has tried,
    so an album without a sure match is looked up again once a day, not every few minutes.
    Then all of them, as the new songs may complete a folder that was skipped before."""
    quiet = [folder for folder in pending if not still_downloading(folder) and now - last_change(folder) >= QUIET]
    record = record_path(library_db)
    tried = strays.read_contents(record)
    retry = record.exists() and now - record.stat().st_mtime >= RETRY
    new = any(set(strays.folder_files(folder)) - set(tried.get(str(folder), ())) for folder in quiet)
    return quiet if retry or new else []


def remember(folders: list[Path], library_db: Path) -> None:
    strays.write_contents(record_path(library_db), {str(folder): strays.folder_files(folder) for folder in folders})


def run(sources: list[Path], destination: Path, args: argparse.Namespace, data_dir: Path) -> int:
    """Import what is due, with the options of `tunedex import` in `args`."""
    library_db = organizer_library_db(destination)
    folders = due(pending_albums(albums_of(sources), library_db)[1], library_db, time.time())
    if not folders:
        return 0  # Silent: the timer asks every few minutes.
    tried = strays.read_contents(record_path(library_db))
    known = frozenset(folder for folder in folders if not set(strays.folder_files(folder)) - set(tried.get(str(folder), ())))
    try:
        return import_and_notify(sources, destination, folders, args, data_dir, known)
    finally:  # A crash too: with the same files it would repeat every few minutes.
        remember(folders, library_db)


def unit_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"


def systemctl(*arguments: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["systemctl", "--user", *arguments], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return subprocess.CompletedProcess(arguments, 1, "", "systemd is not available")


def is_on() -> bool:
    return (unit_dir() / f"{UNIT}.timer").exists() and systemctl("is-enabled", f"{UNIT}.timer").returncode == 0


def switch(on: bool) -> None:
    """Turn the timer on or off. A running import is left to finish."""
    if on:
        command = shutil.which("tunedex")
        if not command:
            raise ValueError("the tunedex command is not installed: run install.sh")
        unit_dir().mkdir(parents=True, exist_ok=True)
        (unit_dir() / f"{UNIT}.service").write_text(
            "[Unit]\nDescription=Import new music into the tunedex library\n\n"
            f'[Service]\nType=oneshot\nNice=10\nExecStart="{command.replace("%", "%%")}" auto\n', encoding="utf-8")
        (unit_dir() / f"{UNIT}.timer").write_text(
            "[Unit]\nDescription=Look for new music to import every 5 minutes\n\n"
            "[Timer]\nOnActiveSec=1min\nOnUnitInactiveSec=5min\n\n[Install]\nWantedBy=timers.target\n", encoding="utf-8")
        results = [systemctl("daemon-reload"), systemctl("enable", "--now", f"{UNIT}.timer")]
    else:
        results = [systemctl("disable", "--now", f"{UNIT}.timer")] if is_on() else []
    if failed := [result for result in results if result.returncode]:
        raise ValueError(failed[0].stderr.strip() or "systemctl failed")
