"""Run beets imports, previews and their summaries."""

from __future__ import annotations

import argparse
import fcntl
import os
import sys
import tempfile
import time
from pathlib import Path

from beets.importer.state import ImportState
from beets.library import Library

from . import strays
from .check import run_check
from .config import BEET, added_since, make_config, organizer_library_db, run_beets, user_setting, write_config
from .lyrics import lyrics_pass
from .missing import print_missing_tracks
from .scan import still_downloading


def skipped_albums(log_text: str) -> list[Path]:
    """Album folders that beets skipped ("skip" lines of the import log) and that still exist."""
    albums: dict[Path, None] = {}
    for line in log_text.splitlines():
        status, _, paths = line.partition(" ")
        if status == "skip" and paths:
            # A multi-disc album is logged as its disc folders: retry their album folder.
            album = Path(os.path.commonpath(paths.split("; ")))
            if album.is_dir():
                albums[album] = None
    return list(albums)


def not_imported(albums: list[Path], statefile: Path) -> list[Path]:
    """The albums beets has not imported yet, by its incremental-import history."""
    if not statefile.exists():
        return albums
    history = ImportState(readonly=True, path=os.fsencode(statefile)).taghistory
    imported = {Path(os.fsdecode(path)) for paths in history for path in paths}
    # A multi-disc album is recorded as its disc folders.
    return [album for album in albums
            if album not in imported and not any(path.parent == album for path in imported)]


def contents_path(library_db: Path) -> Path:
    """The record of the files in each imported folder (strays.write_contents)."""
    return library_db.with_suffix(".folders.json")


def pending_albums(albums: list[Path], library_db: Path) -> tuple[list[Path], list[Path]]:
    """The imported folders that got more songs since, and all the folders to import (those included)."""
    more_songs = strays.grown({str(album): strays.folder_files(album) for album in albums},
                              strays.read_contents(contents_path(library_db)))
    new = set(not_imported(albums, library_db.with_suffix(".state.pickle")))
    return more_songs, [album for album in albums if album in new or album in more_songs]


def beet_import_command(config_path: Path, album_dirs: list[Path],
                        log: Path | None = None, release: str = "") -> list[str]:
    return [
        # No --group-albums: it records files, not the folder, so incremental
        # re-runs would never recognise the album as already imported.
        *BEET, "-c", str(config_path), "import", *(["-l", str(log)] if log else []),
        *(["--search-id", release] if release else []),
        *map(str, album_dirs),
    ]


def preview_albums(album_dirs: list[Path], final_destination: Path,
    auto: bool = False, fingerprint: bool = False, partial: bool = False, incomplete: bool = False,
) -> int:
    """Match albums into a throwaway DB, in place, and print beets' planned paths.

    Nothing is copied or written: the import leaves files where they are and
    `beet move --pretend` only reports where they would go.
    """
    with tempfile.TemporaryDirectory(prefix="tunedex-preview-") as temp_name:
        temp_root = Path(temp_name)
        config_path = temp_root / "beets.yaml"
        config_path.write_text(
            make_config(final_destination, temp_root / "library.db", preview=True, auto=auto,
                        fingerprint=fingerprint, partial=partial, incomplete=incomplete),
            encoding="utf-8",
        )
        print("Matching releases...", flush=True)
        result = run_beets(beet_import_command(config_path, album_dirs))
        if result.returncode != 0:
            print(f"Preview import failed (exit code {result.returncode}).", file=sys.stderr)
            return result.returncode
        print("\nProposed destination paths:", flush=True)
        # Exits non-zero with "No matching items found" when every album was skipped.
        return run_beets([*BEET, "-c", str(config_path), "move", "--pretend"])


def wait_for_lock(data_dir: Path):
    """Take the lock that imports and lyrics runs share; it is held until the returned file is closed.

    Two runs at once (e.g. a torrent finishing during `tunedex lyrics`) would write
    the same beets database and files.
    """
    lock = (data_dir / "import.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Waiting for another tunedex import or lyrics run to finish...", flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


IMPORT_LOG_GROUPS = {
    "skip": "Skipped, no confident match (run `tunedex retry` to choose one)",
    "asis": "Imported as-is, without a MusicBrainz match",
    # beets logs "keep" even when the upgrade then took no track.
    "duplicate-keep": "Already in the library: a track replaced the old one only if better quality",
    "duplicate-skip": "Already in the library: skipped",
    "duplicate-replace": "Already in the library: replaced (--force)",
}


def import_log_summary(log_text: str, source: Path) -> list[str]:
    """Group a beets import log ("status path" lines) into readable console lines."""
    groups: dict[str, list[str]] = {}
    for line in log_text.splitlines():
        status, _, paths = line.partition(" ")
        if status in IMPORT_LOG_GROUPS and paths:
            path = Path(paths.split("; ")[0])
            groups.setdefault(status, []).append(
                # Importing one album folder: its relative path would be ".".
                str(path.relative_to(source)) if path.is_relative_to(source) and path != source else str(path)
            )
    lines = []
    for status, title in IMPORT_LOG_GROUPS.items():
        if status in groups:
            lines.append(f"\n{title} ({len(groups[status])}):")
            lines.extend(f"  {name}" for name in groups[status])
    return lines



def level_album_gain(config_path: Path, library_db: Path, destination: Path, since: float) -> None:
    """Compute the album gain again where tracks added since `since` joined older ones:
    it was measured on the new tracks alone."""
    library = Library(str(library_db), directory=str(destination))
    album_ids = {item.album_id for item in library.items(added_since(since)) if item.album_id}
    uneven = [album_id for album_id in sorted(album_ids)
              if len({item.rg_album_gain for item in library.get_album(album_id).items()}) > 1]
    for album_id in uneven:
        run_beets([*BEET, "-c", str(config_path), "replaygain", "-a", "-f", "-w", f"id:{album_id}"])


def run(source: Path, destination: Path, albums: list[Path], args: argparse.Namespace, data_dir: Path) -> int:
    """Import `albums` (found under `source`) into `destination` with the options in `args`."""
    downloading = [album for album in albums if still_downloading(album)]
    if downloading:
        print(f"Skipping {len(downloading)} album(s) still downloading (incomplete files):", file=sys.stderr)
        for album in downloading:
            print(f"  {album}", file=sys.stderr)
        albums = [album for album in albums if album not in downloading]
        if not albums:
            return 1

    print(f"Source:      {source}")
    print(f"Destination: {destination}")
    print(f"Albums found: {len(albums)}")

    library_db = organizer_library_db(destination)
    statefile = library_db.with_suffix(".state.pickle")
    lock = None if args.dry_run else wait_for_lock(data_dir)  # noqa: F841 (held until this process exits)
    # Listed before the import: a file that arrives during it is new to the next run.
    contents = {str(album): strays.folder_files(album) for album in albums}
    more_songs, pending = ([], albums) if args.force else pending_albums(albums, library_db)
    if more_songs:
        print(f"\nFolders with new songs since they were imported ({len(more_songs)}):")
        print("\n".join(f"  {album}" for album in more_songs))
    if len(pending) < len(albums):
        print(f"Already imported, passed over: {len(albums) - len(pending)}")
    plan = strays.plan([strays.read_folder(album) for album in pending],
                       strays.library_albums(library_db, destination), args.force)
    if plan.strays:
        print(f"\nSongs for an album in another folder or in the library ({len(plan.strays)}), imported last:")
        for stray in plan.strays:
            print(f"  {stray.path.name}: {', '.join(track.title for track in stray.tracks)}")
    batches = [([folder.path for folder in group], incomplete)
               for group, incomplete in ((plan.normal, False), (plan.incomplete, True)) if group]
    release, as_is = getattr(args, "release", None) or "", getattr(args, "as_is", False)  # `import` only.
    if release and pending:
        # The user chose: the largest folder is that release, and the other ones join it.
        folders = sorted((*plan.normal, *plan.incomplete, *plan.strays), key=lambda f: (-len(f.tracks), str(f.path)))
        plan = strays.Plan(normal=folders[:1], strays=folders[1:])
        batches = [([folders[0].path], False)]

    if args.dry_run:
        print(
            "DRY RUN: MusicBrainz matching runs normally against a temporary database; "
            "no file is copied, moved or written.\n"
            "Lyrics, artwork and ReplayGain are skipped, and so are the songs imported last."
        )
        try:
            result_code = max([preview_albums(folders, destination, args.auto, args.fingerprint, args.partial, incomplete)
                               for folders, incomplete in batches], default=0)
        except KeyboardInterrupt:
            print("\nPreview interrupted. Temporary files will be removed.", file=sys.stderr)
            return 130
        print(f"\nPreview finished. Albums checked: {sum(len(folders) for folders, _ in batches)}.")
        return 1 if result_code else 0

    destination.mkdir(parents=True, exist_ok=True)
    import_started = time.time()
    config_path = write_config(destination, library_db)
    # beets appends here every album it skipped or imported as-is.
    import_log = library_db.with_suffix(".import.log")
    # The log is appended to on every run: only this run's part is summarized.
    log_start = import_log.stat().st_size if import_log.exists() else 0

    print(f"The source files will be {'moved' if args.move else 'copied'}.")
    if not args.force:
        print("Albums already in the library replace only tracks they have in better quality; "
              f"replaced files go to {library_db.with_suffix('.replaced')} "
              "(use --force to re-import whole albums).")
    print(f"tunedex database: {library_db}")
    print("This database is isolated from your regular beets library. Manage it later with:")
    print(f"  BEETSDIR={data_dir} beet -c {config_path} ls")
    if args.auto:
        print("--auto: strong matches are applied; uncertain albums are skipped.\n")
    else:
        print("Beets will ask you to confirm each MusicBrainz match.\n")

    def beets_import(folders: list[Path], release: str = "", **options) -> int:
        """One beets run: its threaded pipeline reads, fingerprints and looks up the next
        albums while you answer the prompt for the current one."""
        options = {"force": args.force, "partial": args.partial, "as_is": as_is} | options
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".yaml", prefix="tunedex-run-", delete=False,
        ) as run_config:
            run_config.write(make_config(
                destination, library_db, lyrics=not args.no_lyrics, move=args.move, auto=args.auto or bool(release),
                fingerprint=args.fingerprint, genius_token=user_setting("genius_token"), **options,
            ))
        try:
            returncode = run_beets(beet_import_command(Path(run_config.name), folders, import_log, release))
        finally:
            Path(run_config.name).unlink(missing_ok=True)
        if returncode:
            print(f"Beets exited with code {returncode}.", file=sys.stderr)
        return int(returncode != 0)

    interrupted, failures = False, 0
    homeless: list[Path] = []
    try:
        strays.forget(statefile, more_songs)
        for folders, incomplete in batches:
            failures |= beets_import(folders, release, incomplete=incomplete, chosen=bool(release))
        for stray in plan.strays:
            # Read again: the album may have been imported just now.
            album = strays.album_for(stray, strays.library_albums(library_db, destination))
            if album is None:
                homeless.append(stray.path)
                with import_log.open("a", encoding="utf-8") as log:
                    log.write(f"skip {stray.path}\n")  # `tunedex retry` offers it again.
                continue
            print(f"\n{stray.path.name}: for {album.artist} - {album.name}", flush=True)
            # Never with force: it would replace the whole album by these songs.
            strays.forget(statefile, [stray.path])
            failures |= beets_import([stray.path], album.release, force=False, partial=True)
        level_album_gain(config_path, library_db, destination, import_started)
    except KeyboardInterrupt:
        interrupted, failures = True, 1
    finally:
        waiting = set(not_imported(albums, statefile))
        strays.write_contents(contents_path(library_db), {
            folder: files for folder, files in contents.items() if Path(folder) not in waiting})

    if interrupted:
        print("\nInterrupted. The albums imported so far stay in the library; run the same "
              "command again to import the rest.")
    else:
        print(f"\nFinished. Albums attempted: {len(albums)}{'; beets reported an error' if failures else ''}.")
    print(f"Organized library: {destination}")
    if import_log.exists():
        with import_log.open(encoding="utf-8", errors="replace") as log:
            log.seek(log_start)
            stray_paths = {str(stray.path) for stray in plan.strays}
            # Songs that joined their album are no duplicates, though beets logs them so.
            print("\n".join(import_log_summary("\n".join(
                line for line in log.read().splitlines()
                if not (line.startswith("duplicate-keep ") and line.partition(" ")[2] in stray_paths)), source)))
    if homeless:
        print(f"\nNot imported, the album of these songs is not in the library yet ({len(homeless)}):")
        print("\n".join(f"  {path}" for path in homeless))
    if downloading:
        print(f"\nNot imported, still downloading ({len(downloading)}):")
        print("\n".join(f"  {album}" for album in downloading))
    print(f"Full log: {import_log}. Run `tunedex retry` to choose matches for the skipped albums.")

    # From the database, not by walking the library: beets records when it added each track
    # (--force re-imports files at the same paths, so a before/after diff would miss them).
    newly_imported = sorted(
        path for item in Library(str(library_db), directory=str(destination)).items(added_since(import_started))
        if (path := Path(os.fsdecode(item.path))).is_file()
    )
    if not newly_imported:
        print("\nNo new destination tracks were created; lyrics lookup and checks skipped.")
        return 1 if failures else 0
    if interrupted:
        print(f"Their lyrics and checks were skipped: run `tunedex lyrics {destination}` "
              "and `tunedex check`.")
        return 130
    try:
        if not args.no_lyrics:
            lyrics_pass(config_path, newly_imported, args.lyrics_jobs, args.force)
        check_failed = False
        if not args.no_check:
            print(f"\nChecking the {len(newly_imported)} new track(s)...", flush=True)
            check_failed = run_check(data_dir, destination, newly_imported) != 0
        if args.partial:  # Last, so the list is not lost above the lyrics and check output.
            print_missing_tracks(config_path, destination, library_db, import_started,
                                 keep=user_setting("keep") or None)
    except KeyboardInterrupt:
        print("\nInterrupted. The import is complete; run `tunedex lyrics` and `tunedex check` "
              "to finish the lyrics and checks.", file=sys.stderr)
        return 130
    return 1 if failures or check_failed else 0

