"""Command line: `tunedex COMMAND`. What each command takes; what it does is in the other modules."""

from __future__ import annotations

import dataclasses
import functools
import inspect
import os
import signal
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

import typer
from beets.library import Library

from . import albums as album_commands
from . import (
    ask,
    auto,
    backup,
    config,
    dedupe,
    diff,
    discography,
    hires,
    importer,
    inbox,
    matches,
    missing,
    playlist,
    records,
    soulseek,
    status,
    ui,
)
from .check import analyze_new, mark_fine, run_check
from .config import (
    CONFIG_PATH,
    PREFERENCES,
    Failed,
    Stopped,
    configured_library,
    missing_list,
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


class WrongUse(typer.TyperException):
    exit_code = 2


@contextmanager
def wrong_use():
    """A ValueError in here is about what the person typed. A Failed is not."""
    try:
        yield
    except Failed:
        raise
    except ValueError as exc:
        raise WrongUse(str(exc)) from exc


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
        # Alone, also from a menu: the page.
        return app(sys.argv[1:] or ["ui", f"--port={ui.PORT}"], prog_name="tunedex", standalone_mode=False) or 0
    except WrongUse as exc:
        print(f"tunedex: {exc.format_message()}", file=sys.stderr)
        return exc.exit_code
    except typer.TyperException as exc:  # What Typer itself refuses: it knows the usage of the command.
        exc.show(sys.stderr)
        return exc.exit_code


app = typer.Typer(
    add_completion=False, pretty_exceptions_enable=False, context_settings={"help_option_names": ["-h", "--help"]},
    help="Import music folders into a clean beets library, and look after it.",
    epilog=f"LIBRARY and DESTINATION default to `library` in {CONFIG_PATH}, for example: library = \"~/Music/flac\". "
           "Run `tunedex COMMAND -h` for its options.")
album_app = typer.Typer(no_args_is_help=True)
app.add_typer(album_app, name="album", help="Work with one album: matches")


Json = Annotated[bool, typer.Option("--json", help="For programs: records on standard output, one JSON object per line; the text goes to the "
                                                    "error output. Asks nothing")]


def command(name: str, summary: str, form=None):
    """Register a command: the first line of its help is `summary`, the rest its docstring.
    `form`: its name in records.DATA if that is another one, or a function that gets the options and returns it."""
    def register(function):
        @functools.wraps(function)
        def run(json: bool = False, **options) -> int:
            if json and signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
                # A shell that starts the page in the background turns Ctrl+C off for all that comes after: Stop would do nothing.
                signal.signal(signal.SIGINT, signal.default_int_handler)
            with records.recording(form(options) if callable(form) else form or name, json):
                try:
                    prepare(check=name != "config")  # That one corrects a wrong value.
                    return records.result(function(**options) or 0)
                except KeyboardInterrupt:  # Here, or Typer would take it.
                    print("\nInterrupted.", file=sys.stderr)
                    return records.result(130)
                except Failed as exc:
                    print(f"tunedex: {exc}", file=sys.stderr)
                    return records.result(1, str(exc))
                except ask.Declined as exc:
                    print(exc)
                    return records.result(1, declined=True)
                except ask.NoAnswer as exc:
                    raise WrongUse(str(exc)) from exc
                except WrongUse:  # Nothing was done: no record.
                    raise
                except Exception as exc:
                    records.result(1, f"{type(exc).__name__}: {exc}")
                    raise
        signature = inspect.signature(function, eval_str=True)
        run.__signature__ = signature if name == "ui" else signature.replace(parameters=[
            *signature.parameters.values(), inspect.Parameter("json", inspect.Parameter.KEYWORD_ONLY, default=False, annotation=Json)])
        group, _, last = name.rpartition(" ")
        (album_app if group == "album" else app).command(last, help=f"{summary}\n\n{' '.join((function.__doc__ or '').split())}", short_help=summary)(run)
        return function
    return register


def marked(name: str, *marks: str):
    """The form of a command that also has options which only change a mark."""
    return lambda options: next((f"{name} --{mark.replace('_', '-')}" for mark in marks if options[mark]), name)


def prepare(check: bool = True) -> None:
    """What every command needs. With `check`, a wrong setting fails here, not halfway through a run."""
    try:
        if check:
            configured_library(), user_setting("genius_token")
        for name, choices in (("keep", VERSIONS), ("prefer", PREFERENCES)):
            if check and (value := user_setting(name)) and value not in choices:
                raise ValueError(f"`{name}` must be one of {', '.join(choices)}, not {value!r}")
    except (OSError, ValueError) as exc:  # tomllib.TOMLDecodeError is a ValueError.
        raise WrongUse(f"Cannot read {CONFIG_PATH}: {exc}") from exc
    # Isolate from the user's own beets config (e.g. `autotag: no` would disable matching).
    os.environ["BEETSDIR"] = str(organizer_data_dir())


def library_folder(value: Path | None, new: bool = False) -> Path:
    """The library that was named, or the configured one. `new`: it may not exist yet."""
    if not (value := value or configured_library()):
        raise WrongUse("no library is set: `tunedex config library=FOLDER` sets it, --library names one.")
    library = value.expanduser().resolve()
    if not new and not library.is_dir():
        raise WrongUse(f"Library directory does not exist: {library}")
    return library


def imported_library(value: Path | None) -> tuple[Path, Path]:
    """The same, with its database, which must exist."""
    library = library_folder(value)
    library_db = organizer_library_db(library)
    if not library_db.exists():
        raise WrongUse(f"No tunedex database for {library}: import it with `tunedex import` first.")
    return library, library_db


def one_of(**options) -> None:
    """Refuse options that exclude each other."""
    if len(given := [f"--{name.replace('_', '-')}" for name, value in options.items() if value]) > 1:
        raise WrongUse(f"{' and '.join(given)} cannot be used together.")


# What several commands share.
LibraryFolder = Annotated[Path | None, typer.Argument(metavar="LIBRARY", help="Organized library (default: `library` from the config file)")]
AlbumFolder = Annotated[Path, typer.Argument(metavar="FOLDER", help="The album's folder in the library")]
LibraryOption = Annotated[Path | None, typer.Option("--library", metavar="DIR", help="Organized library (default: `library` from the config file)")]
Yes = Annotated[bool, typer.Option("--yes", "-y", help="Do not ask")]
OnlySay = Annotated[bool, typer.Option("--dry-run", help="Only say what would change")]
Version = Literal[VERSIONS]
# The services limit how often one may ask (iTunes Search: about 20 requests a minute), so few.
LyricsJobs = Annotated[int, typer.Option("--lyrics-jobs", min=1, metavar="N", help="Tracks to look up lyrics for in parallel")]

DryRun = Annotated[bool, typer.Option("--dry-run", help="Find the MusicBrainz matches and show the exact output paths. Changes nothing")]
Force = Annotated[bool, typer.Option("--force", help="Redo work already done: import albums again that are in the library (replacing "
                                                     "them), and get lyrics, genres and ReplayGain again. Without it, a second run changes nothing")]
Fingerprint = Annotated[bool, typer.Option("--fingerprint", help="Also match by audio fingerprint (AcoustID): helps badly tagged files, slower")]
Partial = Annotated[bool, typer.Option("--partial", help="The folders hold only some tracks of each album (e.g. songs downloaded from a playlist): "
                                                         "match them without counting the album's other tracks against the match")]
Move = Annotated[bool, typer.Option("--move", help="Move files out of the source instead of copying (stops torrent seeding)")]
NoLyrics = Annotated[bool, typer.Option("--no-lyrics", help="Do not look for lyrics at all (faster imports)")]
NoCheck = Annotated[bool, typer.Option("--no-check", help="Do not check the new tracks after the import (it decodes each one)")]


@command("status", "Show what needs attention, and the command for it")
def status_command(library: LibraryOption = None) -> int:
    """The folders that wait, albums without a sure match, missing songs, suspect songs, failed downloads and the automatic import.
    From what tunedex knows already: it asks neither MusicBrainz nor slskd."""
    with wrong_use():
        root, sources, _ = check_paths(library_folder(library, new=True), user_sources(), None)
    return status.run(root, organizer_library_db(root), sources)


@command("import", "Import SOURCE into the library")
def import_command(
    source: Annotated[Path, typer.Argument(metavar="SOURCE", help="Root containing artist folders, or one artist or album folder")],
    destination: Annotated[Path | None, typer.Argument(metavar="DESTINATION", help=(
        "Output library (default: `library` from the config file)"))] = None,
    auto: Annotated[bool, typer.Option("--auto", help="Unattended: apply strong MusicBrainz matches without asking and skip "
                                                      "uncertain albums (choose their matches later with `tunedex retry`)")] = False,
    notify: Annotated[bool, typer.Option("--notify", help="Show the result as a desktop notification")] = False,
    also: Annotated[list[Path], typer.Option("--also", metavar="DIR", help="Another source folder, imported together with SOURCE (repeatable)")] = [],  # noqa: B006
    only: Annotated[list[Path], typer.Option("--only", metavar="FOLDER", help="Import only this album folder of SOURCE (repeatable)")] = [],  # noqa: B006
    release: Annotated[str, typer.Option("--release", metavar="ID", show_default=False, help=(
        "Import the folder as this MusicBrainz release (ID or URL) without asking. Other folders given with it must hold songs "
        "of the same album"))] = "",
    as_is: Annotated[bool, typer.Option("--as-is", help="Import with the tags of the files, without a MusicBrainz match")] = False,
    dry_run: DryRun = False, force: Force = False, fingerprint: Fingerprint = False, partial: Partial = False, move: Move = False,
    no_lyrics: NoLyrics = False, no_check: NoCheck = False, lyrics_jobs: LyricsJobs = 4,
) -> int:
    """Copy SOURCE into the library, matched and tagged with MusicBrainz."""
    one_of(release=release, as_is=as_is)
    one_of(release=release, dry_run=dry_run)
    if not (auto or release or as_is):
        ask.need("use --auto to import only the sure matches")
    with wrong_use():
        root, sources, _ = check_paths(library_folder(destination, new=True), [source, *also], None)
    for folder in sources:
        if not folder.is_dir():
            raise WrongUse(f"Source directory does not exist: {folder}")
    albums = albums_of(sources)
    if not albums:
        raise Failed("No audio found. Expected a directory shaped like source/Artist/Album/track.flac.")
    if only:
        chosen = {folder.expanduser().resolve() for folder in only}
        if unknown := chosen - set(albums):
            raise WrongUse(f"--only: not an album folder of {', '.join(map(str, sources))}: {', '.join(map(str, sorted(unknown)))}")
        albums = [album for album in albums if album in chosen]
    if release and len(albums) > 1 and not only:
        raise WrongUse("--release needs one album: choose its folder with --only.")
    options = importer.Options(auto=auto, release=release, as_is=as_is, dry_run=dry_run, force=force, fingerprint=fingerprint,
                               partial=partial, move=move, no_lyrics=no_lyrics, no_check=no_check, lyrics_jobs=lyrics_jobs)
    run = import_and_notify if notify and not dry_run else importer.run
    return run(sources, root, albums, options, organizer_data_dir())


@command("retry", "Choose matches for the albums that imports skipped", form="import")
def retry_command(
    library: LibraryFolder = None,
    only_list: Annotated[bool, typer.Option("--list", help="Only list the skipped albums; import nothing")] = False,
    dry_run: DryRun = False, force: Force = False, fingerprint: Fingerprint = False, partial: Partial = False, move: Move = False,
    no_lyrics: NoLyrics = False, no_check: NoCheck = False, lyrics_jobs: LyricsJobs = 4,
) -> int:
    """Import again, with prompts, the albums that earlier imports into LIBRARY skipped."""
    root = library_folder(library)
    library_db = organizer_library_db(root)
    import_log = library_db.with_suffix(".import.log")
    albums = not_imported(skipped_albums(import_log.read_text(encoding="utf-8", errors="replace") if import_log.exists() else ""),
                          library_db.with_suffix(".state.pickle"))
    if not albums:
        print("No skipped album to retry.")
        return 0
    if only_list:
        print("\n".join(map(str, albums)))
        print(f"\n{len(albums)} skipped album(s). Run `tunedex retry` to choose their matches.")
        return 0
    ask.need("--list shows the albums, and `tunedex import FOLDER --release ID` imports one of them")
    # Albums imported since they were skipped are passed over by beets (incremental import).
    sources = [Path(os.path.commonpath([album.parent for album in albums]))]
    return importer.run(sources, root, albums, importer.Options(
        dry_run=dry_run, force=force, fingerprint=fingerprint, partial=partial, move=move, no_lyrics=no_lyrics, no_check=no_check,
        lyrics_jobs=lyrics_jobs), organizer_data_dir())


@command("check", "Check every track of the library", form=marked("check", "fine", "not_fine"))
def check_command(
    library: LibraryFolder = None,
    fast: Annotated[bool, typer.Option("--fast", help="Do not decode the audio: check only tags, covers, lyrics and the database "
                                                      "(seconds, not minutes)")] = False,
    new_audio: Annotated[bool, typer.Option("--new-audio", help="Only look for fake quality in the tracks that were not analyzed yet")] = False,
    fine: Annotated[list[Path], typer.Option("--fine", metavar="FILE", help="The sound of this suspect track is fine: do not report it again (repeatable)")] = [],  # noqa: B006
    not_fine: Annotated[list[Path], typer.Option("--not-fine", metavar="FILE", help="Take --fine back (repeatable)")] = [],  # noqa: B006
) -> int:
    """Decode every track and check basic tags, ReplayGain, embedded cover, lyrics, missing tracks and the beets database.
    Changes no music; exits 1 when a check fails."""
    one_of(fast=fast, new_audio=new_audio, fine=fine, not_fine=not_fine)
    if fine or not_fine:
        with wrong_use():
            return mark_fine(*imported_library(library), fine or not_fine, bool(fine))
    if new_audio:
        return analyze_new(*imported_library(library))
    return run_check(organizer_data_dir(), library_folder(library), decode=not fast)


@command("missing", "List the tracks missing from the library's albums", form="download --list")
def missing_command(
    library: LibraryFolder = None,
    live: Annotated[bool, typer.Option("--live", help="Also list live tracks (left out by default)")] = False,
    keep: Annotated[Version | None, typer.Option("--keep", help=(
        "Leave out the other versions of a song you have as this one: explicit, clean or radio (default: `keep` in the config file)"))] = None,
    no_fingerprint: Annotated[bool, typer.Option("--no-fingerprint", help=(
        "Do not ask AcoustID whether a track of the same title is the same audio: match by title and length only (offline, faster)"))] = False,
    output: Annotated[Path | None, typer.Option("--output", "-o", metavar="FILE", help=(
        "Also write the missing tracks to this file: CSV, or M3U for a .m3u or .m3u8 file"))] = None,
) -> int:
    """Look up on MusicBrainz the tracks missing from each album of LIBRARY that has fewer tracks than its release, and keep
    the list for `tunedex download`. --output writes a CSV with Exportify's columns, or an M3U of MusicBrainz links. Leaves out the tracks the library has under another album
    (same recording, the same audio by AcoustID, or the same title, version and length) and live tracks. Changes nothing in the
    library."""
    root, library_db = imported_library(library)
    return missing.print_missing_tracks(write_config(root, library_db), root, library_db, output=output and output.expanduser(),
                                        record=missing_list(library_db), live=live,
                                        fingerprint=not no_fingerprint, keep=keep or user_setting("keep") or None)


@command("download", "Download missing songs from Soulseek, with slskd", form=marked("download", "hide", "show"))
def download_command(
    csv: Annotated[Path | None, typer.Argument(metavar="CSV", help="A list of songs (default: what `tunedex missing` found last)")] = None,
    library: LibraryFolder = None,
    only: Annotated[list[str], typer.Option("--only", metavar="SONG", help=(
        'Only this song, as "ARTIST / ALBUM / TITLE" (repeatable); another copy if it was downloaded before'))] = [],  # noqa: B006
    suspects: Annotated[bool, typer.Option("--suspects", help=(
        "Instead of the songs of CSV, the tracks of LIBRARY that `tunedex check` found suspect: the import then replaces them"))] = False,
    hide: Annotated[list[str], typer.Option("--hide", metavar="ID", help=(
        "Take this failed download off the page's list and no longer look for it: a song as for --only, or the ID of an album (repeatable)"))] = [],  # noqa: B006
    show: Annotated[list[str], typer.Option("--show", metavar="ID", help="Take --hide back (repeatable)")] = [],  # noqa: B006
) -> int:
    """For each song that `tunedex missing` listed in CSV and LIBRARY still lacks, ask slskd for the best lossless copy with the same
    title, version and length. Needs `slskd_key`, an API key of slskd, in the config file. The songs arrive where slskd puts its
    downloads: import them from there."""
    if hide or show:
        one_of(hide=hide, show=show, suspects=suspects, only=only)
        root = library_folder(library or csv, new=True)  # An artist's albums may come before the library.
        with wrong_use():
            return discography.hide(root, organizer_library_db(root), hide or show, bool(hide))
    if csv and not library and (suspects or csv.expanduser().is_dir()):  # Only a library was named.
        csv, library = None, csv
    root, library_db = imported_library(library)
    items = Library(str(library_db), directory=str(root)).items()
    if not csv and not suspects and not missing_list(library_db).exists():
        raise WrongUse("nobody has looked for missing songs yet: run `tunedex missing` first, or name a CSV")
    with wrong_use():
        try:
            songs = (soulseek.suspects_of(items, Verdicts(verdicts_path(library_db)).entries) if suspects
                     else soulseek.songs_of((csv or missing_list(library_db)).expanduser(), items))
        except OSError as exc:
            raise ValueError(str(exc)) from exc
    if only:
        songs = [song for song in songs if playlist.song_id(song) in only]
    discography.wanted_again(library_db, {playlist.song_id(song) for song in songs})
    with discography.locked(library_db):
        return soulseek.run(songs, again=bool(only), record=lambda song, found: discography.keep_looking(
            library_db, playlist.song_id(song), None if found else
            {"title": song.title, "artist": next(iter(song.artists), ""), "album": song.album, "song": dataclasses.asdict(song)}))


@command("discography", "List the albums of an artist, or download them from Soulseek",
         form=lambda options: "discography --download" if options["download"] else "discography")
def discography_command(
    artist: Annotated[str, typer.Argument(metavar="ARTIST", help="A name or a MusicBrainz artist ID")],
    library: LibraryFolder = None,
    download: Annotated[list[str], typer.Option("--download", metavar="ID", help=(
        'The ID of an album in the list (repeatable), or "albums": all studio albums you do not have'))] = [],  # noqa: B006
) -> int:
    """List the albums, EPs and singles that MusicBrainz knows of ARTIST, and which of them you have. With --download, ask slskd for
    them, each one whole and lossless from one person (see `download`)."""
    root = library_folder(library, new=True)  # A new library can start with this.
    with wrong_use():
        return discography.run(artist, download, root, organizer_library_db(root), user_sources())


@command("better", "Look for a better copy of an album on Soulseek", form="album better")
def better_command(folder: AlbumFolder, library: LibraryFolder = None) -> int:
    """Download an album of the library again if someone shares it complete in a better quality. The import then replaces the tracks;
    the old files go to the replaced ones."""
    root, library_db = imported_library(library)
    with wrong_use():
        return discography.better(folder, root, library_db, user_sources())


@command("repair", "Get another copy of the songs of downloaded albums that did not arrive", form="download")
def repair_command(
    library: LibraryFolder = None,
    album: Annotated[list[str], typer.Option("--album", metavar="ID", help=(
        "Try this one at once, however often that was done (its MusicBrainz release group; repeatable)"))] = [],  # noqa: B006
) -> int:
    """Only the lost songs are downloaded again, 3 times per album, once an hour, and then once a day. Also looks once a day for what
    nobody shared before. `tunedex auto` and the page do this by themselves."""
    root = library_folder(library, new=True)
    with wrong_use():
        if album:
            return discography.retry(album, root, organizer_library_db(root), user_sources())
        return discography.repair(root, organizer_library_db(root), user_sources())


@command("dedupe", "Remove the albums whose tracks are all in a larger album")
def dedupe_command(
    library: LibraryFolder = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Only list the albums to remove")] = False,
    force: Annotated[bool, typer.Option("--force", help="Also remove incomplete albums and albums with better-quality copies")] = False,
    yes: Yes = False,
    keep: Annotated[Version | None, typer.Option("--keep", help=(
        "Also refuse when the album to remove has this version of a song that the larger album lacks: explicit (the album version), "
        "clean (edited, censored) or radio (radio edit)"))] = None,
    no_fingerprint: Annotated[bool, typer.Option("--no-fingerprint", help=(
        "Do not compare the audio of the two copies (by default a track that sounds like another song than the kept one is not "
        "removed)"))] = False,
    prefer: Annotated[Literal[PREFERENCES] | None, typer.Option("--prefer", help=(
        "deluxe (default): remove the smaller album, so no track is lost; standard: remove the deluxe edition, with its bonus "
        "tracks"))] = None,
    only: Annotated[list[Path], typer.Option("--only", metavar="FOLDER", help=(
        "Remove only this one of the albums found (repeatable). Fails if there is a reason to keep it, unless --force"))] = [],  # noqa: B006
) -> int:
    """Of two albums of an artist where one holds every track of the other, for example a standard edition next to its deluxe edition,
    remove one. Refuses when either album is incomplete or the album to remove has better-quality copies. The removed files are kept
    in the .replaced folder. --keep and --prefer default to `keep` and `prefer` in the config file."""
    root, library_db = imported_library(library)
    return dedupe.run(root, library_db, organizer_data_dir(), dry_run=dry_run, force=force, yes=yes,
                      keep=keep or user_setting("keep") or None, prefer=prefer or user_setting("prefer") or "deluxe",
                      fingerprints=not no_fingerprint, only=only)


@command("remove", "Remove an album; its files are kept in the .replaced folder", form="album remove")
def remove_command(folder: AlbumFolder, library: LibraryFolder = None, yes: Yes = False, dry_run: OnlySay = False) -> int:
    """Its files go to the .replaced folder, and `tunedex replaced --restore` puts them back. Later imports pass over its source
    folder."""
    root, library_db = imported_library(library)
    with wrong_use():
        return album_commands.remove(root, library_db, organizer_data_dir(), folder, yes, dry_run)


@command("rematch", "Tag an album of the library again, as another release", form="album rematch")
def rematch_command(
    folder: AlbumFolder, release: Annotated[str, typer.Option("--release", metavar="ID", help="MusicBrainz release ID or link")],
    library: LibraryFolder = None, lyrics_jobs: LyricsJobs = 4, dry_run: OnlySay = False,
) -> int:
    """For an album that was matched to the wrong release: tag, name and move its files again, as the MusicBrainz release ID. Tracks
    that are not on it stay in the old album."""
    root, library_db = imported_library(library)
    with wrong_use():
        return album_commands.rematch(root, library_db, organizer_data_dir(), folder, release, lyrics_jobs, dry_run)


@command("replaced", "List, restore or delete the files that better copies replaced",
         form=lambda options: "replaced --restore" if options["restore"] else "replaced --delete" if options["delete"] else "replaced")
def replaced_command(
    library: LibraryFolder = None,
    restore: Annotated[list[Path], typer.Option("--restore", metavar="PATH", help=(
        "Put this file or folder of the list back; the copy that is there now takes its place in the .replaced folder "
        "(repeatable)"))] = [],  # noqa: B006
    delete: Annotated[list[Path], typer.Option("--delete", metavar="PATH", help=(
        "Delete this file or folder of the list for good (repeatable)"))] = [],  # noqa: B006
    yes: Yes = False, dry_run: OnlySay = False,
) -> int:
    """Without an option, list the files that upgrades, --force and removals took out of the library."""
    one_of(restore=restore, delete=delete)
    if dry_run and not restore and not delete:
        raise WrongUse("--dry-run is for --restore and --delete.")
    root, library_db = imported_library(library)
    with wrong_use():
        return album_commands.manage_replaced(root, library_db, organizer_data_dir(), restore, delete, yes, dry_run)


@command("backup", "Save what tunedex knows about the library in a zip file")
def backup_command(
    library: LibraryFolder = None,
    output: Annotated[Path | None, typer.Option("--output", "-o", metavar="FILE", help="Where to write it (default: tunedex's data folder)")] = None,
    restore: Annotated[Path | None, typer.Option("--restore", metavar="FILE", help=(
        "Put the data of a backup back, after saving the present one. Only use backups you made"))] = None,
    dry_run: OnlySay = False,
) -> int:
    """Save the library's database, the import history and your marks. Not the music, and not the settings file, which may hold keys."""
    one_of(output=output, restore=restore)
    if dry_run and not restore:
        raise WrongUse("--dry-run is for --restore.")
    root = library_folder(library)
    with wrong_use():
        return backup.run(root, organizer_library_db(root), output and output.expanduser(), restore and restore.expanduser(), dry_run)


@command("lyrics", "Get lyrics for every track, only those that are sure to be right")
def lyrics_command(
    library: LibraryFolder = None, lyrics_jobs: LyricsJobs = 4,
    force: Annotated[bool, typer.Option("--force", help=(
        "Also search for the tracks that have a time for each word already. Lyrics are replaced only if two sources agree that they "
        "are wrong"))] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Search, but write nothing")] = False,
) -> int:
    """Run the word-synced lyrics pass over every track of LIBRARY, for example after a failed or interrupted import. Imports
    nothing."""
    root = library_folder(library)
    library_db = organizer_library_db(root)
    # A folder never imported by this script has no DB to keep in sync.
    sync_db = library_db.exists()
    lock = importer.lock_library(root, library_db, organizer_data_dir())  # noqa: F841 (held until the end)
    records.data(dry_run=dry_run)
    config_path = library_db.with_suffix(".yaml") if dry_run else write_config(root, library_db)
    return int(not lyrics_pass(config_path, sorted(audio_files(root)), lyrics_jobs, force, sync_db=sync_db, dry_run=dry_run))


@command("hi-res", "List the albums under 24-bit", form=marked("hi-res", "hide", "show"))
def hires_command(
    library: LibraryFolder = None,
    open_links: Annotated[bool, typer.Option("--open", help="Check the albums one by one: open each Qobuz search and ask if it has Hi-Res")] = False,
    include_all: Annotated[bool, typer.Option("--all", help="Also list the albums recorded as 16-bit only on Qobuz")] = False,
    hide: Annotated[list[str], typer.Option("--hide", metavar="ALBUM", help=(
        'Record that this album has no better version, as "ARTIST - ALBUM" (repeatable)'))] = [],  # noqa: B006
    show: Annotated[list[str], typer.Option("--show", metavar="ALBUM", help="Take --hide back (repeatable)")] = [],  # noqa: B006
) -> int:
    """List the albums under 24-bit with a Qobuz search link for each, then record the ones Qobuz has only in 16-bit so they are not
    listed again."""
    one_of(open=open_links, hide=hide, show=show)
    if hide or show:
        with wrong_use():
            return hires.hide(*imported_library(library), hide or show, bool(hide))
    return hires.run(*imported_library(library), open_links, include_all)


@command("playlist", "Make a playlist of library tracks from a Spotify playlist")
def playlist_command(
    csv: Annotated[Path | None, typer.Argument(metavar="CSV", help="The playlist, exported with Exportify (default: export it now)")] = None,
    library: LibraryFolder = None,
    output: Annotated[Path | None, typer.Option("--output", "-o", metavar="FILE", help="Where to write the playlist (default: LIBRARY/NAME.m3u8)")] = None,
    name: Annotated[str | None, typer.Option("--name", "-n", help="Playlist name (default: the CSV file name)")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Update an existing playlist without asking")] = False,
    dry_run: OnlySay = False,
) -> int:
    """Read a Spotify playlist exported as CSV with Exportify (https://exportify.net) and write an M3U8 playlist of the matching
    library tracks, with paths relative to the playlist file (Namida reads them). Lists the tracks not in the library. Without CSV,
    open Exportify in the browser and wait for the CSV in the downloads folder."""
    if csv and csv.expanduser().is_dir() and library is None:
        csv, library = None, csv  # `tunedex playlist LIBRARY`: no CSV yet.
    root, library_db = imported_library(library)
    if not csv:
        ask.need("name the CSV of the playlist")
    with wrong_use():
        return playlist.run(csv and csv.expanduser(), root, library_db, output and output.expanduser().resolve(), name, yes, dry_run)


@command("diff", "Compare the library with another folder")
def diff_command(
    first: Annotated[Path, typer.Argument(metavar="LIBRARY")],
    second: Annotated[Path | None, typer.Argument(metavar="OTHER")] = None,
) -> int:
    """Compare two libraries by their tags: albums only in one, missing tracks, better quality. With one folder, compare the library
    with it. Changes nothing."""
    ours, other = (None, first) if second is None else (first, second)
    return diff.run(library_folder(ours), library_folder(other))


@command("album matches", "Find the MusicBrainz releases that fit an album")
def matches_command(
    folders: Annotated[list[Path], typer.Argument(metavar="FOLDER", help="An album folder, of a source or of the library. More than one: together they are the album")],
    library: LibraryOption = None,
    artist: Annotated[str, typer.Option("--artist", show_default=False, help="Search for this artist, not the one in the files")] = "",
    album: Annotated[str, typer.Option("--album", show_default=False, help="Search for this album name")] = "",
    release: Annotated[str, typer.Option("--release", metavar="ID", show_default=False, help="Look only at this MusicBrainz release (ID or link)")] = "",
) -> int:
    """List the releases with how well they fit, and which songs they lack or have more. Changes nothing."""
    root = library_folder(library, new=True)
    with wrong_use():
        for folder in folders:
            if not folder.expanduser().is_dir():
                raise ValueError(f"no such directory: {folder}")
        return matches.run(root, organizer_library_db(root), [folder.expanduser().resolve() for folder in folders], artist, album, release)


@command("inbox", "List the album folders of the sources that wait to be imported", form=marked("inbox", "hide", "show", "trash"))
def inbox_command(
    library: LibraryOption = None,
    source: Annotated[list[Path], typer.Option("--source", metavar="DIR", help="Source folder (repeatable; default: `source` from the config file)")] = [],  # noqa: B006
    hide: Annotated[list[Path], typer.Option("--hide", metavar="FOLDER", help="Do not offer this folder for import; its files stay (repeatable)")] = [],  # noqa: B006
    show: Annotated[list[Path], typer.Option("--show", metavar="FOLDER", help="Take --hide back (repeatable)")] = [],  # noqa: B006
    trash: Annotated[list[Path], typer.Option("--trash", metavar="FOLDER", help="Move this folder to the trash of the computer (repeatable)")] = [],  # noqa: B006
    yes: Yes = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="With --trash: only say what would go")] = False,
) -> int:
    """List them by state: ready to import, without a sure match, still downloading, or hidden."""
    one_of(hide=hide, show=show, trash=trash)
    if (yes or dry_run) and not trash:
        raise WrongUse("--yes and --dry-run are for --trash.")
    with wrong_use():
        root, sources, _ = check_paths(library_folder(library, new=True), source or user_sources(), None)
        library_db = organizer_library_db(root)
        if hide or show:
            return inbox.hide(library_db, sources, hide or show, bool(hide))
        if trash:
            return inbox.trash(root, library_db, sources, trash, yes=yes, dry_run=dry_run)
        return inbox.show_list(root, library_db, sources)


@command("config", "Show or change the settings")
def config_command(
    settings: Annotated[list[str] | None, typer.Argument(metavar="NAME[=VALUE]", help=(
        "NAME shows one setting, NAME=VALUE sets it, NAME= removes it (several at once: all are saved, or none). Several sources: "
        "source=DIR source=DIR. A key: slskd_key=- asks for it, or reads it from the standard input"))] = None,
) -> int:
    """Without NAME, show all settings. Keys are shown only as set or not set."""
    with wrong_use():
        return config.run(settings or [])


@command("auto", "Import by itself what arrives in the source folders")
def auto_command(
    on: Annotated[bool, typer.Option("--on", help="Turn the timer on")] = False,
    off: Annotated[bool, typer.Option("--off", help="Turn the timer off")] = False,
) -> int:
    """Import, like `import --auto`, the folders of `source` that got no new file for half an hour into `library` (both from the config
    file). With --on, a systemd user timer does so every 5 minutes."""
    one_of(on=on, off=off)
    with wrong_use():
        if off:
            auto.switch(False)
            print("Automatic import is off.")
            return 0
        if not (library := configured_library()) or not user_sources():
            raise WrongUse(f"set `library` and `source` in {CONFIG_PATH}")
        root, sources, _ = check_paths(library, user_sources(), None)
        if on:
            auto.switch(True)
            print(f"Automatic import is on: {', '.join(map(str, sources))} to {root}.")
            return 0
    if user_setting("slskd_key"):
        try:
            discography.repair(root, organizer_library_db(root), sources)
        except ValueError as exc:  # slskd may be off: the import goes on.
            print(f"Cannot repair downloads: {exc}", file=sys.stderr)
    return auto.run(sources, root, importer.Options(auto=True), organizer_data_dir())


@command("ui", "Follow and run the building of a library in the browser")
def ui_command(
    library: LibraryFolder = None,
    source: Annotated[list[Path], typer.Option("--source", metavar="DIR", help="Folder of album folders to import from (repeatable)")] = [],  # noqa: B006
    old: Annotated[Path | None, typer.Option("--old", metavar="DIR", help="Library that LIBRARY replaces, to see what is left")] = None,
    port: Annotated[int, typer.Option("--port", help="Port of the page (0: any free one)")] = ui.PORT,
    no_browser: Annotated[bool, typer.Option("--no-browser", help="Do not open the browser")] = False,
) -> int:
    """Open a local web page with the albums of LIBRARY, what they miss, the folders of a source to import, the tracks of suspect
    quality and the albums of an old library left to rebuild. --source and --old default to `source` and `old` in the config file."""
    given = tuple(name for name, value in (("library", library), ("source", source), ("old", old)) if value)
    if not old and (value := user_setting("old")):
        old = Path(value)
    with wrong_use():
        folders = check_paths(library_folder(library, new=True), source or user_sources(), old)
    return ui.run(*folders, port, not no_browser, given)
