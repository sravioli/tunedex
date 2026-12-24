"""Command line: `tunedex COMMAND`."""

from __future__ import annotations

import argparse
import dataclasses
import os
import signal
import sys
from pathlib import Path

from beets.library import Library

from . import albums as album_commands
from . import auto, backup, dedupe, diff, discography, hires, importer, missing, playlist, soulseek, ui
from .check import run_check
from .config import (
    CONFIG_PATH,
    Failed,
    Stopped,
    configured_library,
    organizer_data_dir,
    organizer_library_db,
    user_setting,
    user_sources,
    verdicts_path,
    write_config,
)
from .importer import not_imported, skipped_albums
from .lyrics import lyrics_pass
from .notify import import_and_notify
from .scan import albums_of, audio_files, check_paths
from .spectrum import Verdicts
from .text import VERSIONS

SYSTEM_STOPS = (signal.SIGTERM, signal.SIGHUP)


def stop(*_) -> None:
    """A shutdown, `systemctl stop` or a closed terminal: finish the file being written, like Ctrl+C."""
    for name in SYSTEM_STOPS:
        signal.signal(name, signal.SIG_IGN)  # Only once: a second Ctrl+C kills beets.
    raise Stopped


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")  # A file name may not be UTF-8.
    for name in SYSTEM_STOPS:
        if signal.getsignal(name) != signal.SIG_IGN:  # nohup
            signal.signal(name, stop)
    try:
        return run()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Failed as exc:
        print(f"tunedex: {exc}", file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tunedex",
        description="Import music folders into a clean beets library, and look after it.",
        epilog=f"LIBRARY and DESTINATION default to `library` in {CONFIG_PATH}, "
               'for example: library = "~/Music/flac". Run `tunedex COMMAND -h` for its options.',
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    library_help = "Organized library (default: `library` from the config file)"

    lyrics_jobs = argparse.ArgumentParser(add_help=False)
    lyrics_jobs.add_argument(
        # The APIs rate-limit (iTunes Search: ~20 requests/min), so keep this low.
        "--lyrics-jobs", type=int, default=4, metavar="N",
        help="Tracks to look up lyrics for in parallel (default: %(default)s)",
    )
    import_options = argparse.ArgumentParser(add_help=False, parents=[lyrics_jobs])
    import_options.add_argument(
        "--dry-run", action="store_true",
        help="Resolve MusicBrainz matches and show exact output paths without changing source/destination",
    )
    import_options.add_argument(
        "--force", action="store_true",
        help="Redo work already done: re-import albums already in the library (replacing "
             "them) and refetch lyrics, genres and ReplayGain. Without it, re-runs change nothing.",
    )
    import_options.add_argument(
        "--fingerprint", action="store_true",
        help="Also match by audio fingerprint (AcoustID): helps badly tagged files, slower",
    )
    import_options.add_argument(
        "--partial", action="store_true",
        help="Folders hold only some tracks of each album (e.g. songs downloaded from a playlist): "
             "match them without counting the album's other tracks against the match",
    )
    import_options.add_argument(
        "--move", action="store_true",
        help="Move files out of the source instead of copying (stops torrent seeding)",
    )
    import_options.add_argument(
        "--no-lyrics", action="store_true",
        help="Do not fetch lyrics at all (faster imports)",
    )
    import_options.add_argument(
        "--no-check", action="store_true",
        help="Do not check the new tracks after the import (it decodes each one)",
    )

    command = commands.add_parser(
        "import", parents=[import_options], help="Import SOURCE into the library",
        description="Copy SOURCE into the library, matched and tagged with MusicBrainz.",
    )
    command.add_argument("source", type=Path,
                         help="Root containing artist folders, or one artist or album folder")
    command.add_argument("destination", type=Path, nargs="?", help=library_help)
    command.add_argument(
        "--auto", action="store_true",
        help="Unattended: apply strong MusicBrainz matches without asking and skip "
             "uncertain albums (choose their matches later with `tunedex retry`)",
    )

    command.add_argument("--also", type=Path, action="append", default=[], metavar="DIR",
                         help="Another source folder, imported together with SOURCE (repeatable)")
    command.add_argument(
        "--only", type=Path, action="append", metavar="FOLDER",
        help="Import only this album folder of SOURCE (repeat it for more folders)",
    )
    match_choice = command.add_mutually_exclusive_group()
    match_choice.add_argument(
        "--release", metavar="ID",
        help="Import the folder as this MusicBrainz release (ID or URL) without asking. Other folders "
             "given with it must hold songs of the same album",
    )
    match_choice.add_argument(
        "--as-is", action="store_true", help="Import with the tags of the files, without a MusicBrainz match",
    )

    command.add_argument("--notify", action="store_true", help="Show the result as a desktop notification")

    command = commands.add_parser(
        "retry", parents=[import_options], help="Choose matches for the albums that imports skipped",
        description="Import again, with prompts, the albums that earlier imports into LIBRARY skipped.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--list", action="store_true", help="Only list the skipped albums; import nothing")
    command.set_defaults(auto=False)

    command = commands.add_parser(
        "check", help="Check every track of the library",
        description="Decode every track and check basic tags, ReplayGain, embedded cover, "
                    "lyrics, missing tracks and the beets database. Changes nothing; "
                    "exits 1 when a check fails.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument(
        "--fast", action="store_true",
        help="Do not decode the audio: check only tags, covers, lyrics and the database (seconds, not minutes)",
    )

    command = commands.add_parser(
        "missing", help="List the tracks missing from the library's albums",
        description="Look up on MusicBrainz the tracks missing from each album of LIBRARY "
                    "that has fewer tracks than its release, and write them to a CSV with "
                    "Exportify's columns, or to an M3U of MusicBrainz links. Leaves out the tracks the library "
                    "has under another album (same recording, the same audio by AcoustID, or the same "
                    "title, version and length) and live tracks. Changes nothing in the library.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--live", action="store_true", help="Also list live tracks (left out by default)")
    command.add_argument("--keep", choices=VERSIONS, metavar="VERSION",
                         help="Leave out the other versions of a song you have as VERSION: explicit, clean "
                              f"or radio (default: `keep` in {CONFIG_PATH})")
    command.add_argument("--no-fingerprint", action="store_true",
                         help="Do not ask AcoustID whether a track of the same title is the same audio: "
                              "match by title and length only (offline, faster)")
    command.add_argument("-o", "--output", type=Path, default=Path("missing.csv"), metavar="FILE",
                         help="Where to write the missing tracks: CSV, or M3U for a .m3u or .m3u8 file (default: %(default)s)")

    command = commands.add_parser(
        "download", help="Download missing songs from Soulseek, with slskd",
        description="For each song that `tunedex missing` listed in CSV and LIBRARY still lacks, ask slskd for the best "
                    "lossless copy with the same title, version and length. Needs `slskd_key`, an API key of slskd, "
                    f"in {CONFIG_PATH}. The songs arrive where slskd puts its downloads: import them from there.",
    )
    command.add_argument("csv", type=Path, nargs="?", metavar="CSV",
                         help="The list that `tunedex missing` made (default: missing.csv)")
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--only", action="append", metavar="SONG",
                         help='Only this song, as "ARTIST / ALBUM / TITLE" (repeatable); another copy if it was downloaded before')
    command.add_argument("--suspects", action="store_true",
                         help="Instead of the songs of CSV, the tracks of LIBRARY that `tunedex check` found suspect: "
                              "the import then replaces them")

    command = commands.add_parser(
        "discography", help="List the albums of an artist, or download them from Soulseek",
        description="List the albums, EPs and singles that MusicBrainz knows of ARTIST, and which of them you have. "
                    "With --download, ask slskd for them, each one whole and lossless from one person (see `download`).",
    )
    command.add_argument("artist", metavar="ARTIST", help="A name or a MusicBrainz artist ID")
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--download", action="append", default=[], metavar="ID",
                         help='The ID of an album in the list (repeatable), or "albums": all studio albums you do not have')

    command = commands.add_parser(
        "better", help="Look for a better copy of an album on Soulseek",
        description="Download an album of the library again if someone shares it complete in a better quality. "
                    "The import then replaces the tracks; the old files go to the replaced ones.",
    )
    command.add_argument("album", type=Path, metavar="FOLDER", help="The album's folder in the library")
    command.add_argument("library", type=Path, nargs="?", help=library_help)

    command = commands.add_parser(
        "repair", help="Get another copy of the songs of downloaded albums that did not arrive",
        description="Only the lost songs are downloaded again, 3 times per album, once an hour, and then once a day. "
                    "Also looks once a day for what nobody shared before. "
                    "`tunedex auto` and the page do this by themselves.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--album", action="append", default=[], metavar="ID",
                         help="Try this one at once, however often that was done (its MusicBrainz release group; repeatable)")

    command = commands.add_parser(
        "dedupe", help="Remove the albums whose tracks are all in a larger album",
        description="Of two albums of an artist where one holds every track of the other, for "
                    "example a standard edition next to its deluxe edition, remove one. Refuses "
                    "when either album is incomplete or the album to remove has better-quality "
                    "copies. The removed files are kept in the .replaced folder. --keep and "
                    f"--prefer default to `keep` and `prefer` in {CONFIG_PATH}.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--dry-run", action="store_true", help="Only list the albums to remove")
    command.add_argument("--force", action="store_true",
                         help="Also remove incomplete albums and albums with better-quality copies")
    command.add_argument("-y", "--yes", action="store_true", help="Remove without asking")
    command.add_argument("--keep", choices=VERSIONS, metavar="VERSION",
                         help="Also refuse when the album to remove has the VERSION of a song that the "
                              "larger album lacks: explicit (the album version), clean (edited, censored) "
                              "or radio (radio edit)")
    command.add_argument("--no-fingerprint", action="store_true",
                         help="Do not compare the audio of the two copies (by default a track that "
                              "sounds like another song than the kept one is not removed)")
    command.add_argument("--prefer", choices=dedupe.PREFERENCES,
                         help="deluxe (default): remove the smaller album, so no track is lost; "
                              "standard: remove the deluxe edition, with its bonus tracks")

    command = commands.add_parser(
        "remove", help="Remove an album; its files are kept in the .replaced folder",
        description="Remove the album in FOLDER from the library. Its files go to the .replaced folder, and "
                    "`tunedex replaced --restore` puts them back. Later imports pass over its source folder.",
    )
    command.add_argument("album", type=Path, metavar="FOLDER", help="The album's folder in the library")
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("-y", "--yes", action="store_true", help="Remove without asking")

    command = commands.add_parser(
        "rematch", parents=[lyrics_jobs], help="Tag an album of the library again, as another release",
        description="For an album that was matched to the wrong release: tag, name and move its files "
                    "again, as the MusicBrainz release ID. Tracks that are not on it stay in the old album.",
    )
    command.add_argument("album", type=Path, metavar="FOLDER", help="The album's folder in the library")
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--release", required=True, metavar="ID", help="MusicBrainz release ID or link")

    command = commands.add_parser(
        "replaced", help="List, restore or delete the files that better copies replaced",
        description="Without an option, list the files that upgrades, --force and removals took out of the library.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    replaced_action = command.add_mutually_exclusive_group()
    replaced_action.add_argument("--restore", type=Path, action="append", default=[], metavar="PATH",
                                 help="Put this file or folder of the list back; the copy that is there now "
                                      "takes its place in the .replaced folder (repeatable)")
    replaced_action.add_argument("--delete", type=Path, action="append", default=[], metavar="PATH",
                                 help="Delete this file or folder of the list for good (repeatable)")
    command.add_argument("-y", "--yes", action="store_true", help="Delete without asking")

    command = commands.add_parser(
        "backup", help="Save what tunedex knows about the library in a zip file",
        description="Save the library's database, the import history and your marks. Not the music, and not "
                    "the settings file, which may hold a Genius token.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    backup_action = command.add_mutually_exclusive_group()
    backup_action.add_argument("-o", "--output", type=Path, metavar="FILE", help="Where to write it (default: tunedex's data folder)")
    backup_action.add_argument("--restore", type=Path, metavar="FILE",
                               help="Put the data of a backup back, after saving the present one. Only use backups you made")

    command = commands.add_parser(
        "lyrics", parents=[lyrics_jobs], help="Get lyrics for every track, only those that are sure to be right",
        description="Run the word-synced lyrics pass over every track of LIBRARY, for example "
                    "after a failed or interrupted import. Imports nothing.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--force", action="store_true", help="Also search for the tracks that have a time for each word already. "
                              "Lyrics are replaced only if two sources agree that they are wrong")

    command = commands.add_parser(
        "hi-res", help="List the albums under 24-bit",
        description="List the albums under 24-bit with a Qobuz search link for each, then "
                    "record the ones Qobuz has only in 16-bit so they are not listed again.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--open", action="store_true",
                         help="Check the albums one by one: open each Qobuz search and ask if it has Hi-Res")
    command.add_argument("--all", action="store_true",
                         help="Also list the albums recorded as 16-bit only on Qobuz")

    command = commands.add_parser(
        "playlist", help="Make a playlist of library tracks from a Spotify playlist",
        description="Read a Spotify playlist exported as CSV with Exportify (https://exportify.net) "
                    "and write an M3U8 playlist of the matching library tracks, with paths "
                    "relative to the playlist file (Namida reads them). Lists the tracks "
                    "not in the library. Without CSV, open Exportify in the browser and wait "
                    "for the CSV in the downloads folder.",
    )
    command.add_argument("csv", type=Path, nargs="?", metavar="CSV",
                         help="The playlist, exported with Exportify (default: export it now)")
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("-o", "--output", type=Path, metavar="FILE",
                         help="Where to write the playlist (default: LIBRARY/NAME.m3u8)")
    command.add_argument("-n", "--name", help="Playlist name (default: the CSV file name)")
    command.add_argument("-y", "--yes", action="store_true",
                         help="Update an existing playlist without asking")

    command = commands.add_parser(
        "diff", help="Compare the library with another folder",
        description="Compare two libraries by their tags: albums only in one, missing tracks, "
                    "better quality. With one folder, compare the library with it. Changes nothing.",
    )
    command.add_argument("first", type=Path, metavar="LIBRARY")
    command.add_argument("second", type=Path, nargs="?", metavar="OTHER")

    command = commands.add_parser(
        "auto", help="Import by itself what arrives in the source folders",
        description="Import, like `import --auto`, the folders of `source` that got no new file for half an hour "
                    f"into `library` (both from {CONFIG_PATH}). With --on, a systemd user timer does so every 5 minutes.",
    )
    auto_switch = command.add_mutually_exclusive_group()
    auto_switch.add_argument("--on", action="store_true", help="Turn the timer on")
    auto_switch.add_argument("--off", action="store_true", help="Turn the timer off")

    command = commands.add_parser(
        "ui", help="Follow and run the building of a library in the browser",
        description="Open a local web page with the albums of LIBRARY, what they miss, the folders "
                    "of a source to import, the tracks of suspect quality and the albums of an old "
                    f"library left to rebuild. --source and --old default to `source` and `old` in {CONFIG_PATH}.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--source", type=Path, action="append", metavar="DIR",
                         help="Folder of album folders to import from (repeatable)")
    command.add_argument("--old", type=Path, metavar="DIR", help="Library that LIBRARY replaces, to see what is left")
    command.add_argument("--port", type=int, default=8765, help="Port of the page (default: %(default)s; 0: any free one)")
    command.add_argument("--no-browser", action="store_true", help="Do not open the browser")

    return parser


def run() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if getattr(args, "lyrics_jobs", 1) < 1:
        parser.error("--lyrics-jobs must be at least 1.")
    try:
        default_library = configured_library()
        user_setting("genius_token")  # A wrong value fails here, not halfway through a run.
        for name, choices in (("keep", VERSIONS), ("prefer", dedupe.PREFERENCES)):
            if (value := user_setting(name)) and value not in choices:
                raise ValueError(f"`{name}` must be one of {', '.join(choices)}, not {value!r}")
    except (OSError, ValueError) as exc:  # tomllib.TOMLDecodeError is a ValueError.
        parser.error(f"Cannot read {CONFIG_PATH}: {exc}")

    def refuse(exc: Exception):
        """Wrong use, or a Failed on its way to main()."""
        if isinstance(exc, Failed):
            raise exc
        parser.error(str(exc))

    def library_arg(value: Path | None, new: bool = False) -> Path:
        """A LIBRARY argument, or the configured library when it was left out."""
        if value is None:
            if default_library is None:
                parser.error(f"{args.command} needs a LIBRARY, or set `library` in {CONFIG_PATH}.")
            value = default_library
        library = Path(value).expanduser().resolve()
        if not new and not library.is_dir():
            parser.error(f"Library directory does not exist: {library}")
        return library

    def imported_library(value: Path | None) -> tuple[Path, Path]:
        """The same, with its database, which must exist."""
        library = library_arg(value)
        library_db = organizer_library_db(library)
        if not library_db.exists():
            parser.error(f"No tunedex database for {library}: import it with `tunedex import` first.")
        return library, library_db

    # Isolate from the user's own beets config (e.g. `autotag: no` would disable matching).
    data_dir = organizer_data_dir()
    os.environ["BEETSDIR"] = str(data_dir)

    if args.command == "diff":
        a, b = (None, args.first) if args.second is None else (args.first, args.second)
        a, b = library_arg(a), library_arg(b)
        return diff.run(a, b)

    if args.command == "auto":
        try:
            if args.off:
                auto.switch(False)
                print("Automatic import is off.")
                return 0
            if not default_library or not user_sources():
                raise ValueError(f"set `library` and `source` in {CONFIG_PATH}")
            destination, sources, _ = check_paths(default_library, user_sources(), None)
            if args.on:
                auto.switch(True)
                print(f"Automatic import is on: {', '.join(map(str, sources))} to {destination}.")
                return 0
        except ValueError as exc:
            refuse(exc)
        if user_setting("slskd_key"):
            try:
                discography.repair(destination, organizer_library_db(destination), sources)
            except ValueError as exc:  # slskd may be off: the import goes on.
                print(f"Cannot repair downloads: {exc}", file=sys.stderr)
        import_args = parser.parse_args(["import", str(sources[0]), str(destination), "--auto"])
        return auto.run(sources, destination, import_args, data_dir)

    if args.command == "ui":
        library = args.library or default_library
        if library is None:
            parser.error(f"ui needs a LIBRARY, or set `library` in {CONFIG_PATH}.")
        old = args.old or (Path(value) if (value := user_setting("old")) else None)
        try:
            folders = check_paths(library, args.source or user_sources(), old)
        except ValueError as exc:
            refuse(exc)
        return ui.run(*folders, args.port, not args.no_browser)

    if args.command == "hi-res":
        library, library_db = imported_library(args.library)
        return hires.run(library, library_db, args.open, args.all)

    if args.command == "playlist":
        if args.csv and args.csv.expanduser().is_dir() and args.library is None:
            args.csv, args.library = None, args.csv  # `tunedex playlist LIBRARY`: no CSV yet.
        library, library_db = imported_library(args.library)
        output = args.output.expanduser().resolve() if args.output else None
        return playlist.run(args.csv and args.csv.expanduser(), library, library_db, output, args.name, args.yes)

    if args.command == "check":
        return run_check(data_dir, library_arg(args.library), decode=not args.fast)

    if args.command == "missing":
        library, library_db = imported_library(args.library)
        return missing.print_missing_tracks(write_config(library, library_db), library, library_db,
                                            output=args.output.expanduser(), live=args.live,
                                            fingerprint=not args.no_fingerprint,
                                            keep=args.keep or user_setting("keep") or None)

    if args.command in ("remove", "rematch", "replaced"):
        library, library_db = imported_library(args.library)
        try:
            if args.command == "remove":
                return album_commands.remove(library, library_db, data_dir, args.album, args.yes)
            if args.command == "rematch":
                return album_commands.rematch(library, library_db, data_dir, args.album, args.release, args.lyrics_jobs)
            return album_commands.manage_replaced(library, library_db, data_dir, args.restore, args.delete, args.yes)
        except ValueError as exc:
            refuse(exc)

    if args.command == "better":
        library, library_db = imported_library(args.library)
        try:
            return discography.better(args.album, library, library_db, user_sources())
        except ValueError as exc:
            refuse(exc)

    if args.command == "repair":
        library = library_arg(args.library, new=True)
        try:
            if args.album:
                return discography.retry(args.album, library, organizer_library_db(library), user_sources())
            return discography.repair(library, organizer_library_db(library), user_sources())
        except ValueError as exc:
            refuse(exc)

    if args.command == "discography":
        library = library_arg(args.library, new=True)  # A new library can start with this.
        try:
            return discography.run(args.artist, args.download, library, organizer_library_db(library), user_sources())
        except ValueError as exc:
            refuse(exc)

    if args.command == "download":
        if args.suspects and args.library is None:
            args.library = args.csv  # `tunedex download --suspects LIBRARY`: there is no CSV.
        library, library_db = imported_library(args.library)
        try:
            items = Library(str(library_db), directory=str(library)).items()
            songs = (soulseek.suspects_of(items, Verdicts(verdicts_path(library_db)).entries) if args.suspects
                     else soulseek.songs_of((args.csv or Path("missing.csv")).expanduser(), items))
            if args.only:
                songs = [song for song in songs if soulseek.song_id(song) in args.only]
            with discography.locked(library_db):
                return soulseek.run(songs, again=bool(args.only), record=lambda song, found: discography.keep_looking(
                    library_db, soulseek.song_id(song), None if found else
                    {"title": song.title, "artist": next(iter(song.artists), ""), "album": song.album, "song": dataclasses.asdict(song)}))
        except (OSError, ValueError) as exc:
            refuse(exc)

    if args.command == "backup":
        library = library_arg(args.library)
        try:
            return backup.run(library, organizer_library_db(library), args.output and args.output.expanduser(),
                              args.restore and args.restore.expanduser())
        except ValueError as exc:
            refuse(exc)

    if args.command == "dedupe":
        library, library_db = imported_library(args.library)
        return dedupe.run(library, library_db, data_dir, dry_run=args.dry_run, force=args.force, yes=args.yes,
                          keep=args.keep or user_setting("keep") or None,
                          prefer=args.prefer or user_setting("prefer") or "deluxe",
                          fingerprints=not args.no_fingerprint)

    if args.command == "lyrics":
        library = library_arg(args.library)
        library_db = organizer_library_db(library)
        # A folder never imported by this script has no DB to keep in sync.
        sync_db = library_db.exists()
        lock = importer.lock_library(library, library_db, data_dir)  # noqa: F841 (held until this process exits)
        config_path = write_config(library, library_db)
        return int(not lyrics_pass(config_path, sorted(audio_files(library)), args.lyrics_jobs, args.force,
                                   sync_db=sync_db))

    if args.command == "retry":
        destination = library_arg(args.library)
        library_db = organizer_library_db(destination)
        import_log = library_db.with_suffix(".import.log")
        albums = not_imported(skipped_albums(import_log.read_text(encoding="utf-8", errors="replace")
                                             if import_log.exists() else ""),
                              library_db.with_suffix(".state.pickle"))
        if not albums:
            print("No skipped album to retry.")
            return 0
        if args.list:
            print("\n".join(map(str, albums)))
            print(f"\n{len(albums)} skipped album(s). Run `tunedex retry` to choose their matches.")
            return 0
        # Albums imported since they were skipped are passed over by beets (incremental import).
        sources = [Path(os.path.commonpath([album.parent for album in albums]))]
    else:
        args.destination = args.destination or default_library
        if not args.destination:
            parser.error(f"import needs a DESTINATION, or set `library` in {CONFIG_PATH}.")
        try:
            destination, sources, _ = check_paths(args.destination, [args.source, *args.also], None)
        except ValueError as exc:
            refuse(exc)
        for source in sources:
            if not source.is_dir():
                parser.error(f"Source directory does not exist: {source}")

        albums = albums_of(sources)
        if not albums:
            print(
                "No audio found. Expected a directory shaped like source/Artist/Album/track.flac.",
                file=sys.stderr,
            )
            return 1
        if args.only:
            only = {folder.expanduser().resolve() for folder in args.only}
            if unknown := only - set(albums):
                parser.error(f"--only: not an album folder of {', '.join(map(str, sources))}: {', '.join(map(str, sorted(unknown)))}")
            albums = [album for album in albums if album in only]
        if args.release and args.dry_run:
            parser.error("--release and --dry-run cannot be used together.")
        if args.release and len(albums) > 1 and not args.only:
            parser.error("--release needs one album: choose its folder with --only.")

    if getattr(args, "notify", False) and not args.dry_run:
        return import_and_notify(sources, destination, albums, args, data_dir)
    return importer.run(sources, destination, albums, args, data_dir)
