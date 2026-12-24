"""`tunedex auto`: import what arrives in the source folders, from a systemd user timer."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

from . import discography, strays
from .config import Failed, organizer_library_db, user_setting
from .importer import pending_albums
from .notify import import_and_notify
from .scan import albums_of, audio_files, still_downloading

RETRY = 24 * 60 * 60  # Seconds until skipped folders get another try: MusicBrainz may have been down.
QUIET = 30 * 60  # Seconds without a new file, so an album is not imported halfway through its download.
UNIT = "tunedex-auto"
RUNS = 50  # How many imports the page lists.


def last_change(folder: Path) -> float:
    """When a file last appeared or changed. ctime: a moved file keeps its old mtime."""
    times = []
    for path in (folder, *audio_files(folder)):
        with suppress(FileNotFoundError):  # An import may be moving it away.
            times.append(path.stat().st_ctime)
    return max(times, default=time.time())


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


def contents(folders: list[Path]) -> dict[str, list[str]]:
    return {str(folder): strays.folder_files(folder) for folder in folders}


def next_try(folders: list[Path], library_db: Path) -> dict:
    """When the timer imports `folders`, if nothing new arrives, and whether it has tried them before."""
    record = record_path(library_db)
    tried = strays.read_contents(record)
    if all(set(strays.folder_files(folder)) <= set(tried.get(str(folder), ())) for folder in folders):
        return {"tried": True, "at": record.stat().st_mtime + RETRY}
    return {"tried": False, "at": max(map(last_change, folders)) + QUIET}


def runs_path(library_db: Path) -> Path:
    return library_db.with_suffix(".auto-runs.json")


def read_runs(library_db: Path) -> list[dict]:
    """What the automatic imports did, newest first."""
    try:
        return json.loads(runs_path(library_db).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def journal_id() -> str:
    """The ID of this run in the systemd journal; "" if its output does not go there."""
    try:
        output = os.fstat(2)
    except OSError:
        return ""
    # A terminal started by systemd has an INVOCATION_ID too, but another stderr.
    in_journal = os.environ.get("JOURNAL_STREAM") == f"{output.st_dev}:{output.st_ino}"
    return os.environ.get("INVOCATION_ID", "") if in_journal else ""


def record_run(library_db: Path, added: list[str], waiting: list[Path], failed: bool) -> None:
    if not (added or waiting or failed):
        return  # The daily retry of the same folders.
    run = {"when": time.time(), "added": added, "waiting": [str(folder) for folder in waiting], "failed": failed, "log": journal_id()}
    path = runs_path(library_db)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps([run, *read_runs(library_db)][:RUNS], ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def log(run_id: str) -> str:
    """What a run printed; "" if systemd no longer keeps it."""
    result = subprocess.run(["journalctl", "--user", "--quiet", "--no-pager", "--all", "--output=cat", f"_SYSTEMD_INVOCATION_ID={run_id}"],
                            capture_output=True, text=True, errors="replace", check=False, timeout=30)
    return result.stdout


def run(sources: list[Path], destination: Path, args: argparse.Namespace, data_dir: Path) -> int:
    """Import what is due, with the options of `tunedex import` in `args`."""
    library_db = organizer_library_db(destination)
    hidden = discography.read_hidden(library_db)  # The person took these off the list on the page.
    pending = [folder for folder in pending_albums(albums_of(sources), library_db)[1] if str(folder) not in hidden]
    if pending and user_setting("slskd_key"):
        try:  # A slow download may add nothing for longer than QUIET.
            coming = discography.arriving([strays.read_folder(folder) for folder in pending], destination, library_db, sources, patient=True)
        except ValueError as exc:  # slskd may be off. The songs that came before that are only a part.
            print(f"Cannot ask slskd what is still downloading: {exc}", file=sys.stderr)
            coming = discography.unsettled([strays.read_folder(folder) for folder in pending], library_db)
        pending = [folder for folder in pending if folder not in coming]
    folders = due(pending, library_db, time.time())
    if not folders:
        return 0  # Silent: the timer asks every few minutes.
    now = contents(folders)  # Before the import: a song that comes during it is still new.
    tried = strays.read_contents(record_path(library_db))
    known = frozenset(folder for folder in folders if not set(strays.folder_files(folder)) - set(tried.get(str(folder), ())))
    code = 1
    try:
        code = import_and_notify(sources, destination, folders, args, data_dir, known,
                                 lambda *result: record_run(library_db, *result))
        return code
    except (KeyboardInterrupt, Failed):  # Failed: the drive is not there.
        code = 130
        raise
    finally:  # A crash too: with the same files it would repeat every few minutes. Not a stop: the rest comes next time.
        if code != 130:
            strays.write_contents(record_path(library_db), now)


def unit_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"


def systemctl(*arguments: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["systemctl", "--user", *arguments], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return subprocess.CompletedProcess(arguments, 1, "", "systemd is not available")


def is_on() -> bool:
    return (unit_dir() / f"{UNIT}.timer").exists() and systemctl("is-enabled", f"{UNIT}.timer").returncode == 0


def last_look() -> float | None:
    """When the timer last ran; None if it has not run since the computer started."""
    when = systemctl("show", f"{UNIT}.timer", "--property=LastTriggerUSec", "--value", "--timestamp=unix").stdout.strip()
    return float(when[1:]) if when.startswith("@") else None


def switch(on: bool) -> None:
    """Turn the timer on or off. A running import is left to finish."""
    if on:
        command = shutil.which("tunedex")
        if not command:
            raise ValueError("the tunedex command is not installed: run install.sh")
        unit_dir().mkdir(parents=True, exist_ok=True)
        (unit_dir() / f"{UNIT}.service").write_text(
            "[Unit]\nDescription=Import new music into the tunedex library\n\n"
            f'[Service]\nType=oneshot\nNice=10\nEnvironment=PYTHONUNBUFFERED=1\nExecStart="{command.replace("%", "%%")}" auto\n', encoding="utf-8")
        (unit_dir() / f"{UNIT}.timer").write_text(
            "[Unit]\nDescription=Look for new music to import every 5 minutes\n\n"
            "[Timer]\nOnActiveSec=1min\nOnUnitInactiveSec=5min\n\n[Install]\nWantedBy=timers.target\n", encoding="utf-8")
        results = [systemctl("daemon-reload"), systemctl("enable", "--now", f"{UNIT}.timer")]
    else:
        results = [systemctl("disable", "--now", f"{UNIT}.timer")] if is_on() else []
    if failed := [result for result in results if result.returncode]:
        raise ValueError(failed[0].stderr.strip() or "systemctl failed")
