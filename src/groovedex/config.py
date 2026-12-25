"""Paths, the user config file and the beets config groovedex generates."""

from __future__ import annotations

import fcntl
import getpass
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.parse
import weakref
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path

import platformdirs
import tomlkit

from . import records
from .scan import check_paths, paths_overlap
from .text import VERSIONS

# beets runs in this interpreter's environment, so it always matches the installed version.
BEET = [sys.executable, "-m", "beets"]


WAITING = "Waiting for another groovedex task to finish..."
locks = weakref.WeakSet()  # Those that this process holds (importer.wait_for_lock).


def added_since(since: float) -> str:
    """A beets query for the items added at or after `since` (a time.time() value)."""
    return f"added:{time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(since))}.."


class Failed(ValueError):
    """What was asked for is right, but cannot be done now. Exit code 1, not that of wrong use."""


class Stopped(KeyboardInterrupt):
    """The system asks groovedex to stop: like Ctrl+C, but only this process may have got the signal."""


def run_beets(command: list[str], **popen_options) -> int:
    """Run a beets command that writes files or the database, and return its exit code.

    Ctrl+C reaches beets too, and beets then stops on its own. subprocess.run
    would kill it 0.25 s later, perhaps in the middle of writing a file.
    beets holds the lock too: if groovedex is killed, the next one waits until beets has ended.
    """
    options = records.for_beets() | popen_options
    options["pass_fds"] = (*options.get("pass_fds", ()), *(lock.fileno() for lock in locks if not lock.closed))
    process = subprocess.Popen(command, **options)
    try:
        return process.wait()
    except KeyboardInterrupt as exc:
        if isinstance(exc, Stopped):
            process.terminate()  # beetsplug/clean_stop.py makes it a clean stop.
        print("\nWaiting for beets to stop (press Ctrl+C again to kill it)...", file=sys.stderr, flush=True)
        try:
            process.wait()
        except KeyboardInterrupt:
            process.kill()
            process.wait()
        raise


def make_config(
    destination: Path, library_db: Path, *, preview: bool = False,
    force: bool = False, move: bool = False, auto: bool = False, fingerprint: bool = False,
    partial: bool = False, incomplete: bool = False,
    chosen: bool = False, as_is: bool = False, target: int = 0,
    rematch: bool = False, sources: Iterable[str] = (), by_tags: bool = False,
) -> str:
    """Build a beets config; preview keeps only the plugins needed for matching.

    Without force every step keeps work already done, so a re-run changes nothing.
    """
    sources, yaml_force = [*filter(None, sources)], "yes" if force else "no"
    # sources: "bandcamp" and "discogs", after the person asked for them. Never in an import that chooses by itself.
    # musicbrainz is a plugin in beets 2.x: without it there is no metadata source.
    # chroma (AcoustID) is opt-in: it costs a few seconds and extra lookups per album.
    # no_videos, first: a video named like a song is not imported.
    # title_retry: a very bad match is searched again without "(Remastered 2021)" etc.
    plugin_names = ["no_videos", "musicbrainz", *(["other_sources", *sources] if sources else []), *(["chroma"] if fingerprint else []), "title_retry", "inline", "zero"]
    # Without --force, a duplicate album replaces only the tracks it has in better
    # quality (beetsplug/quality_upgrade.py); --force replaces the whole album.
    # Either way, the replaced files go to replaced_dir, never deleted.
    # rematch: the files are in the library already, so none is replaced.
    if not preview and not rematch:
        # importsource: keeps where each song came from. Not for a rematch: that is the library itself. Never its
        # `suggest_removal`, which offers to delete the source.
        plugin_names += ["quality_upgrade", "importsource"]
    if not preview:
        plugin_names += [
            # keep_extras: booklets, logs and cue sheets come along with the songs, and follow them.
            "keep_extras",
            # more_tags: writers, producers, performers and other credits, which beets does not read.
            "more_tags",
            # mbsync: `beet mbsync` brings the tags of albums that are in the library up to date.
            "mbsync",
            # scrub drops every tag beets does not manage (e.g. copyright: PMEDIA),
            # keeping embedded art, before beets writes its own tags.
            # clean_stop: replaygain would swallow Ctrl+C. keep_lyrics: groovedex looks for lyrics after the import
            # (groovedex/lyrics), as beets' own lyrics plugin takes the first result without a second source.
            # exact_art: no iTunes cover of another album when iTunes lacks this one.
            # deezer_art: a Deezer source, which fetchart only sees if loaded first.
            "scrub", "replaygain", "clean_stop", "keep_lyrics", "exact_art", "deezer_art", "fetchart", "embedart",
        ]
    plugin_names.append("album_progress")  # Last: it reports when the other ones are through.
    plugin_yaml = "\n".join(f"  - {name}" for name in plugin_names)

    optional_plugins = f"discogs:\n  user_token: {json.dumps(user_setting('discogs_token'))}\n" if "discogs" in sources else ""
    if not preview:
        optional_plugins += '''
# Fetch full-size artwork (Cover Art Archive/iTunes originals, not thumbnails).
# minwidth rejects the small covers bundled with downloads; maxwidth caps huge scans.
fetchart:
  auto: yes
  # beets' default sources, then Deezer as the last resort (beetsplug/deezer_art.py).
  sources: [filesystem, coverart, itunes, amazon, albumart, cover_art_url, deezer]
  high_resolution: yes
  minwidth: 1000
  maxwidth: 3000
  enforce_ratio: 1%
  # A FLAC picture block holds at most 16 MB: a large PNG scan can't be embedded.
  # JPEG and a size cap (resized with ImageMagick) keep every cover embeddable.
  cover_format: JPEG
  max_filesize: 8000000
  # Which source the cover came from, in `art_source` of the album.
  store_source: yes
# Replace the bundled low-res embedded cover; kept as-is if nothing better was found.
embedart:
  auto: yes
  ifempty: no

# ReplayGain 2.0 track and album gain, computed locally with ffmpeg, all tracks in
# parallel. Sample peak: true peak resamples 4x and is ~2.5x slower at 96 kHz.
replaygain:
  auto: {gain}
  backend: ffmpeg
  parallel_on_import: yes
  peak: sample
  overwrite: {yaml_force}
'''.format(
        yaml_force=yaml_force,
        # A rematch moves the files while the gain is measured in parallel: albums.rematch does it afterwards.
        gain="no" if rematch else "yes",
    )

    destination_yaml = json.dumps(str(destination), ensure_ascii=False)  # YAML has no pairs of \\u for an emoji.
    # Lower-quality tracks replaced by an upgrade; delete them yourself when sure.
    replaced_dir_yaml = json.dumps(str(library_db.with_suffix(".replaced")), ensure_ascii=False)
    verdicts_yaml = json.dumps(str(verdicts_path(library_db)), ensure_ascii=False)
    library_yaml = json.dumps(str(library_db), ensure_ascii=False)
    # Per-library state file: the global one would let dry runs mark albums as imported.
    statefile_yaml = json.dumps(str(library_db.with_suffix(".state.pickle")), ensure_ascii=False)
    # Idempotent default: skip albums already imported. quality_upgrade switches this once it is
    # loaded: to a per-track upgrade, or with keep_all (--force) to a replacement of the album.
    # Never "remove" here: without the plugin, beets would delete the old files for good.
    duplicate_action = "keep" if rematch else "skip"
    incremental = "no" if force else "yes"
    # Preview imports in place and writes nothing; `beet move -p` then shows the paths.
    # Copies are reflinks (copy-on-write clones) where the filesystem allows it
    # (btrfs, XFS): no extra space, and the source (e.g. a seeding torrent) is
    # untouched by tag writes. Elsewhere beets falls back to a normal copy.
    # --partial: folders holding a few tracks of an album (e.g. a playlist download).
    # Missing tracks then cost nothing and do not cap the match below strong, and the
    # search leaves out the track count, which would rank singles first.
    # incomplete: an album with a few holes that other folders fill. They still count a little,
    # so an edition with even more missing tracks does not win.
    match_yaml = "  max_rec:\n    missing_tracks: strong\n" if partial or incomplete else ""
    # chosen: the user picked the release, so whatever differs is accepted.
    if chosen:
        match_yaml = "  max_rec:\n    missing_tracks: strong\n    unmatched_tracks: strong\n"
    strong_threshold = "1.0" if chosen else "0.10" if auto else "0.04"
    # Every candidate comes from MusicBrainz, but beets counts chroma as a second source and
    # then takes ~5% off each match for its "data source".
    match_yaml += "  distance_weights:\n    data_source: 0.0\n"
    if partial:
        match_yaml += "    missing_tracks: 0.0\n"
    if target:
        # The songs join the release of that album, though their tags may name another edition of it.
        match_yaml += "    album_id: 0.0\n    track_id: 0.0\n"
    move_files = "yes" if move and not preview else "no"
    reflink = "auto" if not preview and not move else "no"
    return f'''directory: {destination_yaml}
library: {library_yaml}
statefile: {statefile_yaml}

# quality_upgrade and title_retry are installed with groovedex (src/beetsplug).
plugins:
{plugin_yaml}

quality_upgrade:
  replaced_dir: {replaced_dir_yaml}
  keep_all: {yaml_force}
  verdicts: {verdicts_yaml}
  target: {target}

import:
  autotag: {"no" if as_is else "yes"}
  # --by-tags: a folder with songs of several albums. beets then remembers the songs, not the folder.
  group_albums: {"yes" if by_tags else "no"}
  copy: no
  move: {move_files}
  reflink: {reflink}
  write: {"no" if preview else "yes"}
  # Drop source tags (e.g. a release group's PMEDIA label/comments) before
  # applying the MusicBrainz match, so stale fields can't survive.
  from_scratch: yes
  duplicate_action: {duplicate_action}
  incremental: {incremental}
  # Skipped albums (e.g. uncertain --auto matches) are not recorded as done,
  # so the next run offers them again.
  incremental_skip_later: yes
  resume: yes
  # --auto: apply only strong matches without asking; skip uncertain albums
  # (they stay in the source, so a later interactive re-run can handle them).
  quiet: {"yes" if auto else "no"}
  quiet_fallback: skip
  timid: {"no" if auto else "yes"}

# Search by year and by the folder's track count, so a 14-track deluxe folder
# ranks the 14-track edition first. Not label/country/catalognum/media:
# downloaded files often carry junk there (label: PMEDIA), which misleads the search.
musicbrainz:
  extra_tags: [year{"" if partial or incomplete else ", tracks"}]
  # Albums have many same-titled editions; beets scores every candidate and the
  # track-count penalty picks the closest. Each costs ~1 s (MusicBrainz 1 req/s).
  search_limit: 10
  # Genres come from MusicBrainz: Last.fm now refuses beets' shared API key.
  genres: yes
  # The IDs of the release at other services, where MusicBrainz links to it. beetsplug/more_tags.py writes them to the files.
  external_ids: {{discogs: yes, bandcamp: yes, spotify: yes, deezer: yes, tidal: yes}}

# Digital rips: rank digital/CD releases above vinyl or cassette editions.
match:
  # --auto applies matches of 90%+ (default 96%): junk tags in downloads cost ~5-8%.
  strong_rec_thresh: {strong_threshold}
  preferred:
    media: ["Digital Media|File", CD]
{match_yaml}
# Number tracks independently on each disc (01-01, 02-01, ...).
per_disc_numbering: yes

# Use the original album year (not a reissue's), falling back to the release year.
item_fields:
  folder_year: "str(original_year or year or 'Unknown Year')"
  disc_track: 'f"{{int(disc or 1):02d}}-{{int(track or 0):02d}}"'

paths:
  default: "$albumartist/$folder_year - $album%aunique{{}}/$disc_track - $title"
  comp: "$albumartist/$folder_year - $album%aunique{{}}/$disc_track - $title"

# Also clean release-group junk on albums imported as-is (no match applied).
zero:
  fields: comments label
  comments: [pmedia]
  label: [pmedia]
  update_database: yes
{optional_plugins}
asciify_paths: no
# beets' defaults, plus the CD pregap ("hidden track one audio") that rippers save as track 0.
ignore: [".*", "*~", "System Volume Information", "lost+found", "*(HTOA)*"]
'''


# The links of releases that are not at MusicBrainz.
BANDCAMP_LINK = re.compile(r"https://[a-z0-9-]+\.bandcamp\.com/(?:album|track)/[^\s/?#]+")
DISCOGS_LINK = re.compile(r"https://(?:www\.)?discogs\.com/(?:[^\s?#]+/)?release/([0-9]+)[^\s/?#]*")


def source_of(release: str) -> tuple[str, str]:
    """The plugin of beets that knows this release, and the ID that it gives it. Two times nothing: MusicBrainz."""
    if found := BANDCAMP_LINK.match(release):
        return "bandcamp", found[0]
    if found := DISCOGS_LINK.match(release):
        need_source("discogs")
        return "discogs", found[1]
    return "", ""


def need_source(name: str) -> None:
    if name not in ("bandcamp", "discogs"):
        raise ValueError(f"not bandcamp or discogs: {name}")
    if name == "discogs" and not user_setting("discogs_token"):
        raise ValueError("Discogs wants your token, from https://www.discogs.com/settings/developers. Save it with: groovedex config discogs_token=-")


def elsewhere(release: str) -> str:
    """The page of an album of the library that is from Bandcamp or Discogs. Nothing: it is from MusicBrainz, or has no release."""
    return release if BANDCAMP_LINK.match(release) else f"https://www.discogs.com/release/{release}" if release.isdigit() else ""


def load_beets(settings: str) -> None:
    """Load beets with these settings (`make_config`) and its plugins into this process, for what no beets command does.
    beets keeps both in globals, so only one set of plugins fits in a process."""
    from beets import config, plugins
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".yaml") as file:
        file.write(settings)
        file.flush()
        config.set_file(file.name)
        config["import"]["timid"].get()  # Read the file while it exists.
    plugins.load_plugins()


def organizer_data_dir() -> Path:
    return platformdirs.user_data_path("groovedex", ensure_exists=True).resolve()  # The file lists hold resolved paths.


def organizer_library_db(destination: Path) -> Path:
    """Return a persistent, destination-specific DB isolated from normal beets."""
    destination_id = hashlib.sha256(os.fsencode(str(destination))).hexdigest()[:16]
    return organizer_data_dir() / f"beets-{destination_id}.db"


def verdicts_path(library_db: Path) -> Path:
    """The record of spectrum.Verdicts for a library."""
    return library_db.with_suffix(".audio.json")


def output_dir(library_db: Path) -> Path:
    """Where the page finds what the commands made for it."""
    return library_db.with_suffix(".files")


def missing_list(library_db: Path) -> Path:
    """The songs that the last search for missing ones found. No file: never looked for."""
    return output_dir(library_db) / "missing.csv"


def playlist_checked(library_db: Path) -> Path:
    """The playlist that the page checked last: its file name and content."""
    return library_db.with_suffix(".playlist.json")


def playlist_songs(library_db: Path) -> Path:
    """The songs of checked playlists that the person asked the page to download, a CSV like `missing_list`."""
    return library_db.with_suffix(".playlist.csv")


def write_config(destination: Path, library_db: Path, **options) -> Path:
    """Write the library's config next to its DB; it stays for later `beet` use.

    Only defaults belong here: a run's --force/--move/--auto must not leak into
    later manual `beet import` runs, so main() puts those in a temporary config.
    """
    config_path = library_db.with_suffix(".yaml")
    write_whole(config_path, make_config(destination, library_db, **options))
    return config_path


CONFIG_PATH = platformdirs.user_config_path("groovedex") / "config.toml"


# "Artist - Album" lines: albums the user found only in 16-bit on Qobuz. `groovedex hi-res` hides them.
NO_HIRES_PATH = CONFIG_PATH.parent / "no-hires.txt"


def user_setting(name: str) -> str:
    """A string setting from CONFIG_PATH, or "" if it is not set."""
    if not CONFIG_PATH.exists():
        return ""
    with CONFIG_PATH.open("rb") as config_file:
        value = tomllib.load(config_file).get(name)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"`{name}` in {CONFIG_PATH} must be a string")
    if value and name in SECRETS:
        records.secrets.add(value)
    return value or ""


def user_sources() -> list[Path]:
    """The `source` folders: one string or a list of them in CONFIG_PATH."""
    if not CONFIG_PATH.exists():
        return []
    with CONFIG_PATH.open("rb") as config_file:
        value = tomllib.load(config_file).get("source") or []
    folders = [value] if isinstance(value, str) else value
    if not isinstance(folders, list) or not all(isinstance(folder, str) for folder in folders):
        raise ValueError(f"`source` in {CONFIG_PATH} must be a string or a list of strings")
    return [Path(folder) for folder in folders if folder]


SECRETS = ("genius_token", "slskd_key", "server_key", "acoustid_key", "setlist_key", "translator_key", "discogs_token", "musicbrainz_token")  # Never shown by the page.
SETTINGS = ("library", "source", "old", "keep", "prefer", "phone", "phone_quality", "phone_rule", "listenbrainz_user", "slskd_url", "clear_downloads", "prefer_country", "prefer_original", "server", "server_url", "server_user", "player",
            "translate_to", "artist_pictures", "musicbrainz_user", *SECRETS)
NOT_FROM_THE_PAGE = ("player",)  # It is a command: the page must not start any program.
SERVERS = ("subsonic", "emby", "plex", "kodi", "mpd")
PREFERENCES = ("deluxe", "standard")
QUALITIES = ("opus-96", "opus-128", "opus-160", "opus-192", "opus-256", "mp3-320", "flac-16", "original")
CHOICES = {"keep": VERSIONS, "prefer": PREFERENCES, "phone_quality": QUALITIES, "clear_downloads": ("yes", "no"), "prefer_original": ("yes", "no"),
           "server": SERVERS, "artist_pictures": ("yes", "no")}


def write_whole(path: Path, text: str | bytes, mode: int | None = None) -> None:
    """Write a file so that nobody ever finds half of it, for example after a full disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    if mode is not None:
        temporary.touch(mode=0o600)
        temporary.chmod(mode)  # Before the text is in it: it may hold secrets.
    try:
        temporary.write_bytes(text if isinstance(text, bytes) else text.encode())
        temporary.replace(path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def save_user_settings(values: dict[str, str | list[str]]) -> None:
    """Set settings in CONFIG_PATH (an empty value removes one). The other lines, comments included, stay.
    `change_settings` checks them first."""
    text = CONFIG_PATH.read_text(encoding="utf-8") if CONFIG_PATH.exists() else ""
    settings = tomlkit.parse(text)
    for name, value in values.items():
        if name not in SETTINGS:
            raise ValueError(f"unknown setting {name!r}")
        old = settings.get(name)
        if not value:
            settings.pop(name, None)
            continue
        if isinstance(old, list) and isinstance(value, list):  # Line by line, for the comments between them.
            for index in reversed(range(len(old))):
                if old[index] not in value:
                    del old[index]
            old.extend(one for one in value if one not in old)
        if old != value:
            settings[name] = value
    expected = {name: value for name, value in (tomllib.loads(text) | values).items() if value or name not in values}
    if tomllib.loads(text := tomlkit.dumps(settings)) != expected:
        raise ValueError(f"cannot change {CONFIG_PATH} safely: edit it by hand")
    target = CONFIG_PATH.resolve()  # It may be a link into a dotfiles folder.
    secret = any(name in expected for name in SECRETS) or not target.exists()
    write_whole(target, text, mode=0o600 if secret else target.stat().st_mode & 0o777)


def configured_library() -> Path | None:
    """The `library = "..."` folder from CONFIG_PATH, if set."""
    library = user_setting("library")
    return Path(library).expanduser() if library else None



def read_settings() -> dict:
    """All that is in CONFIG_PATH, also what is wrong."""
    try:
        return tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    except (OSError, ValueError) as exc:  # tomllib.TOMLDecodeError is a ValueError.
        raise ValueError(f"Cannot read {CONFIG_PATH}: {exc}") from exc


def shown_settings() -> dict:
    """For people and programs: of a secret only whether it is set."""
    values = read_settings()
    shown = {name: values.get(name) or "" for name in SETTINGS} | {name: bool(values.get(name)) for name in SECRETS}
    return shown | {"source": [shown["source"]] if isinstance(shown["source"], str) and shown["source"] else shown["source"] or []}


def _folder(value: str) -> str:
    """As it was typed, but good from every folder."""
    return value if not value or value.startswith("~") else str(Path(value).absolute())


def listed(source) -> list:
    """`source` of the settings file: one folder, or a list."""
    return source if isinstance(source, list) else [source] if source else []


def readable(name: str, value) -> bool:
    """Whether a value of the settings file has the right type."""
    return value is None or isinstance(value, str) or name == "source" and isinstance(value, list) and all(isinstance(one, str) for one in value)


def change_settings(given: dict[str, str | list[str]]) -> None:
    """Check these settings together, then save all of them, or none. An empty value removes one."""
    with (organizer_data_dir() / "settings.lock").open("w") as lock:  # Between the look at the file and the change of it.
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = read_settings()
        save_user_settings(values := checked(given, now))
        if values.get("phone") and values["phone"] != now.get("phone"):  # The page always sends it, also while its disk is away.
            phone_mount(Path(values["phone"]), new=True)


def phone_mount(folder: Path, new: bool = False) -> Path:
    """The mount that the phone folder was on when it was set. Without its disk, the folder may be there, and empty."""
    folder, path = folder.expanduser().resolve(), organizer_data_dir() / "phone-mount.json"
    with suppress(OSError, ValueError, KeyError, TypeError):
        known = json.loads(path.read_text(encoding="utf-8"))
        if not new and known["folder"] == str(folder):
            return Path(known["at"])
    at = next(parent for parent in (folder, *folder.parents) if parent.is_mount())
    write_whole(path, json.dumps({"folder": str(folder), "at": str(at)}))
    return at


def check_phone(phone: Path, library: Path, sources: list[Path], old: Path | None) -> None:
    """The copy for the phone must not be mixed with the music."""
    for name, folder in (("library", library), *(("source", source) for source in sources), ("old", old)):
        if folder and paths_overlap(phone.expanduser().resolve(), folder.expanduser().resolve()):
            raise ValueError(f"phone: the folder must be separate from `{name}`: {folder}")


def check_server(server: str, url: str) -> None:
    """Whether the address fits the kind of the music server."""
    if not url:
        raise ValueError("server_url is needed: the address of the music server")
    if server == "mpd":
        if not re.fullmatch(r"[\w.-]+:\d{1,5}", url):
            raise ValueError("server_url must be a name with a port for mpd, such as localhost:6600")
        return
    try:
        parts = urllib.parse.urlsplit(url)
        right = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0
    except ValueError:  # The port.
        right = False
    if not right or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("server_url must be an address such as http://127.0.0.1:4533, without a name, a password or a question mark")
    if server == "kodi" and parts.scheme != "http":
        raise ValueError("server_url must begin with http:// for kodi")


def checked(given: dict[str, str | list[str]], now: dict) -> dict[str, str | list[str]]:
    """These settings as they are saved, if they are right and fit those of `now`."""
    if unknown := [name for name in given if name not in SETTINGS]:
        raise ValueError(f"unknown setting: {', '.join(unknown)}. There are {', '.join(SETTINGS)}")
    for name, choices in CHOICES.items():
        if given.get(name) and given[name] not in choices:
            raise ValueError(f"{name} must be one of {', '.join(choices)}")
    if url := given.get("slskd_url"):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("slskd_url must be an address such as http://127.0.0.1:5030")
    if {"server", "server_url"} & set(given) and (server := given.get("server", now.get("server"))):
        check_server(server, given.get("server_url", now.get("server_url") or ""))
    if (language := given.get("translate_to")) and not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", language):
        raise ValueError("translate_to must be the code of a language, such as it, de or pt-BR")
    if command := given.get("player"):
        try:
            shlex.split(command)
        except ValueError as exc:
            raise ValueError(f"player is not a right command: {exc}") from exc
    if re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", str(given.get("listenbrainz_user") or "").strip()):
        raise ValueError("listenbrainz_user is your name there, not your token. groovedex needs no token")
    values = dict(given)
    if countries := given.get("prefer_country"):
        values["prefer_country"] = countries = re.sub(r"\s", "", countries).upper()
        if not re.fullmatch(r"[A-Z]{2}(,[A-Z]{2})*", countries):
            raise ValueError("prefer_country must be codes of countries with two letters, the best first, such as GB,XE (XE is Europe, XW is worldwide)")
    for name in ("library", "old", "phone"):
        if name in values:
            values[name] = _folder(values[name])
    if "source" in values:
        sources = [_folder(value) for value in values["source"] if value]
        values["source"] = sources[0] if len(sources) == 1 else sources
    if {"library", "source", "old"} & set(values):
        _check_folders(now, now | values, set(values))
    if values.get("phone") and values["phone"] != now.get("phone") and not Path(values["phone"]).expanduser().is_dir():
        raise ValueError(f"phone: no such directory: {values['phone']}")
    new = now | values
    if (rule := values.get("phone_rule")) and rule != now.get("phone_rule") and new.get("library") and (library_db := organizer_library_db(Path(new["library"]))).exists():
        from . import fields, query  # They need this module.
        try:
            query.check(fields.open_library(Path(new["library"]), library_db), rule)
        except query.WrongQuery as exc:
            raise ValueError(f"phone_rule: {exc}") from exc
    if {"library", "source", "old", "phone"} & set(values) and isinstance(new.get("phone"), str) and new["phone"] and new.get("library"):
        old = new.get("old")
        check_phone(Path(new["phone"]), Path(new["library"]), [Path(one) for one in listed(new.get("source"))], Path(old) if old else None)
    return values


def _check_folders(now: dict, new: dict, given: set[str]) -> None:
    def folders(value) -> list[Path]:
        return [Path(one) for one in listed(value) if one and isinstance(one, str)]
    if not (library := new.get("library")):
        raise ValueError("the library folder is needed")
    if not isinstance(library, str):
        raise ValueError(f"`library` in {CONFIG_PATH} must be a string")
    old = new.get("old") if "old" in given and new.get("old") != now.get("old") else None  # Its drive may be away now.
    root, sources, _ = check_paths(Path(library), folders(new.get("source")), Path(old) if old else None)
    if root.exists() and not root.is_dir():
        raise ValueError(f"library: not a folder: {root}")
    before = {folder.expanduser().resolve() for folder in folders(now.get("source"))}
    for source in sources:  # A folder already in use may be on an unplugged drive.
        if source not in before and not source.is_dir():
            raise ValueError(f"source: no such directory: {source}")
    if isinstance(now.get("library"), str) and now["library"] and Path(now["library"]).expanduser().resolve() != root:
        with (organizer_data_dir() / "import.lock").open("w") as lock:  # As importer.wait_for_lock.
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Failed("the library cannot change while a task runs") from None


def _secret(name: str) -> str:
    """One line from the person or from the program that runs this. Never an argument: other programs can read those."""
    value = (getpass.getpass(f"{name}: ") if sys.stdin.isatty() and not records.active() else sys.stdin.readline()).strip()
    if not value:
        raise ValueError(f"no value for {name}. To remove it: {name}=")
    return value


def run(words: list[str]) -> int:
    """`words`: names to show, or NAME=VALUE to set."""
    pairs = [word.partition("=") for word in words]
    if {bool(sign) for _, sign, _ in pairs} == {True, False}:
        raise ValueError("either show settings (NAME) or set them (NAME=VALUE)")
    names = list(dict.fromkeys(name for name, _, _ in pairs))
    if unknown := [name for name in names if name not in SETTINGS]:
        raise ValueError(f"unknown setting: {', '.join(unknown)}. There are {', '.join(SETTINGS)}")
    if pairs and pairs[0][1]:
        given: dict[str, str | list[str]] = {}
        for name, _, value in pairs:
            value = value.strip()
            if name == "source":
                given[name] = [*given.get(name, []), value]
                continue
            if name in given:
                raise ValueError(f"{name} is there twice")
            if name in SECRETS and value and value != "-":
                raise ValueError(f"other programs can read what is typed here: use {name}=- and give the key when asked")
            given[name] = value
        read_settings()  # Before it asks for a key.
        change_settings(given | {name: _secret(name) for name in given if name in SECRETS and given[name]})
        print(f"Saved in {CONFIG_PATH}")
    shown = {name: value for name, value in shown_settings().items() if name in (names or SETTINGS)}
    records.data(settings=shown)
    for name, value in shown.items():
        text = ("set" if value else "") if name in SECRETS else ", ".join(value) if isinstance(value, list) else str(value)
        print(f"{name} = {text or 'not set'}")
    return 0
