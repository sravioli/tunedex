"""Command line: `groovedex COMMAND`. What each command takes; what it does is in the other modules."""

from __future__ import annotations

import dataclasses
import functools
import inspect
import os
import shlex
import signal
import sqlite3
import sys
from contextlib import contextmanager, suppress
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Literal

import typer
from beets.dbcore.db import DBAccessError
from beets.library import Library
from typer.core import TyperGroup

from . import albums as album_commands
from . import (
    ask,
    auto,
    backup,
    care,
    config,
    covers,
    dedupe,
    diff,
    discography,
    discover,
    edit,
    facts,
    hires,
    importer,
    inbox,
    listens,
    matches,
    missing,
    moved,
    others,
    phone,
    playlist,
    records,
    setup,
    soulseek,
    status,
    ui,
)
from .check import analyze_new, mark_fine, run_check
from .config import (
    CHOICES,
    CONFIG_PATH,
    PREFERENCES,
    Failed,
    Stopped,
    configured_library,
    missing_list,
    organizer_data_dir,
    organizer_library_db,
    output_dir,
    user_setting,
    user_sources,
    verdicts_path,
    write_config,
)
from .importer import not_imported, skipped_albums
from .lyrics import lyrics_pass
from .notify import import_and_notify
from .scan import albums_of, audio_files, check_paths, need_sources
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
    records.outlast_the_reader()
    for name in SYSTEM_STOPS:
        if signal.getsignal(name) != signal.SIG_IGN:  # nohup
            signal.signal(name, stop)
    commands = typer.main.get_command(app)
    if new := moved.new_form(sys.argv[1:], {name: {option: not getattr(param, "is_flag", False) for param in one.params for option in param.opts}
                                            for name, one in commands.commands.items()}):
        print(f"groovedex: this command has a new form: {shlex.join(['groovedex', *new])}", file=sys.stderr)
        return 2
    try:
        return commands(sys.argv[1:] or alone(), prog_name="groovedex", standalone_mode=False) or 0
    except KeyboardInterrupt:  # At the question of `alone`. The commands have their own answer to it.
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except WrongUse as exc:
        print(f"groovedex: {exc.format_message()}", file=sys.stderr)
        return exc.exit_code
    except typer.TyperException as exc:  # What Typer itself refuses: it knows the usage of the command.
        exc.show(sys.stderr)
        return exc.exit_code


def alone() -> list[str]:
    """What `groovedex` runs without a command, also from a menu: the page. In a terminal it offers the setup there first."""
    with suppress(OSError, ValueError, EOFError):  # Settings that cannot be read: the page says so.
        if ask.possible() and not configured_library() and ask.yes("No library is set yet. Set up groovedex now?", default=True):
            return ["setup"]
    return ["ui", f"--port={ui.PORT}"]


# The commands in the order of the help.
GROUPS = {
    "Everyday": ("setup", "status", "import", "check", "download", "auto", "ui"),
    "One album": ("album",),
    "Library": ("inbox", "discography", "new", "discover", "hi-res", "dedupe", "replaced", "lyrics", "tags", "covers", "mark", "diff", "playlist", "phone", "backup", "config", "search", "stats", "listens", "server", "share"),
}


class InGroups(TyperGroup):
    def list_commands(self, ctx) -> list[str]:
        return [name for names in GROUPS.values() for name in names]


app = typer.Typer(
    cls=InGroups, add_completion=False, pretty_exceptions_enable=False, context_settings={"help_option_names": ["-h", "--help"]},
    help="Import music into a clean beets library. Without a command, open the page.",
    epilog="Exit codes: 0 it worked; 1 it failed, found problems, or you said no; 2 wrong use, nothing was done; 130 stopped.")
album_app = typer.Typer(no_args_is_help=True)
app.add_typer(album_app, name="album", rich_help_panel="One album", help="Work with one album: better, info, matches, rematch, edit, cover, remove")


def show_version(wanted: bool) -> None:
    if wanted:
        print(f"groovedex {version('groovedex')}")
        raise typer.Exit


@app.callback()
def options_of_all(_version: Annotated[bool, typer.Option("--version", "-V", callback=show_version, is_eager=True, help="Show the version")] = False) -> None:
    pass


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
                    prepare(check=name not in ("config", "setup"))  # Those correct a wrong value.
                    with others.news_for_the_server(name, options.get("library")):
                        code = function(**options) or 0
                    return records.result(code)
                except KeyboardInterrupt:  # Here, or Typer would take it.
                    print("\nInterrupted.", file=sys.stderr)
                    return records.result(130)
                except Failed as exc:
                    print(f"groovedex: {exc}", file=sys.stderr)
                    return records.result(1, str(exc))
                except ask.Declined as exc:
                    print(exc)
                    return records.result(1, declined=True)
                except ask.NoAnswer as exc:
                    raise WrongUse(str(exc)) from exc
                except WrongUse:  # Nothing was done: no record.
                    raise
                except (OSError, sqlite3.Error, DBAccessError) as exc:  # A full disk, a folder that may not be written to.
                    text = f"{exc.strerror}: {exc.filename}" if isinstance(exc, OSError) and exc.filename else str(exc)
                    print(f"groovedex: {text}", file=sys.stderr)
                    return records.result(1, text)
                except Exception as exc:
                    records.result(1, f"{type(exc).__name__}: {exc}")
                    raise
        signature = inspect.signature(function, eval_str=True)
        run.__signature__ = signature if name in ("ui", "setup") else signature.replace(parameters=[
            *signature.parameters.values(), inspect.Parameter("json", inspect.Parameter.KEYWORD_ONLY, default=False, annotation=Json)])
        group, _, last = name.rpartition(" ")
        panel = next((panel for panel, names in GROUPS.items() if name in names), None)
        (album_app if group == "album" else app).command(last, rich_help_panel=panel, help=f"{summary}\n\n{' '.join((function.__doc__ or '').split())}", short_help=summary)(run)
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
        for name, choices in CHOICES.items():
            if check and (value := user_setting(name)) and value not in choices:
                raise ValueError(f"`{name}` must be one of {', '.join(choices)}, not {value!r}")
    except (OSError, ValueError) as exc:  # tomllib.TOMLDecodeError is a ValueError.
        raise WrongUse(f"Cannot read {CONFIG_PATH}: {exc}") from exc
    # Isolate from the user's own beets config (e.g. `autotag: no` would disable matching).
    os.environ["BEETSDIR"] = str(organizer_data_dir())


def library_folder(value: Path | None, new: bool = False) -> Path:
    """The library that was named, or the configured one. `new`: it may not exist yet."""
    if not (value := value or configured_library()):
        raise WrongUse("no library is set: run `groovedex setup`, or name one with --library.")
    library = value.expanduser().resolve()
    if not new and not library.is_dir():
        raise WrongUse(f"Library directory does not exist: {library}")
    return library


def imported_library(value: Path | None) -> tuple[Path, Path]:
    """The same, with its database, which must exist."""
    library = library_folder(value)
    library_db = organizer_library_db(library)
    if not library_db.exists():
        raise WrongUse(f"No groovedex database for {library}: import it with `groovedex import` first.")
    return library, library_db


def one_of(**options) -> None:
    """Refuse options that exclude each other."""
    if len(given := [f"--{name.replace('_', '-')}" for name, value in options.items() if value]) > 1:
        raise WrongUse(f"{' and '.join(given)} cannot be used together.")


# What several commands share.
AlbumFolder = Annotated[Path, typer.Argument(metavar="FOLDER", help="The album's folder in the library")]
LibraryOption = Annotated[Path | None, typer.Option("--library", metavar="DIR", help="The library (default: `library` in the settings)")]
Yes = Annotated[bool, typer.Option("--yes", "-y", help="Do not ask")]
CHANGES = f"What to change: {', '.join(edit.FIELDS)}. Several genres: genres='Rock; Metal'"
OnlySay = Annotated[bool, typer.Option("--dry-run", "-n", help="Only say what would change")]
Version = Literal[VERSIONS]
# The services limit how often one may ask (iTunes Search: about 20 requests a minute), so few.
LyricsJobs = Annotated[int, typer.Option("--jobs", "-j", min=1, metavar="N", help="Tracks to look up lyrics for in parallel")]

DryRun = Annotated[bool, typer.Option("--dry-run", "-n", help="Find the MusicBrainz matches and show the exact output paths. Changes nothing")]
Force = Annotated[bool, typer.Option("--force", "-f", help="Redo work already done: import albums again that are in the library (replacing "
                                                     "them), and get lyrics, genres and ReplayGain again. Without it, a second run changes nothing")]
Fingerprint = Annotated[bool, typer.Option("--fingerprint", help="Also match by audio fingerprint (AcoustID): helps badly tagged files, slower")]
Partial = Annotated[bool, typer.Option("--partial", help="The folders hold only some tracks of each album (e.g. songs downloaded from a playlist): "
                                                         "match them without counting the album's other tracks against the match")]
Move = Annotated[bool, typer.Option("--move", help="Move files out of the source instead of copying (stops torrent seeding)")]
NoLyrics = Annotated[bool, typer.Option("--no-lyrics", help="Do not look for lyrics at all (faster imports)")]
NoCheck = Annotated[bool, typer.Option("--no-check", help="Do not check the new tracks after the import (it decodes each one)")]


@command("setup", "Set up groovedex: its folders, services and automatic import")
def setup_command() -> int:
    """Asks for the library, the source folders, slskd and Genius, says which helper programs are missing, and can turn on the automatic
    import. It shows what is set now, and saves only at the end. A program uses `config` instead."""
    with wrong_use():
        return setup.run()


@command("status", "Show what needs attention, and the command for it")
def status_command(library: LibraryOption = None) -> int:
    """The folders that wait, albums without a sure match, missing songs, suspect songs, failed downloads and the automatic import.
    From what groovedex knows already: it asks neither MusicBrainz nor slskd."""
    with wrong_use():
        root, sources, _ = check_paths(library_folder(library, new=True), user_sources(), None)
    return status.run(root, organizer_library_db(root), sources)


@command("import", "Import SOURCE into the library")
def import_command(
    source: Annotated[Path | None, typer.Argument(metavar="SOURCE", help="Root containing artist folders, one artist or album folder, one song, or a zip")] = None,
    library: Annotated[Path | None, typer.Option("--library", metavar="DIR", help=(
        "The library (default: `library` in the settings). It may not exist yet"))] = None,
    skipped: Annotated[bool, typer.Option("--skipped", help=(
        "Instead of SOURCE: ask about each album that earlier imports skipped"))] = False,
    only_list: Annotated[bool, typer.Option("--list", "-l", help="With --skipped: only list the albums")] = False,
    auto: Annotated[bool, typer.Option("--auto", help="Unattended: apply strong MusicBrainz matches without asking and skip "
                                                      "uncertain albums (choose their matches later with --skipped)")] = False,
    notify: Annotated[bool, typer.Option("--notify", help="Show the result as a desktop notification")] = False,
    also: Annotated[list[Path], typer.Option("--also", metavar="DIR", help="Another source folder, imported together with SOURCE (repeatable)")] = [],  # noqa: B006
    only: Annotated[list[Path], typer.Option("--only", metavar="FOLDER", help="Import only this album folder of SOURCE (repeatable)")] = [],  # noqa: B006
    release: Annotated[str, typer.Option("--release", metavar="ID", show_default=False, help=(
        "Import the folder as this MusicBrainz release (ID or URL), or as the one at this Bandcamp or Discogs link, without asking. Other folders given with it must hold songs "
        "of the same album"))] = "",
    as_is: Annotated[bool, typer.Option("--as-is", help="Import with the tags of the files, without a MusicBrainz match")] = False,
    damaged: Annotated[bool, typer.Option("--damaged", help="Import folders with damaged songs too. Without it, they are left out")] = False,
    by_tags: Annotated[bool, typer.Option("--by-tags", help="A folder holds songs of several albums: sort them by the album in their tags, and match each album")] = False,
    dry_run: DryRun = False, force: Force = False, fingerprint: Fingerprint = False, partial: Partial = False, move: Move = False,
    no_lyrics: NoLyrics = False, no_check: NoCheck = False, lyrics_jobs: LyricsJobs = 4,
) -> int:
    """Copy SOURCE into the library, matched and tagged with MusicBrainz."""
    options = importer.Options(auto=auto, release=release, as_is=as_is, dry_run=dry_run, force=force, fingerprint=fingerprint,
                               partial=partial, damaged=damaged, by_tags=by_tags, move=move, no_lyrics=no_lyrics, no_check=no_check, lyrics_jobs=lyrics_jobs)
    if skipped:
        for other, value in {"auto": auto, "notify": notify, "also": also, "only": only, "release": release, "as_is": as_is}.items():
            one_of(skipped=skipped, **{other: value})
        if source:
            raise WrongUse("--skipped takes no SOURCE: it offers the folders that earlier imports skipped.")
        return import_skipped(library_folder(library), options, only_list)
    if only_list:
        raise WrongUse("--list is for --skipped.")
    if not source:
        raise WrongUse("name the SOURCE to import, or use --skipped for the albums that earlier imports skipped.")
    one_of(release=release, as_is=as_is)
    one_of(release=release, by_tags=by_tags)
    if not (auto or release or as_is):
        ask.need("use --auto to import only the sure matches")
    with wrong_use():
        root, sources, _ = check_paths(library_folder(library, new=True), [source, *also], None)
    for folder in sources:
        if not folder.exists():
            raise WrongUse(f"Source directory does not exist: {folder}")
    albums = albums_of(sources)
    if not albums:
        raise Failed("No audio found. Expected a directory shaped like source/Artist/Album/track.flac.")
    if only:
        chosen = {folder.expanduser().resolve() for folder in only}
        if unknown := chosen - set(albums):
            raise WrongUse(f"--only: not an album folder of {', '.join(map(str, sources))}: {', '.join(map(str, sorted(unknown)))}")
        albums = [album for album in albums if album in chosen]
    with wrong_use():
        config.source_of(release)  # Discogs without a token.
    if release and len(albums) > 1 and not only:
        raise WrongUse("--release needs one album: choose its folder with --only.")
    run = import_and_notify if notify and not dry_run else importer.run
    return run(sources, root, albums, options, organizer_data_dir())


def import_skipped(root: Path, options: importer.Options, only_list: bool) -> int:
    library_db = organizer_library_db(root)
    import_log = library_db.with_suffix(".import.log")
    albums = not_imported(skipped_albums(import_log.read_text(encoding="utf-8", errors="replace") if import_log.exists() else ""),
                          library_db.with_suffix(".state.pickle"))
    if not albums:
        print("No skipped album is left.")
        return 0
    if only_list:
        records.data(skipped=[{"folder": str(album), "reason": "no sure match"} for album in albums])
        print("\n".join(map(str, albums)))
        print(f"\n{len(albums)} skipped album(s). Run `groovedex import --skipped` to choose their matches.")
        return 0
    ask.need("--list shows the albums, and `groovedex import FOLDER --release ID` imports one of them")
    # Albums imported since they were skipped are passed over by beets (incremental import).
    sources = [Path(os.path.commonpath([album.parent for album in albums]))]
    return importer.run(sources, root, albums, options, organizer_data_dir())


@command("check", "Check every song: sound, tags, cover, lyrics", form=marked("check", "fine", "not_fine", "clean"))
def check_command(
    library: LibraryOption = None,
    fast: Annotated[bool, typer.Option("--fast", help="Do not decode the audio: check only tags, covers, lyrics and the database "
                                                      "(seconds, not minutes)")] = False,
    new_audio: Annotated[bool, typer.Option("--new-audio", help="Only look for fake quality in the tracks that were not analyzed yet")] = False,
    fine: Annotated[list[Path], typer.Option("--fine", metavar="FILE", help="The sound of this track is fine: do not report it again as suspect or changed (repeatable)")] = [],  # noqa: B006
    not_fine: Annotated[list[Path], typer.Option("--not-fine", metavar="FILE", help="Take --fine back (repeatable)")] = [],  # noqa: B006
    clean: Annotated[bool, typer.Option("--clean", help="Instead: move the leftover files, which belong to no album, to the trash of the computer")] = False,
    yes: Yes = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", "-n", help="With --clean: only say what would go")] = False,
) -> int:
    """Decode every track and check basic tags, ReplayGain, embedded cover, lyrics, missing tracks and the beets database.
    Changes no music; exits 1 when a check fails."""
    one_of(fast=fast, new_audio=new_audio, fine=fine, not_fine=not_fine, clean=clean)
    if (yes or dry_run) and not clean:
        raise WrongUse("--yes and --dry-run are for --clean.")
    if clean:
        return care.clean(*imported_library(library), organizer_data_dir(), yes=yes, dry_run=dry_run)
    if fine or not_fine:
        with wrong_use():
            return mark_fine(*imported_library(library), fine or not_fine, bool(fine))
    if new_audio:
        return analyze_new(*imported_library(library))
    return run_check(organizer_data_dir(), library_folder(library), decode=not fast)


@command("download", "Find the missing songs, and download them from Soulseek",
         form=lambda options: "download --list" if options["only_list"] else marked("download", "hide", "show")(options))
def download_command(
    library: LibraryOption = None,
    only_list: Annotated[bool, typer.Option("--list", "-l", help="Only find and list the missing songs")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Download what is missing without asking")] = False,
    from_file: Annotated[Path | None, typer.Option("--from", metavar="FILE", help=(
        "Instead: the songs of this CSV that the library lacks, for example one that --output or `groovedex playlist` wrote"))] = None,
    suspects: Annotated[bool, typer.Option("--suspects", help=(
        "Instead: another copy of the songs that `groovedex check` found suspect. The import then replaces them"))] = False,
    repair: Annotated[bool, typer.Option("--repair", help=(
        "Instead: what did not arrive of downloaded albums, 3 times per album, once an hour, and then once a day, and once a day what nobody "
        "shared before. `groovedex auto` and the page do this by themselves"))] = False,
    only: Annotated[list[str], typer.Option("--only", metavar="SONG", help=(
        'Only this song, as "ARTIST / ALBUM / TITLE", of the last search, --from or --suspects; another copy if it was downloaded before. With '
        "--repair: only this album, at once (its MusicBrainz release group). Repeatable"))] = [],  # noqa: B006
    live: Annotated[bool, typer.Option("--live", help="Also find live songs (left out by default)")] = False,
    keep: Annotated[Version | None, typer.Option("--keep", help=(
        "Leave out the other versions of a song you have as this one: explicit, clean or radio (default: `keep` in the settings)"))] = None,
    no_fingerprint: Annotated[bool, typer.Option("--no-fingerprint", help=(
        "Do not ask AcoustID whether a track of the same title is the same audio: match by title and length only (faster)"))] = False,
    output: Annotated[Path | None, typer.Option("--output", "-o", metavar="FILE", help=(
        "Also write the missing songs to this file: CSV, or M3U for a .m3u or .m3u8 file"))] = None,
    hide: Annotated[list[str], typer.Option("--hide", metavar="ID", help=(
        "Take this failed download off the list and no longer look for it: a song as for --only, or the ID of an album (repeatable)"))] = [],  # noqa: B006
    show: Annotated[list[str], typer.Option("--show", metavar="ID", help="Take --hide back (repeatable)")] = [],  # noqa: B006
) -> int:
    """Look up on MusicBrainz which songs the albums of the library lack, show them, and ask before the download. Left out are live songs and
    those that the library has under another album (the same recording, the same audio by AcoustID, or the same title, version and length).
    slskd then gets the best lossless copy with the same title, version and length. It needs `slskd_key` in the settings. The songs arrive
    where slskd puts its downloads: import them from there."""
    one_of(**{"list": only_list, "from": from_file, "suspects": suspects, "repair": repair, "hide": hide, "show": show})
    one_of(only=only, list=only_list, hide=hide, show=show)
    search = not (from_file or suspects or repair or only or hide or show)
    if not search and (live or keep or no_fingerprint or output):
        raise WrongUse("--live, --keep, --no-fingerprint and --output are for the search for missing songs.")
    if repair or hide or show:
        root = library_folder(library, new=True)  # An artist's albums may come before the library.
        library_db = organizer_library_db(root)
        with wrong_use():
            if hide or show:
                return discography.hide(root, library_db, hide or show, bool(hide))
            if only:
                return discography.retry(only, root, library_db, user_sources())
            return discography.repair(root, library_db, user_sources())
    root, library_db = imported_library(library)
    listed = missing_list(library_db)
    if search:
        if not only_list:
            if not yes:
                ask.need("--yes downloads what is missing, --list only shows it")
            soulseek.connect()  # Without a key, a long search would be for nothing.
        code = missing.print_missing_tracks(write_config(root, library_db), root, library_db, output=output and output.expanduser(),
                                            record=listed, live=live, fingerprint=not no_fingerprint, keep=keep or user_setting("keep") or None)
        if only_list:
            return code
    elif not from_file and not suspects and not listed.exists():
        raise WrongUse("nobody has looked for missing songs yet: run `groovedex download --list` first.")
    items = Library(str(library_db), directory=str(root)).items()
    with wrong_use():
        try:
            songs = (soulseek.suspects_of(items, Verdicts(verdicts_path(library_db)).entries) if suspects
                     else soulseek.songs_of((from_file or listed).expanduser(), items))
        except OSError as exc:
            raise ValueError(str(exc)) from exc
    if only:
        songs = [song for song in songs if playlist.song_id(song) in only]
    if search:
        hidden = discography.read_hidden(library_db)  # The person does not want these.
        songs = [song for song in songs if playlist.song_id(song) not in hidden]
        if not songs:
            print("\nNothing to download.")
            return 0
        if not yes:
            ask.confirm(f"\nDownload {len(songs)} song(s)?", "use --yes", "Nothing downloaded.")
    discography.wanted_again(library_db, {playlist.song_id(song) for song in songs})
    with discography.locked(library_db):
        return soulseek.run(songs, again=bool(only), record=lambda song, found: discography.keep_looking(
            library_db, playlist.song_id(song), None if found else
            {"title": song.title, "artist": next(iter(song.artists), ""), "album": song.album, "song": dataclasses.asdict(song)}))


@command("discography", "List the albums of an artist, or download them from Soulseek",
         form=marked("discography", "download", "all"))
def discography_command(
    artist: Annotated[str | None, typer.Argument(metavar="ARTIST", help="A name or a MusicBrainz artist ID")] = None,
    library: LibraryOption = None,
    download: Annotated[list[str], typer.Option("--download", metavar="ID", help=(
        'The ID of an album in the list (repeatable), or "albums": all studio albums you do not have'))] = [],  # noqa: B006
    all: Annotated[bool, typer.Option("--all", "-a", help="Instead of ARTIST: the studio albums that you lack of all artists of the library")] = False,
    eps: Annotated[bool, typer.Option("--eps", help="With --all: EPs too")] = False,
    singles: Annotated[bool, typer.Option("--singles", help="With --all: singles too")] = False,
) -> int:
    """List the albums, EPs and singles that MusicBrainz knows of ARTIST, and which of them you have. With --download, ask slskd for
    them, each one whole and lossless from one person (see `groovedex download`)."""
    one_of(all=all, download=download)
    if bool(artist) == all:
        raise WrongUse("name the ARTIST, or use --all for all artists of the library, not both.")
    if (eps or singles) and not all:
        raise WrongUse("--eps and --singles are for --all.")
    root = library_folder(library, new=True)  # A new library can start with this.
    if all:
        return discography.run_all(("Albums", *["EPs"][:eps], *["Singles"][:singles]), root, organizer_library_db(root), user_sources())
    with wrong_use():
        return discography.run(artist, download, root, organizer_library_db(root), user_sources())


@command("album better", "Look for a better copy of an album on Soulseek")
def better_command(folder: AlbumFolder, library: LibraryOption = None) -> int:
    """Download an album of the library again if someone shares it complete in a better quality. The import then replaces the tracks;
    the old files go to the replaced ones."""
    root, library_db = imported_library(library)
    with wrong_use():
        return discography.better(folder, root, library_db, user_sources())


@command("dedupe", "Remove the albums whose tracks are all in a larger album")
def dedupe_command(
    library: LibraryOption = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", "-n", help="Only list the albums to remove")] = False,
    force: Annotated[bool, typer.Option("--force", "-f", help="Also remove incomplete albums and albums with better-quality copies")] = False,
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
    in the .replaced folder. --keep and --prefer default to `keep` and `prefer` in the settings."""
    root, library_db = imported_library(library)
    return dedupe.run(root, library_db, organizer_data_dir(), dry_run=dry_run, force=force, yes=yes,
                      keep=keep or user_setting("keep") or None, prefer=prefer or user_setting("prefer") or "deluxe",
                      fingerprints=not no_fingerprint, only=only)


@command("album remove", "Remove an album; its files are kept in the .replaced folder")
def remove_command(folder: AlbumFolder, library: LibraryOption = None, yes: Yes = False, dry_run: OnlySay = False) -> int:
    """Its files go to the .replaced folder, and `groovedex replaced --restore` puts them back. Later imports pass over its source
    folder."""
    root, library_db = imported_library(library)
    with wrong_use():
        return album_commands.remove(root, library_db, organizer_data_dir(), folder, yes, dry_run)


@command("album rematch", "Tag an album of the library again, as another release")
def rematch_command(
    folder: AlbumFolder, release: Annotated[str, typer.Option("--release", metavar="ID", help="MusicBrainz release ID or link")],
    library: LibraryOption = None, lyrics_jobs: LyricsJobs = 4, dry_run: OnlySay = False,
) -> int:
    """For an album that was matched to the wrong release: tag, name and move its files again, as the MusicBrainz release ID. Tracks
    that are not on it stay in the old album."""
    root, library_db = imported_library(library)
    with wrong_use():
        return album_commands.rematch(root, library_db, organizer_data_dir(), folder, release, lyrics_jobs, dry_run)


@command("album edit", "Change the tags of an album or a song by hand")
def edit_command(
    folder: AlbumFolder,
    values: Annotated[list[str], typer.Argument(metavar="NAME=VALUE", show_default=False, help=CHANGES)] = [],  # noqa: B006
    library: LibraryOption = None,
    song: Annotated[str, typer.Option("--song", metavar="N", show_default=False, help="Only song N, or DISC-N: 5, or 2-5")] = "",
    reset: Annotated[list[str], typer.Option("--reset", metavar="NAME", help="Take the change of this one back (repeatable)")] = [],  # noqa: B006
    dry_run: OnlySay = False,
) -> int:
    """The files, the folder and the playlists follow. A change lasts: new tags from MusicBrainz, a rematch and a better copy
    leave it."""
    root, library_db = imported_library(library)
    with wrong_use():
        return edit.change(root, library_db, organizer_data_dir(), folder, values, song, reset, dry_run)


@command("album cover", "List the covers that there are for an album, and take one")
def cover_command(
    folder: AlbumFolder, library: LibraryOption = None,
    take: Annotated[int | None, typer.Option("--take", metavar="N", show_default=False, help="Take cover N of the last list")] = None,
    given: Annotated[str | None, typer.Option("--from", metavar="FILE-OR-LINK", show_default=False, help="Take your own: a file, or a link with https")] = None,
) -> int:
    """The new cover goes into the songs too. The old one goes to the .replaced folder, and `groovedex replaced --restore` puts it back."""
    if take is not None and given is not None:
        raise WrongUse("--take and --from do not go together.")
    root, library_db = imported_library(library)
    with wrong_use():
        return covers.run(root, library_db, organizer_data_dir(), folder, take, given)


@command("covers", "Look for the covers that albums lack")
def covers_command(library: LibraryOption = None) -> int:
    """For each album without a cover, or with one under 1000 pixels. An old cover goes to the .replaced folder."""
    root, library_db = imported_library(library)
    return covers.missing(root, library_db, organizer_data_dir())


@command("mark", "Give songs or albums stars or a heart")
def mark_command(
    paths: Annotated[list[Path], typer.Argument(metavar="PATH", help="A song, or a folder with all its songs")],
    library: LibraryOption = None,
    rating: Annotated[int | None, typer.Option("--rating", min=0, max=5, show_default=False, help="1 to 5 stars; 0 takes them away")] = None,
    favorite: Annotated[bool | None, typer.Option("--favorite/--no-favorite", show_default=False, help="A favorite, or none")] = None,
) -> int:
    """groovedex keeps them, not the files. They last when a better copy replaces the song."""
    root, library_db = imported_library(library)
    with wrong_use():
        return edit.mark(root, library_db, organizer_data_dir(), paths, rating, favorite)


@command("replaced", "List, restore or delete the files that better copies replaced",
         form=lambda options: "replaced --restore" if options["restore"] else "replaced --delete" if options["delete"] else "replaced")
def replaced_command(
    library: LibraryOption = None,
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


@command("backup", "Save what groovedex knows about the library in a zip file")
def backup_command(
    library: LibraryOption = None,
    output: Annotated[Path | None, typer.Option("--output", "-o", metavar="FILE", help="Where to write it (default: groovedex's data folder)")] = None,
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


@command("lyrics", "Get lyrics for every track, if they are sure to be right")
def lyrics_command(
    library: LibraryOption = None, lyrics_jobs: LyricsJobs = 4,
    force: Annotated[bool, typer.Option("--force", "-f", help=(
        "Also search for the tracks that have a time for each word already. Lyrics are replaced only if two sources agree that they "
        "are wrong"))] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", "-n", help="Search, but write nothing")] = False,
) -> int:
    """Run the word-synced lyrics pass over every track of the library, for example after a failed or interrupted import. Imports
    nothing."""
    root = library_folder(library)
    library_db = organizer_library_db(root)
    # A folder never imported by this script has no DB to keep in sync.
    sync_db = library_db.exists()
    lock = importer.lock_library(root, library_db, organizer_data_dir())  # noqa: F841 (held until the end)
    records.data(dry_run=dry_run)
    config_path = library_db.with_suffix(".yaml") if dry_run else write_config(root, library_db)
    return int(not lyrics_pass(config_path, sorted(audio_files(root)), lyrics_jobs, force, sync_db=sync_db, dry_run=dry_run))


@command("tags", "Get the tags of the library from MusicBrainz again", form=marked("tags", "from_files"))
def tags_command(
    folder: Annotated[Path | None, typer.Argument(metavar="[FOLDER]", help="Only the album in this folder of the library")] = None,
    library: LibraryOption = None,
    from_files: Annotated[bool, typer.Option("--from-files", help="List the tags that another program changed in the files; with --yes, take them over")] = False,
    yes: Yes = False, dry_run: OnlySay = False,
) -> int:
    """Brings the tags of the albums that have a MusicBrainz match up to date: names, dates, genres, credits and IDs. What you
    changed with `groovedex album edit` stays. Lyrics, covers and the places of the files stay too."""
    if from_files and folder:
        raise WrongUse("--from-files looks at the whole library: leave the folder out.")
    root, library_db = imported_library(library)
    if from_files:
        return edit.from_files(root, library_db, organizer_data_dir(), yes and not dry_run)
    with wrong_use():
        return album_commands.update_tags(root, library_db, organizer_data_dir(), folder, dry_run)


@command("hi-res", "List the albums under 24-bit", form=marked("hi-res", "hide", "show"))
def hires_command(
    library: LibraryOption = None,
    open_links: Annotated[bool, typer.Option("--open", help="Check the albums one by one: open each Qobuz search and ask if it has Hi-Res")] = False,
    include_all: Annotated[bool, typer.Option("--all", "-a", help="Also list the albums recorded as 16-bit only on Qobuz")] = False,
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


@command("playlist", "Make a playlist from a Spotify playlist, or smart playlists", form=marked("playlist", "smart", "listenbrainz", "mix"))
def playlist_command(
    csv: Annotated[Path | None, typer.Argument(metavar="CSV", help="The playlist, exported with Exportify (default: export it now)")] = None,
    library: LibraryOption = None,
    output: Annotated[Path | None, typer.Option("--output", "-o", metavar="FILE", help="Where to write the playlist (default: NAME.m3u8 in the library)")] = None,
    name: Annotated[str | None, typer.Option("--name", help="Playlist name (default: the CSV file name)")] = None,
    smart: Annotated[bool, typer.Option("--smart", help=(
        "Make one of the songs of the last 30 days, one of the 24-bit songs and one for each genre and broad genre, and update them after each import. Deleting them all ends that"))] = False,
    listenbrainz: Annotated[bool, typer.Option("--listenbrainz", help="Make the playlists that ListenBrainz has for you now, from the songs of the library (needs `listenbrainz_user` in the settings)")] = False,
    mix: Annotated[int | None, typer.Option("--mix", metavar="MINUTES", min=1, show_default=False, help="Make a playlist of this length in random order, with the same chance for each artist")] = None,
    rule: Annotated[str | None, typer.Option("--rule", metavar="QUERY", show_default=False, help="For --mix: only songs that fit, as for `groovedex search`")] = None,
    concert: Annotated[str, typer.Option("--concert", metavar="LINK", show_default=False, help="Make one of the songs of a concert at setlist.fm (needs `setlist_key` in the settings)")] = "",
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Update an existing playlist without asking")] = False,
    dry_run: OnlySay = False,
) -> int:
    """Read a Spotify playlist exported as CSV with Exportify (https://exportify.net) and write an M3U8 playlist of the matching
    library tracks, with paths relative to the playlist file (Namida reads them). Lists the tracks not in the library. Without CSV,
    open Exportify in the browser and wait for the CSV in the downloads folder."""
    one_of(smart=smart, listenbrainz=listenbrainz, mix=mix is not None, concert=concert)
    if csv and concert:
        raise WrongUse("--concert takes no CSV.")
    if rule is not None and mix is None:
        raise WrongUse("--rule goes with --mix.")
    if mix is not None:
        if csv or output:
            raise WrongUse("--mix takes the songs from the library: leave out the CSV and --output.")
        root, library_db = imported_library(library)
        with wrong_use(), importer.lock_library(root, library_db, organizer_data_dir()):
            return playlist.mix(root, library_db, mix, rule or "", name, yes, dry_run)
    if (smart or listenbrainz) and (csv or output or name):
        raise WrongUse(f"--{'smart' if smart else 'listenbrainz'} makes its own playlists: leave out the CSV, --output and --name.")
    root, library_db = imported_library(library)
    if listenbrainz:
        if not (user := user_setting("listenbrainz_user")):
            raise WrongUse("groovedex does not know your name at ListenBrainz. Set it with: groovedex config listenbrainz_user=NAME")
        return playlist.recommended(discover.recommended(user), root, library_db, output_dir(library_db), yes, dry_run)
    if concert:
        with wrong_use():
            title, songs = others.concert(concert)
        if not songs:
            raise Failed("setlist.fm does not know yet what was played there")
        with wrong_use():
            return playlist.make(songs, name or title, root, library_db, output_dir(library_db), output and output.expanduser().resolve(), yes, dry_run)
    if smart:
        with importer.lock_library(root, library_db, organizer_data_dir()):
            return playlist.smart(root, library_db, dry_run)
    if not csv:
        ask.need("name the CSV of the playlist")
    with wrong_use():
        return playlist.run(csv and csv.expanduser(), root, library_db, output and output.expanduser().resolve(), name, yes, dry_run)


@command("phone", "Keep a smaller copy of the library for the phone")
def phone_command(
    library: LibraryOption = None,
    push: Annotated[bool, typer.Option("--push", help="Then send the copy to the phone at the USB port, into Music/tunedex (needs adb)")] = False,
    yes: Yes = False, dry_run: OnlySay = False,
) -> int:
    """Makes the songs that are new or have changed, in the folder `phone` and the quality `phone_quality` of the settings, and removes
    those that left the library. Lossy songs are copied as they are. Files that groovedex did not put there stay."""
    root, library_db = imported_library(library)
    if not (folder := user_setting("phone")):
        raise WrongUse("no folder is set for the copy: groovedex config phone=DIR")
    old = user_setting("old")
    with wrong_use():
        return phone.run(root, library_db, user_sources(), Path(old) if old else None, Path(folder), user_setting("phone_quality") or "opus-160", dry_run, push, yes)


@command("diff", "Compare the library with another folder")
def diff_command(
    other: Annotated[Path, typer.Argument(metavar="OTHER", help="A folder with music")], library: LibraryOption = None,
) -> int:
    """Compare them by their tags: albums only in one, missing tracks, better quality. Changes nothing."""
    return diff.run(library_folder(library), library_folder(other))


@command("album matches", "Find the MusicBrainz releases that fit an album")
def matches_command(
    folders: Annotated[list[Path], typer.Argument(metavar="FOLDER", help="An album folder, of a source or of the library. More than one: together they are the album")],
    library: LibraryOption = None,
    artist: Annotated[str, typer.Option("--artist", show_default=False, help="Search for this artist, not the one in the files")] = "",
    album: Annotated[str, typer.Option("--album", show_default=False, help="Search for this album name")] = "",
    release: Annotated[str, typer.Option("--release", metavar="ID", show_default=False, help="Look only at this MusicBrainz release (ID or link)")] = "",
    also: Annotated[list[str], typer.Option("--also", metavar="NAME", help="Ask bandcamp or discogs too (repeatable). Discogs needs `discogs_token` in the settings")] = [],  # noqa: B006
    song_list: Annotated[bool, typer.Option("--song-list", help="Only print the songs, in the form that the track parser of MusicBrainz reads. To add a release that is not there")] = False,
) -> int:
    """List the releases with how well they fit, what cost them points, and which songs they lack or have more. Changes nothing."""
    root = library_folder(library, new=True)
    with wrong_use():
        for folder in folders:
            if not folder.expanduser().exists():
                raise ValueError(f"no such directory: {folder}")
        return matches.run(root, organizer_library_db(root), [folder.expanduser().resolve() for folder in folders], artist, album, release, song_list, also)


@command("album info", "Show the credits, the facts and all tags of an album")
def info_command(folder: AlbumFolder, library: LibraryOption = None) -> int:
    """Who wrote, produced and played, where the album came from, its pages at other services, and the tags of each song: those of the
    database, and those of the file where they differ. Changes nothing."""
    with wrong_use():
        return facts.show_album(*imported_library(library), folder)


@command("search", "Find songs by any field, such as year:1990..1999", form=marked("search", "albums"))
def search_command(
    query: Annotated[str, typer.Argument(metavar="QUERY", help=(
        "Words, or fields: 'year:1990..1999 bitdepth:24', 'producers:\"Butch Vig\"'. \"\" finds all. Put -- before one that begins with -"))],
    library: LibraryOption = None,
    albums: Annotated[bool, typer.Option("--albums", help="List the albums of the songs that fit")] = False,
    output: Annotated[Path | None, typer.Option("--output", "-o", metavar="FILE.csv", help="Also write the list to this file")] = None,
    save: Annotated[str | None, typer.Option("--save", metavar="NAME", show_default=False, help="Make the smart playlist NAME of it: it follows the search, until you delete its file")] = None,
) -> int:
    """List the songs that fit, in the search language of beets."""
    if output and save is not None:
        raise WrongUse("--output and --save do not go together.")
    if output and output.suffix.lower() != ".csv":
        raise WrongUse("--output writes CSV: name a .csv file.")
    with wrong_use():
        return facts.search(*imported_library(library), query, albums, output and output.expanduser(), save)


@command("stats", "Count the songs, hours and albums of the library")
def stats_command(
    query: Annotated[str, typer.Argument(metavar="[QUERY]", show_default=False, help="Only the songs that fit, as for `groovedex search`")] = "",
    library: LibraryOption = None,
) -> int:
    """Songs, hours and size, and the albums by decade, format, genre and country of the artist. Changes nothing."""
    with wrong_use():
        return facts.show_stats(*imported_library(library), query)


@command("inbox", "List the album folders of the sources that wait to be imported", form=marked("inbox", "hide", "show", "trash", "clear"))
def inbox_command(
    library: LibraryOption = None,
    source: Annotated[list[Path], typer.Option("--source", metavar="DIR", help="Source folder (repeatable; default: `source` in the settings)")] = [],  # noqa: B006
    hide: Annotated[list[Path], typer.Option("--hide", metavar="FOLDER", help="Do not offer this folder for import; its files stay (repeatable)")] = [],  # noqa: B006
    show: Annotated[list[Path], typer.Option("--show", metavar="FOLDER", help="Take --hide back (repeatable)")] = [],  # noqa: B006
    trash: Annotated[list[Path], typer.Option("--trash", metavar="FOLDER", help="Move this folder to the trash of the computer (repeatable)")] = [],  # noqa: B006
    clear: Annotated[bool, typer.Option("--clear", help="Move the downloads of slskd whose songs are all in the library to the trash, and take them off slskd's list")] = False,
    yes: Yes = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", "-n", help="With --trash or --clear: only say what would go")] = False,
) -> int:
    """List them by state: ready to import, without a sure match, still downloading, or hidden."""
    one_of(hide=hide, show=show, trash=trash, clear=clear)
    if (yes or dry_run) and not (trash or clear):
        raise WrongUse("--yes and --dry-run are for --trash and --clear.")
    with wrong_use():
        root, sources, _ = check_paths(library_folder(library, new=True), source or user_sources(), None)
        library_db = organizer_library_db(root)
        if hide or show:
            return inbox.hide(library_db, sources, hide or show, bool(hide))
        if trash:
            return inbox.trash(root, library_db, sources, trash, yes=yes, dry_run=dry_run)
        if clear:
            return inbox.clear(root, library_db, sources, yes=yes, dry_run=dry_run)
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


@command("server", "Tell the music server to look for new files")
def server_command() -> int:
    """groovedex does this by itself after each command that changes the library, if `server` and `server_url` are set. This one says whether
    the server answers."""
    with wrong_use():
        return others.run_server()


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
            raise WrongUse("no library or no source folder is set: run `groovedex setup`.")
        root, sources, _ = check_paths(library, user_sources(), None)
        if on:
            auto.switch(True)
            print(f"Automatic import is on: {', '.join(map(str, sources))} to {root}.")
            return 0
        need_sources(sources)
    discover.daily(root, organizer_library_db(root), sources)
    listens.daily(root, organizer_library_db(root))
    if user_setting("slskd_key"):
        try:
            discography.repair(root, organizer_library_db(root), sources)
        except ValueError as exc:  # slskd may be off: the import goes on.
            print(f"Cannot repair downloads: {exc}", file=sys.stderr)
    return auto.run(sources, root, importer.Options(auto=True), organizer_data_dir())


@command("share", "Give AcoustID or MusicBrainz what you have")
def share_command(
    where: Annotated[Literal["acoustid", "musicbrainz"], typer.Argument(metavar="WHERE", help="acoustid: the fingerprints of your songs. musicbrainz: your albums, for your collection there")],
    library: LibraryOption = None, yes: Yes = False,
) -> int:
    """Says how many first, and asks. Only songs and albums that MusicBrainz knows are sent. Your files stay as they are."""
    root, library_db = imported_library(library)
    with wrong_use():
        return (others.share_acoustid if where == "acoustid" else others.share_musicbrainz)(root, library_db, yes)


Listed = Annotated[bool, typer.Option("--hidden", help="List only the hidden ones")]


@command("new", "List what the artists of the library have brought out", form=marked("new", "hide", "show", "hidden"))
def new_command(
    library: LibraryOption = None,
    hide: Annotated[list[str], typer.Option("--hide", metavar="ID", help="Take this release off the list (repeatable)")] = [],  # noqa: B006
    show: Annotated[list[str], typer.Option("--show", metavar="ID", help="Take --hide back (repeatable)")] = [],  # noqa: B006
    hidden: Listed = False,
    tell: Annotated[bool, typer.Option("--notify", help="Also show what is new in a desktop notification")] = False,
) -> int:
    """Ask MusicBrainz for the albums, EPs and singles of the last 90 days, and announced ones, that the library lacks. `groovedex auto` and the page
    do so once a day."""
    one_of(hide=hide, show=show, hidden=hidden, notify=tell)
    with wrong_use():
        root, sources, _ = check_paths(library_folder(library, new=True), user_sources(), None)
        library_db = organizer_library_db(root)
        if hide or show:
            return discover.mark(library_db, "release", hide or show, bool(hide), discover.release_names(library_db))
    return discover.show_hidden(library_db, "release") if hidden else discover.new(root, library_db, sources, tell)


@command("discover", "Suggest artists that fit those of the library", form=marked("discover", "hide", "show", "hidden", "save", "unsave", "saved"))
def discover_command(
    library: LibraryOption = None,
    hide: Annotated[list[str], typer.Option("--hide", metavar="ID", help="Never suggest this artist (repeatable)")] = [],  # noqa: B006
    show: Annotated[list[str], typer.Option("--show", metavar="ID", help="Take --hide back (repeatable)")] = [],  # noqa: B006
    hidden: Listed = False,
    save: Annotated[list[str], typer.Option("--save", metavar="ID", help="Save this artist for later (repeatable)")] = [],  # noqa: B006
    unsave: Annotated[list[str], typer.Option("--unsave", metavar="ID", help="Take --save back (repeatable)")] = [],  # noqa: B006
    saved: Annotated[bool, typer.Option("--saved", help="List only the saved ones")] = False,
) -> int:
    """Ask ListenBrainz which artists people hear together with yours. It gets the MusicBrainz IDs of your artists, and nothing else about you."""
    one_of(hide=hide, show=show, hidden=hidden, save=save, unsave=unsave, saved=saved)
    root = library_folder(library, new=True)
    library_db = organizer_library_db(root)
    if hide or show:
        with wrong_use():
            return discover.mark(library_db, "artist", hide or show, bool(hide), discover.artist_names(root, library_db))
    if save or unsave:
        with wrong_use():
            return discover.mark(library_db, "saved", save or unsave, bool(save), discover.artist_names(root, library_db))
    with wrong_use():
        return discover.show_hidden(library_db, "saved" if saved else "artist") if hidden or saved else discover.discover(root, library_db)


@command("listens", "Read from ListenBrainz how often you played each song")
def listens_command(library: LibraryOption = None) -> int:
    """Count the plays that your player sent to ListenBrainz (needs `listenbrainz_user` in the settings). It gets your name there and nothing else.
    The first time takes some minutes. After that, `groovedex auto` does so once a day."""
    root, library_db = imported_library(library)
    if not (user := user_setting("listenbrainz_user")):
        raise WrongUse("groovedex does not know your name at ListenBrainz. Set it with: groovedex config listenbrainz_user=NAME")
    return listens.run(user, root, library_db)


@command("ui", "Follow and run the building of a library in the browser")
def ui_command(
    library: LibraryOption = None,
    source: Annotated[list[Path], typer.Option("--source", metavar="DIR", help="Folder of album folders to import from (repeatable)")] = [],  # noqa: B006
    old: Annotated[Path | None, typer.Option("--old", metavar="DIR", help="An old library that this one replaces, to see what is left")] = None,
    port: Annotated[int, typer.Option("--port", "-p", help="Port of the page (0: any free one)")] = ui.PORT,
    no_browser: Annotated[bool, typer.Option("--no-browser", help="Do not open the browser")] = False,
) -> int:
    """Open a local web page with the albums of the library, what they miss, the folders of a source to import, the tracks of suspect
    quality and the albums of an old library left to rebuild. --source and --old default to `source` and `old` in the settings."""
    given = tuple(name for name, value in (("library", library), ("source", source), ("old", old)) if value)
    with wrong_use():
        if not given and not configured_library():
            user_sources()  # A wrong value: the setup cannot show it.
            return ui.run(None, [], None, port, not no_browser)
    if not old and (value := user_setting("old")):
        old = Path(value)
    with wrong_use():
        folders = check_paths(library_folder(library, new=True), source or user_sources(), old)
    return ui.run(*folders, port, not no_browser, given)
