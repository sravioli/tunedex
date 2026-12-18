"""Run beets imports, previews and their summaries."""

from __future__ import annotations

import argparse
import fcntl
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from beets.importer.state import ImportState
from beets.library import Library

from .check import run_check
from .config import BEET, make_config, organizer_library_db, run_beets, user_setting, write_config
from .lyrics import lyrics_pass
from .playlist import Wanted, write_missing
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


def beet_import_command(config_path: Path, album_dirs: list[Path],
                        log: Path | None = None) -> list[str]:
    return [
        # No --group-albums: it records files, not the folder, so incremental
        # re-runs would never recognise the album as already imported.
        *BEET, "-c", str(config_path), "import", *(["-l", str(log)] if log else []),
        *map(str, album_dirs),
    ]


def preview_albums(album_dirs: list[Path], final_destination: Path,
    auto: bool = False, fingerprint: bool = False, partial: bool = False,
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
                        fingerprint=fingerprint, partial=partial),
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


def group_missing(beet_missing_output: str) -> list[str]:
    """Console lines from `beet missing` rows "album\ttrack\ttitle[\t...]", one block per album."""
    albums: dict[str, list[str]] = {}
    for row in beet_missing_output.splitlines():
        album, track, title = (row.split("\t") + ["", ""])[:3]
        if album and title:
            albums.setdefault(album, []).append(f"    {track}. {title}")
    lines = []
    for album, tracks in sorted(albums.items()):
        lines += [f"  {album} ({len(tracks)} missing):", *tracks]
    return lines


def missing_songs(beet_missing_output: str) -> list[Wanted]:
    """The tracks of `beet missing` rows "...\t...\ttitle\tartist\talbum\tm:ss\trecording ID"."""
    songs = []
    for row in beet_missing_output.splitlines():
        fields = row.split("\t")
        if len(fields) == 7 and fields[2]:
            _, _, title, artist, album, length, recording = fields
            seconds = sum(int(part) * 60 ** i for i, part in enumerate(reversed(length.split(":")))
                          if part.isdigit())
            link = f"https://musicbrainz.org/recording/{recording}" if recording else ""
            songs.append(Wanted(title, [artist], album, seconds or None, "", link=link))
    return songs


def added_since(since: float) -> str:
    """A beets query for the items added at or after `since` (a time.time() value)."""
    return f"added:{time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(since))}.."


def print_missing_tracks(config_path: Path, since: float | None = None, output: Path | None = None) -> int:
    """List, from MusicBrainz, the tracks missing from the albums added since `since`
    (default: every album of the library); also write them to `output` (CSV, or M3U by its extension) if given."""
    query = [added_since(since)] if since else []
    which = "the albums just added" if since else "the library's albums"
    print(f"\nLooking up the tracks missing from {which}...", flush=True)
    # -p: only these plugins, so no lyrics, art or ReplayGain plugin runs.
    result = subprocess.run(
        [*BEET, "-c", str(config_path), "-p", "musicbrainz,missing", "missing",
         "-f", "$albumartist - $album\t$track\t$title\t$artist\t$album\t$length\t$mb_trackid", *query],
        capture_output=True, text=True,
    )
    if result.returncode:
        print(f"Could not list the missing tracks: {result.stderr.strip()}", file=sys.stderr)
        return 1
    lines = group_missing(result.stdout)
    print(f"\nAlbums with missing tracks, to buy them ({sum(not line.startswith('    ') for line in lines)}):"
          if lines else f"None of {which} is missing tracks.")
    print("\n".join(lines))
    if output:
        try:
            if write_missing(output, missing_songs(result.stdout)):
                print(f"\nThe missing tracks: {output}")
        except OSError as exc:
            print(f"Cannot write {output}: {exc}", file=sys.stderr)
            return 1
    return 0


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
                str(path.relative_to(source)) if path.is_relative_to(source) else str(path)
            )
    lines = []
    for status, title in IMPORT_LOG_GROUPS.items():
        if status in groups:
            lines.append(f"\n{title} ({len(groups[status])}):")
            lines.extend(f"  {name}" for name in groups[status])
    return lines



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

    if args.dry_run:
        print(
            "DRY RUN: MusicBrainz matching runs normally against a temporary database; "
            "no file is copied, moved or written.\n"
            "Lyrics, artwork and ReplayGain are skipped."
        )
        try:
            result_code = preview_albums(albums, destination, args.auto, args.fingerprint, args.partial)
        except KeyboardInterrupt:
            print("\nPreview interrupted. Temporary files will be removed.", file=sys.stderr)
            return 130
        print(f"\nPreview finished. Albums checked: {len(albums)}.")
        return 1 if result_code else 0

    destination.mkdir(parents=True, exist_ok=True)
    lock = wait_for_lock(data_dir)  # noqa: F841 (held until this process exits)
    import_started = time.time()
    library_db = organizer_library_db(destination)
    config_path = write_config(destination, library_db)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", suffix=".yaml", prefix="tunedex-run-", delete=False,
    ) as run_config:
        run_config.write(make_config(
            destination, library_db, lyrics=not args.no_lyrics, force=args.force, move=args.move,
            auto=args.auto, fingerprint=args.fingerprint, partial=args.partial,
            genius_token=user_setting("genius_token"),
        ))
    run_config_path = Path(run_config.name)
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

    # One beets run for all albums: its threaded pipeline reads, fingerprints and
    # looks up the next albums while you answer the prompt for the current one.
    interrupted = False
    try:
        returncode = run_beets(beet_import_command(run_config_path, albums, import_log))
        failures = int(returncode != 0)
        if failures:
            print(f"Beets exited with code {returncode}.", file=sys.stderr)
    except KeyboardInterrupt:
        interrupted, failures = True, 1
    finally:
        run_config_path.unlink(missing_ok=True)

    if interrupted:
        print("\nInterrupted. The albums imported so far stay in the library; run the same "
              "command again to import the rest.")
    else:
        print(f"\nFinished. Albums attempted: {len(albums)}{'; beets reported an error' if failures else ''}.")
    print(f"Organized library: {destination}")
    if import_log.exists():
        with import_log.open(encoding="utf-8", errors="replace") as log:
            log.seek(log_start)
            print("\n".join(import_log_summary(log.read(), source)))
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
            print_missing_tracks(config_path, import_started)
    except KeyboardInterrupt:
        print("\nInterrupted. The import is complete; run `tunedex lyrics` and `tunedex check` "
              "to finish the lyrics and checks.", file=sys.stderr)
        return 130
    return 1 if failures or check_failed else 0

