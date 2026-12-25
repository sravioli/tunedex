"""`groovedex backup`: what groovedex knows about a library, in one zip file. Not the music."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path

from . import follow, records, replaced
from .config import NO_HIRES_PATH, Failed, organizer_data_dir, output_dir
from .importer import wait_for_lock

DATABASE = "library.db"
MANIFEST = "tunedex.json"
REPLACED = "library.replaced.json"
# Beside the database. Not the .yaml: groovedex writes it again, and it may hold the Genius token.
RECORDS = (".state.pickle", ".folders.json", ".auto.json", ".auto-runs.json", ".downloads.json", ".hidden.json", ".looking.json", ".discover.json", ".listens.json", ".audio.json", ".import.log", ".sums.json")


def _paths(library_db: Path) -> dict[str, Path]:
    return {f"library{suffix}": library_db.with_suffix(suffix) for suffix in RECORDS} | {"no-hires.txt": NO_HIRES_PATH}


def create(library: Path, library_db: Path, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    with tempfile.TemporaryDirectory(prefix="groovedex-backup-") as temp_name:
        copy = Path(temp_name) / DATABASE
        with closing(sqlite3.connect(library_db)) as source, closing(sqlite3.connect(copy)) as target:
            source.backup(target)
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST, json.dumps({"library": str(library)}))
            archive.write(copy, DATABASE)
            for name, path in _paths(library_db).items():
                if path.exists():
                    archive.write(path, name)
            archive.writestr(REPLACED, json.dumps(replaced.read_record(replaced.replaced_dir(library_db))))
    temporary.replace(output)


def restore(library: Path, library_db: Path, backup: Path, dry_run: bool = False) -> None:
    """Put the data of `backup` in place of the present one. `dry_run`: only find out whether it can be done."""
    try:
        with zipfile.ZipFile(backup) as archive, tempfile.TemporaryDirectory(prefix="groovedex-backup-") as temp_name:
            names = set(archive.namelist())
            if not {MANIFEST, DATABASE} <= names or archive.testzip():
                raise ValueError(f"not a groovedex backup, or damaged: {backup}")
            if (of := json.loads(archive.read(MANIFEST))["library"]) != str(library):
                raise ValueError(f"that is the backup of another library: {of}")
            if dry_run:
                return
            with closing(sqlite3.connect(archive.extract(DATABASE, temp_name))) as source, \
                    closing(sqlite3.connect(library_db)) as target:
                source.backup(target)
            if REPLACED in names:
                # The files themselves are not in the backup: what is known about those of today stays.
                folder = replaced.replaced_dir(library_db)
                replaced.write_record(folder, json.loads(archive.read(REPLACED)) | replaced.read_record(folder))
            for name, path in _paths(library_db).items():
                if name in names:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(archive.read(name))
                else:
                    path.unlink(missing_ok=True)
    except (zipfile.BadZipFile, FileNotFoundError, IsADirectoryError) as exc:
        raise ValueError(f"not a groovedex backup: {backup}") from exc


def run(library: Path, library_db: Path, output: Path | None, restored: Path | None, dry_run: bool = False) -> int:
    lock = wait_for_lock(organizer_data_dir())  # noqa: F841 (held until this process exits)
    stamp = time.strftime("%Y-%m-%d-%H%M%S")
    records.data(dry_run=dry_run)
    if restored and dry_run:
        restore(library, library_db, restored, dry_run=True)
        records.data(file=str(restored))
        print(f"Would restore {restored}. What it replaces would be saved before.")
        return 0
    if restored:
        safety = output_dir(library_db) / f"before-restore-{stamp}.zip"
        if library_db.exists():
            create(library, library_db, safety)
        restore(library, library_db, restored)
        follow.moved(library, library_db)
        print(f"Restored {restored}." + (f"\nWhat it replaced: {safety}" if safety.exists() else ""))
        records.data(file=str(restored))
        print("Run `groovedex check` if the library changed since that backup.")
        return 0
    if not library_db.exists():
        raise Failed(f"nothing to back up: {library} has no groovedex database")
    output = output or output_dir(library_db) / f"groovedex-backup-{stamp}.zip"
    create(library, library_db, output)
    records.data(file=str(output))
    print(f"Backup: {output}\nKeep a copy on another disk. Your music and the settings file are not in it.")
    return 0
