"""`groovedex` and `groovedex ui`: a local web page to follow and run the building of a library."""

from __future__ import annotations

import errno
import fcntl
import http.client
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from collections import defaultdict
from contextlib import suppress
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path

from beets import config
from beets.dbcore.query import MatchQuery
from beets.library import Library
from mediafile import MediaFile, UnreadableFileError
from mutagen import File as MutagenFile
from mutagen import MutagenError
from PIL import Image

from . import auto, discography, discover, edit, facts, inbox, others, query, records, setup, soulseek, strays
from .check import FOREIGN, embedded_cover, image_size
from .config import (
    CONFIG_PATH,
    NOT_FROM_THE_PAGE,
    PREFERENCES,
    SECRETS,
    SETTINGS,
    Failed,
    checked,
    configured_library,
    elsewhere,
    missing_list,
    organizer_library_db,
    output_dir,
    playlist_checked,
    playlist_songs,
    read_settings,
    user_setting,
    user_sources,
    verdicts_path,
    write_whole,
)
from .covers import found_dir, read_found
from .dedupe import quality_of, quality_text
from .fields import open_library
from .hires import qobuz_search_url, recorded_no_hires
from .importer import album_names
from .lyrics.formats import timed_lines
from .lyrics.tags import read_text
from .playlist import (
    as_wanted,
    m3u8_entries,
    missing_text,
    playlist_name,
    read_exportify,
    rule_of,
    search_words,
    song_id,
)
from .replaced import Tracks, covers, extras, files, original_path, read_record, replaced_dir
from .scan import AUDIO_EXTENSIONS, albums_of, audio_files, check_paths, is_video, is_zip
from .spectrum import SECONDS, Verdicts, start_of
from .text import VERSIONS

PAGE = Path(__file__).with_name("page")
PAGE_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
    "/page.css": ("page.css", "text/css; charset=utf-8"),
    "/page.js": ("page.js", "text/javascript; charset=utf-8"),
    "/parts.js": ("parts.js", "text/javascript; charset=utf-8"),
    "/settings.js": ("settings.js", "text/javascript; charset=utf-8"),
    "/lit.js": ("vendor/lit.js", "text/javascript; charset=utf-8"),
    "/basecoat.css": ("vendor/basecoat.css", "text/css; charset=utf-8"),
    "/geist.woff2": ("vendor/geist.woff2", "font/woff2"),
    "/geist-mono.woff2": ("vendor/geist-mono.woff2", "font/woff2"),
}
ENVIRONMENT = {"PYTHONUNBUFFERED": "1", "NO_COLOR": "1"}
GROOVEDEX = [sys.executable, "-c", "from groovedex.cli import main; raise SystemExit(main())"]
SETUP = (*PAGE_FILES, "/api/state", "/api/settings", "/api/slskd")  # All that the page answers without a library.
PORT = 8765
LOG_LINES = 2000
# What the page may load. MusicBrainz's covers come from the Internet Archive, the artists' pictures from Wikimedia.
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; font-src 'self'; connect-src 'self'; "
          "img-src 'self' data: https://coverartarchive.org https://archive.org https://*.archive.org https://*.wikimedia.org; "
          "media-src 'self' https://*.dzcdn.net; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
AUDIO_BLOCK = 256 * 1024  # Bytes in memory for each song that plays.
AUDIO_KINDS = {".flac": "audio/flac", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".m4b": "audio/mp4", ".mp4": "audio/mp4", ".ogg": "audio/ogg", ".oga": "audio/ogg",
               ".opus": "audio/ogg", ".wav": "audio/wav", ".aif": "audio/aiff", ".aiff": "audio/aiff"}
MAX_BODY = 32 * 1024 * 1024  # A playlist CSV is the largest.

# What the forms of the page may pass on: per command, its flags and its options with fixed values.
IMPORT_FLAGS = ("dry-run", "force", "fingerprint", "partial", "move", "no-lyrics", "no-check", "as-is", "notify", "damaged", "by-tags")
TOOLS = {
    "check": (("fast",), {}),
    "missing": (("live", "no-fingerprint"), {"keep": VERSIONS}),
    "dedupe": (("no-fingerprint",), {"keep": VERSIONS, "prefer": PREFERENCES}),
    "lyrics": (("force", "dry-run"), {}),
    "tags": (("dry-run",), {}),
    "diff": ((), {}),
    "playlist": (("yes",), {}),
    "covers": ((), {}),
    "changed": (("yes",), {}),
    "edit": ((), {}),
    "cover": ((), {}),
    "remove": ((), {}),
    "rematch": ((), {}),
    "replaced": ((), {}),
    "backup": ((), {}),
    "phone": (("push", "dry-run"), {}),
    "smart": ((), {}),
    "clear": (("dry-run",), {}),
    "clean": (("dry-run",), {}),
    "listenbrainz": (("yes",), {}),
    "listens": ((), {}),
    "concert": (("yes",), {}),
    "download": ((), {}),
    "discography": ((), {}),
    "lacking": (("eps", "singles"), {}),
    "better": ((), {}),
    "repair": ((), {}),
    "search": ((), {}),
    "rule": ((), {}),
    "mix": ((), {}),
    "server": ((), {}),
    "share": ((), {}),
}
SHARED = ("acoustid", "musicbrainz")  # Where `groovedex share` can send something.
ALBUM_LIST = "albums.csv"  # What "Save the list" writes.


QUEUED = ("import", "download", "discography", "better", "repair")  # These wait for their turn.


def flags(body: dict, allowed: tuple[str, ...]) -> list[str]:
    return [f"--{name}" for name in allowed if body.get(name) is True]


REPAIR_CHECK = 5 * 60  # Seconds.
PATIENCE = 5  # Seconds that a task has to end when it is stopped at once.
REPAIR = "Repair"  # The title of the task that groovedex starts by itself.


class Busy(Exception):
    """Another job is running."""

    def __str__(self) -> str:
        return "Another task is running. Wait until it has finished."


def core(request: dict | None) -> dict | None:
    """A request without what the page only shows: two of the same thing may differ in it."""
    return request and {name: value for name, value in request.items() if name not in ("title", "art", "error")}


def goes_first(request: dict | None) -> bool:
    """Whether a task passes the waiting downloads: their searches can take hours."""
    return request is None or request.get("tool") == "import"


def result_of(process: subprocess.Popen, text: str = "") -> dict:
    """The `data` of a command that answers soon. ValueError with its reason if it failed."""
    out, err = process.communicate(text)
    result = next((record for line in reversed(out.splitlines()) if (record := records.read(line)) and record["type"] == "result"), None)
    if result and result["outcome"] == "ok":
        return result["data"]
    problems = [": ".join(filter(None, (Path(record["path"] or "").name, record["text"])))
                for line in out.splitlines() if (record := records.read(line)) and record["type"] == "problem"]
    said = [line for line in err.splitlines() if line.strip()] or ["the command was stopped"]
    raise ValueError(result and (result["error"] or "; ".join(problems)) or said[-1].removeprefix("groovedex: "))


def call(*command: str, text: str = "") -> dict:
    """Run a short command at once, also while a long task runs. `text`: its standard input, for keys."""
    return result_of(start(*command), text)


def csv_name(filename: str) -> str:
    """The name of a file of Exportify, without its folder."""
    name = Path(filename).name.lstrip(".")
    if not name.lower().endswith(".csv"):
        raise ValueError("choose the CSV file that Exportify made")
    if name.lower() in ("missing.csv", ALBUM_LIST):  # groovedex keeps its own lists under these names.
        raise ValueError(f"{name.lower()} is the name of groovedex's own list: rename the file first")
    return name


def missing_programs() -> list[dict]:
    return [{"name": name, "without": without} for name, without in setup.missing_programs()]


def playlist_title(body: dict) -> str:
    """The name that the person gave a playlist, "" for that of its file."""
    if "/" in (title := str(body.get("name") or "").strip()):
        raise ValueError("a playlist name cannot contain /")
    return title


def there(typed: str, file: bool = False) -> Path:
    """A folder, or a file, that the person typed."""
    path = Path(typed.strip()).expanduser()
    if not path.is_absolute() or not (path.is_file() if file else path.is_dir()):
        raise ValueError(f"no such {'file' if file else 'folder'}: {typed.strip()}")
    return path


def start(*command: str) -> subprocess.Popen:
    return subprocess.Popen([*GROOVEDEX, *command, "--json"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, errors="replace", env=os.environ | ENVIRONMENT)


class Job:
    """The one long task the page can run at a time. Imports and downloads wait for their turn."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.title, self.running, self.failed = "", False, False
        self.lines: list[str] = []
        self.done = self.total = 0
        self.stopping = False
        self.process: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None
        self.request: dict | None = None  # What the page asked for, if it can wait in the queue.
        self.waiting: list[tuple[str, object, dict]] = []
        self.steps: dict[str, str] = {}  # Of the import that runs: how far each folder is.
        self.after = ""  # What the import does once all albums are in: "lyrics" or "check".
        self.problems: dict[str, list[dict]] = {}  # Of the last task, by name: {"path", "text"}.
        self.unit = "song"  # What `done` and `total` count: songs or albums.
        self.reason = ""  # Why the last task failed, if a command said it.
        self.stuck: list[dict] = []  # Requests of an earlier start that cannot start now, each with its "error".
        self.queue_file: Path | None = None  # Keeps what runs or waits, for the next start.
        self.closed = False  # The server stops.
        self.number = 0  # Of the log: the page asks for the new lines of the one it has.
        self.dropped = 0  # How many of its first lines are gone.

    def start(self, title: str, work, request: dict | None = None) -> None:
        """Run `work`. If another task is running: Busy, or with a `request`, run it after that one.
        The repair that groovedex starts by itself gives way: it goes on later."""
        with self.lock:
            if self.closed:
                raise Busy
            self.stuck = [other for other in self.stuck if core(other) != core(request)]
            if self.running:
                if request is None and self.occupied():
                    raise Busy
                if request and core(request) in map(core, self.asked()):
                    return
                first = goes_first(request)
                place = sum(goes_first(waiting[2]) for waiting in self.waiting) if first else len(self.waiting)
                self.waiting.insert(place, (title, work, request))
                self.save_queue()
                if first and self.title == REPAIR:
                    self.stopping = True
                    if self.process:
                        self.interrupt(self.process)
                return
            self.title, self.running, self.failed, self.lines, self.done, self.total = title, True, False, [], 0, 0
            self.stopping, self.process, self.request, self.problems, self.reason = False, None, request, {}, ""
            self.number, self.dropped = self.number + 1, 0
            self.save_queue()

        def run(work) -> None:
            while work:
                try:
                    failed = bool(work(self))
                except Exception as exc:  # Shown on the page; the server goes on.
                    self.say(f"{type(exc).__name__}: {exc}")
                    failed = True
                self.failed |= failed and not self.stopping  # Stopped by the person: not a problem.
                with self.lock:
                    work = self.request = self.process = None
                    if self.waiting:
                        self.title, work, self.request = self.waiting.pop(0)
                        self.stopping = False  # Only the one before was stopped.
                        self.done = self.total = 0
                        self.lines.append("")
                    else:
                        self.running = False
                    self.save_queue()
        self.thread = threading.Thread(target=run, args=(work,))
        self.thread.start()

    def say(self, line: str) -> None:
        """A line for the log, which keeps only the last ones."""
        with self.lock:
            self.lines.append(line)
            if (extra := len(self.lines) - LOG_LINES) > LOG_LINES // 10:  # Not at every line.
                del self.lines[:extra]
                self.dropped += extra

    def occupied(self) -> bool:
        """Whether a task runs that the person has to wait for. Call it with the lock, or only to refuse early."""
        return self.running and (self.title != REPAIR or any(goes_first(request) for _, _, request in self.waiting))

    def asked(self) -> list[dict]:
        """The imports and downloads that run or wait."""
        return [request for request in (self.request, *(request for _, _, request in self.waiting)) if request]

    def save_queue(self) -> None:
        """Call it with the lock."""
        if self.queue_file:
            requests = self.asked()[1 if self.stopping and self.request else 0:]  # Without the one being stopped.
            try:
                write_whole(self.queue_file, json.dumps(requests + self.stuck))
            except OSError as exc:  # The disk may be full: the downloads go on all the same.
                print(f"The queue is not saved: {exc}", file=sys.stderr)

    def close(self) -> None:
        """Stop because the server stops: the saved queue stays for the next start."""
        with self.lock:
            self.queue_file, self.closed = None, True
        self.stop()

    def stop_now(self) -> None:
        """End a task that was stopped already but hangs: as a second Ctrl+C, which kills beets, and soon as `kill -9`.
        What waits goes on."""
        process = self.process if self.stopping else None

        def end(number: int) -> None:
            if self.process is process:  # Else it has ended. A program that it started may be what hangs.
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, number)
        if process:
            end(signal.SIGINT)
            timer = threading.Timer(PATIENCE, end, (signal.SIGKILL,))
            timer.daemon = True
            timer.start()

    def stop(self, request: dict | None = None) -> None:
        """Interrupt the task as Ctrl+C does: beets finishes the file it is writing. What waits is dropped.
        With a `request`, only that download: the others go on."""
        with self.lock:
            if request is not None and core(request) != core(self.request):
                self.waiting = [waiting for waiting in self.waiting if core(waiting[2]) != core(request)]
                self.stuck = [other for other in self.stuck if core(other) != core(request)]
                self.save_queue()
                return
            self.stopping = True
            if request is None:
                self.waiting.clear()
            self.save_queue()
            process = self.process
        if process:
            self.interrupt(process)

    @staticmethod
    def interrupt(process: subprocess.Popen) -> None:
        if process.poll() is None:
            with suppress(ProcessLookupError):  # It ended just now.
                os.killpg(process.pid, signal.SIGINT)

    def take(self, record: dict) -> None:
        """A record of the command that runs."""
        with self.lock:
            if record["type"] == "problem":
                self.problems.setdefault(record["problem"], []).append({"path": record["path"], "text": record["text"]})
            elif record["type"] == "result":
                self.reason = record["error"] or self.reason
                for note in record.get("notes", ()):  # The task has still worked.
                    self.problems.setdefault(note["kind"], []).append({"path": None, "text": note["text"]})
            elif (path := record["path"]) in self.steps:
                self.steps[path] = records.later(self.steps[path], record["step"])
            elif path is None:
                self.after, self.done, self.total = record["step"], 0, 0
            elif record["total"]:
                self.done, self.total, self.unit = record["done"], record["total"], record["step"]

    def state(self, number: int = -1, known: int = 0) -> dict:
        """`number`, `known`: the log that the page has, and how many lines of it. It gets the others."""
        with self.lock:
            lines, dropped = list(self.lines), self.dropped
            albums = [{"folder": folder, "step": step} for folder, step in self.steps.items()]
            problems = {name: list(paths) for name, paths in self.problems.items()}
        count = dropped + len(lines)
        first = max(count - LOG_LINES, known if number == self.number and known <= count else 0, dropped)
        return {"albums": albums, "after": self.after, "problems": problems, "reason": self.reason, "title": self.title, "stopping": self.stopping, "running": self.running, "failed": self.failed,
                "number": self.number, "first": first, "lines": lines[first - dropped:], "done": self.done, "total": self.total, "unit": self.unit,
                "request": self.request, "waiting": [request for _, _, request in self.waiting if request], "stuck": self.stuck}


class Site:
    def __init__(self, library: Path | None, sources: list[Path], old: Path | None, given: tuple[str, ...] = ()) -> None:
        """Without a library only the setup works (SETUP), which gives it one. `given`: which of these three the person named at the start. The others follow the settings file."""
        self.matches_lock = threading.Lock()
        self.read_locks, self.last_read = defaultdict(threading.Lock), {}  # Of `kept`.
        self.search: subprocess.Popen | None = None  # The match search that runs,
        self.newest: object = None  # and the one asked for last.
        self.job = Job()
        self.given, self.settings_read, self.settings_lock = set(given), last_change(CONFIG_PATH), threading.Lock()
        config.resolve()  # beets reads its settings on first use, which is not safe in two requests at once.
        self.use(library, sources, old)

    def use(self, library: Path | None, sources: list[Path], old: Path | None) -> None:
        self.duplicates: list[dict] | None = None  # What the last search for duplicate albums found,
        self.duplicate_options: list[str] = []  # and with which options.
        self.results: dict[str, dict] = {}  # By tool: the last complete result, for its page.
        self.imported: list[dict] = []  # What the imports of this page did, as `auto.read_runs`.
        self.known_downloads: dict[str, dict] | None = None  # What slskd said last.
        if library:
            self.library_db = organizer_library_db(library)
            self.verdicts_record = verdicts_path(self.library_db)
            # The lists of missing tracks and the playlists' CSVs, to download from the page.
            self.outputs = output_dir(self.library_db)
        self.library, self.sources, self.old = library, sources, old  # Last: with a library, all requests are let through.

    @property
    def named(self) -> str:
        """The library of the page, for a command: the settings may name another one."""
        return f"--library={self.library}"

    def open_library(self) -> Library | None:
        return open_library(self.library, self.library_db) if self.library_db.exists() else None

    def read(self) -> tuple[list[strays.Album], tuple[list[dict], list[dict], int]]:
        """The library as `strays.library_albums` and as `albums`. Read again only after a change."""
        return self.kept("read", (self.library_db, self.verdicts_record), lambda: (
            have := strays.library_albums(self.library_db, self.library), self.albums({album.id: album for album in have})))

    def items(self) -> list:
        """The songs of the library. Not for every look at the page: beets needs seconds for them in a large library."""
        return self.kept("items", (self.library_db,), lambda: list(library.items()) if (library := self.open_library()) else [])

    def kept(self, name: str, files: tuple[Path, ...], make):
        """What `make` returns, made again only when one of the files has changed."""
        with self.read_locks[name]:
            stamps = [last_change(path) for path in files]
            key = (files, stamps)
            if self.last_read.get(name, (None,))[0] == key:
                return self.last_read[name][1]
            found = make()
            # Changed a moment ago: another change may get the same time.
            if time.time_ns() - max(changed for changed, _ in stamps) > 10**9:
                self.last_read[name] = key, found
            return found

    def state(self, number: int = -1, known: int = 0) -> dict:
        """`number`, `known`: see `Job.state`."""
        self.follow_settings()
        if not self.library:
            return {"library": "", "sources": [], "albums": [], "waiting": [],
                    "programs": missing_programs(), "setup": {"timer": bool(shutil.which("systemctl"))},
                    "settings": self.settings(), "job": self.job_state(number, known)}
        have, (albums, suspects, unchecked) = self.read()
        settings = self.settings()
        # The timer imports into the library of the settings; the page may show another one.
        automatic = settings["auto"] and self.is_configured()
        return {
            "library": str(self.library), "found": self.library.is_dir(), "programs": missing_programs(), "version": version("groovedex"),
            "looked": missing_list(self.library_db).exists(),  # For missing songs.
            "sources": [{"path": str(source), "found": source.is_dir()} for source in self.sources],
            "old": str(self.old or ""), "oldKnown": bool(self.old) and organizer_library_db(self.old).exists(),
            "albums": albums, "suspects": suspects, "unchecked": unchecked,
            "files": self.files_by_time(),
            "waiting": self.with_ready(inbox.waiting(self.library_db, self.sources, have, automatic)), "looking": self.looking(),
            "hidden": [{"folder": str(folder), "name": folder.name} for folder in inbox.hidden_folders(self.library_db) if folder.exists()],
            "hiddenDownloads": self.hidden_downloads(),
            "left": self.left(have), "job": self.job_state(number, known),
            "replaced": self.replaced(), "rules": self.rules(), "wanted": self.wanted(),
            "noHires": recorded_no_hires(), "duplicates": self.duplicates_now(albums), "settings": settings,
            "automatic": {"last": auto.last_look()} if automatic else None, "results": self.results,
            "imports": sorted([*self.imported, *auto.read_runs(self.library_db)], key=lambda run: -run["when"]),
        }

    def albums(self, by_id: dict[int, strays.Album]) -> tuple[list[dict], list[dict], int]:
        library = self.open_library()
        if library is None:
            return [], [], 0
        entries = Verdicts(self.verdicts_record).entries
        albums, suspects, unchecked = [], [], 0
        songs_of: dict[int, list] = {}
        with library.transaction() as database:  # As strays.library_albums: only what the page shows.
            own: dict[int, dict] = {}
            for row in database.query("SELECT entity_id, key, value FROM item_attributes WHERE key IN ('vinyl', 'rating', 'favorite', 'edited', 'plays') AND value != ''"):
                own.setdefault(row["entity_id"], {})[row["key"]] = row["value"]
            countries = {row["album_id"]: row["value"] for row in database.query(
                "SELECT album_id, value FROM item_attributes JOIN items ON items.id = entity_id WHERE key = 'artist_country' GROUP BY album_id")}
            for row in database.query("SELECT id, album_id, path, disc, track, title, artist, length, bitdepth, samplerate, format, media "
                                      "FROM items ORDER BY disc, track, id"):
                songs_of.setdefault(row["album_id"], []).append(row)
        for album in library.albums():
            items = songs_of.get(album.id, [])
            fakes, songs, kinds, artist_here = 0, [], [], album.albumartist
            for item in items:
                path = os.path.join(self.library, os.fsdecode(item["path"]))  # beets leaves out the folder of the library.
                title, artist = item["title"] or "", item["artist"] or ""
                entry = entries.get(path)
                unchecked += entry is None
                kinds.append(kind := (item["bitdepth"] or 0, item["samplerate"] or 0, item["format"] or ""))
                songs.append({"id": item["id"], "disc": item["disc"] or 1, "number": item["track"] or 0, "title": title, "seconds": item["length"] or 0,
                              "artist": artist if artist != artist_here else "", "quality": quality_of([kind]),
                              "notes": entry["notes"] if entry and not entry["ok"] else [],
                              "rating": int(own.get(item["id"], {}).get("rating", 0)), "favorite": own.get(item["id"], {}).get("favorite", "0") != "0",
                              "plays": int(own[item["id"]]["plays"]) if "plays" in own.get(item["id"], {}) else None,  # None: not known.
                              "edited": list(json.loads(own.get(item["id"], {}).get("edited", "{}")))})
                if entry and entry["notes"]:
                    fakes += not entry["ok"]
                    suspects.append({"path": path, "item": item["id"], "album_id": album.id, "id": song_id(soulseek.suspect_song(library.get_item(item["id"]))),
                                     "title": title, "artist": artist_here, "album": album.album,
                                     "quality": quality_of([kind]), "notes": entry["notes"], "ok": entry["ok"],
                                     "search": qobuz_search_url(artist_here, title)})
            known = by_id.get(album.id)
            albums.append({
                "id": album.id, "folder": os.path.dirname(os.path.join(self.library, os.fsdecode(items[0]["path"]))) if items else "",
                "release": "" if elsewhere(album.mb_albumid or "") else album.mb_albumid or "", "elsewhere": elsewhere(album.mb_albumid or ""),
                "artistId": "" if elsewhere(album.mb_albumid or "") else album.mb_albumartistid or "", "artist": album.albumartist, "album": album.album,
                "year": album.original_year or album.year or 0, "tracks": len(items), "quality": quality_of(kinds),
                "vinyl": any("vinyl" in own.get(item["id"], {}) for item in items),
                "rating": songs[0]["rating"] if len({song["rating"] for song in songs}) == 1 else 0, "favorite": bool(songs) and all(song["favorite"] for song in songs),
                "plays": sum(song["plays"] or 0 for song in songs) if any(song["plays"] is not None for song in songs) else None,
                "types": list(album.albumtypes or []), "country": countries.get(album.id, ""),  # That of the artist.
                "holes": inbox.hole_names(known) if known else [], "fakes": fakes,
                "bits": max((bits for bits, _, _ in kinds), default=0),
                "songs": sorted(songs, key=lambda song: (song["disc"], song["number"])), "genres": list(album.genres or []), "broad": query.broad((album.genres or [""])[0]),
                "added": album.added or 0, "edition": {name: value for name, value in (
                    ("media", items[0]["media"] if items else ""), ("country", album.country), ("label", album.label),
                    ("number", album.catalognum), ("note", album.albumdisambig)) if value and value != "[none]"},
                "search": qobuz_search_url(album.albumartist, album.album),
            })
        albums.sort(key=lambda a: (a["artist"].casefold(), a["year"], a["album"].casefold()))
        return albums, suspects, unchecked

    def is_configured(self) -> bool:
        library = configured_library()
        return library is not None and library.resolve() == self.library.resolve()

    def job_state(self, number: int = -1, known: int = 0) -> dict:
        return self.job.state(number, known) | {"asked": self.asked()}

    def asked(self) -> dict[str, str]:
        """What the downloads that run ("searching") or wait ("queued") get: songs and albums by ID, and the folders of better copies."""
        found: dict[str, str] = {}
        for request in reversed(self.job.asked()):  # The one that runs comes last, so it counts.
            runs = request is self.job.request
            if request["tool"] == "import" or runs and self.job.stopping:
                continue
            names = request.get("albums") or request.get("songs") or ([request["folder"]] if request["tool"] == "better" else [])
            if not names:  # "Download all" names no song.
                suspects = request.get("suspects") is True
                names = ["suspects", *self.suspect_ids()] if suspects else ["missing", *(song["id"] for song in self.wanted())]
            found |= dict.fromkeys(map(str, names), "searching" if runs else "queued")
        return found

    def with_ready(self, rows: list[dict]) -> list[dict]:
        """The waiting folders, with whether they can be imported now: not those that download, wait for a download, or that an import has."""
        taken = {*list(self.job.steps), *(folder for request in self.job.asked() if request["tool"] == "import" for folder in request["folders"])}
        downloads, asked = self.known_downloads, self.asked()
        unknown = downloads is None and bool(user_setting("slskd_key"))  # Until slskd has answered.
        held = ("active", "checking", *(discography.FAILED if self.job.running and self.job.title == REPAIR else ()))  # It looks for those again.

        def ready(row: dict) -> bool:
            return not (row["downloading"] or taken & set(row["folders"]) or any(
                unknown or name in asked or (downloads or {}).get(name, {}).get("state") in held for name in row["downloads"]))
        return [row | {"ready": ready(row)} for row in rows]

    def rules(self) -> list[dict]:
        """The smart playlists that the person made from a search."""
        return [{"name": path.stem, "rule": rule, "songs": len(m3u8_entries(path.read_text(encoding="utf-8", errors="replace"), path.parent))}
                for path in sorted(self.library.glob("*.m3u8")) if (rule := rule_of(path)) is not None]

    def replaced(self) -> list[dict]:
        """The replaced files, per album folder, with what the library has in their place."""
        folder = replaced_dir(self.library_db)
        # What is no song, with the folder of its album here.
        found, others = files(folder), {path: path.parent for path in covers(folder)} | extras(folder)
        if not (found or others) or not self.library_db.exists():
            return []
        record, tracks = read_record(folder), Tracks(self.items())
        albums: dict[Path, dict] = {}
        for path, item in found.items():
            now = tracks.now(item, self.library / original_path(path, folder, record))
            try:
                stat = path.stat()
            except FileNotFoundError:  # Restored or deleted just now.
                continue
            album = albums.setdefault(path.parent, {
                "folder": str(path.parent.relative_to(folder)), "artist": item.albumartist or item.artist,
                "album": item.album, "files": [], "size": 0, "when": 0})
            album["files"].append({"path": str(path.relative_to(folder)), "title": item.title,
                                   "quality": quality_text([item]), "size": stat.st_size, "now": quality_text([now]) if now else "",
                                   "now_id": now.id if now else None})
            album["size"] += stat.st_size
            album["when"] = max(album["when"], stat.st_ctime)  # When it was moved here.
        library = self.open_library() if others else None
        for path, home in others.items():
            entry = record[str(path.relative_to(folder))]
            of = next(iter(library.albums([MatchQuery("mb_albumid", entry["album"])])), None) if library and entry.get("album") else None
            with suppress(FileNotFoundError):
                stat = path.stat()
                album = albums.setdefault(home, {
                    "folder": str(home.relative_to(folder)), "artist": of.albumartist if of else "",
                    "album": of.album if of else home.name, "files": [], "size": 0, "when": 0})
                album["files"].append({"path": str(path.relative_to(folder)), "title": "Cover" if entry.get("cover") else entry["extra"], "quality": "",
                                       "size": stat.st_size, "now": "", "now_id": None, "cover": True})  # `cover`: no song.
                album["size"] += stat.st_size
                album["when"] = max(album["when"], stat.st_ctime)
        return sorted(albums.values(), key=lambda album: -album["when"])

    def wanted(self) -> list[dict]:
        """The songs that the last "Missing tracks" found and the library still lacks, with what to search for."""
        path = missing_list(self.library_db)
        if not path.exists() or not self.library_db.exists():
            return []
        return self.kept("wanted", (path, self.library_db), lambda: [
            {"id": song_id(song), "artist": (artist := next(iter(song.artists), "")), "album": song.album,
             "title": song.title, "search": search_words(artist, song.title)}
            for song in soulseek.songs_of(path, self.items())])

    def downloads(self) -> dict[str, dict]:
        """Not part of state(): slskd may be slow or off."""
        try:
            self.known_downloads = discography.states(self.library, self.library_db, self.sources, self.items())
        except soulseek.SlskdError:
            self.known_downloads = {}
            raise
        return self.known_downloads

    def suspect_ids(self) -> set[str]:
        return {song_id(song) for song in soulseek.suspects_of(self.items(), Verdicts(self.verdicts_record).entries)}

    def looking(self) -> list[dict]:
        """What nobody shared, with links to the shops."""
        return [{"id": name, "title": one["title"], "artist": one["artist"], "album": one.get("album"), "last": one["last"],
                 "search": qobuz_search_url(one["artist"], one["title"])}
                for name, one in discography.read_looking(self.library_db).items()]

    def hidden_downloads(self) -> list[dict]:
        """The downloads that the person took off the list and that would be on it again."""
        if not (hidden := {name for name in discography.read_hidden(self.library_db) if not name.startswith("/")}):
            return []
        items = self.items()
        songs = discography.songs_known(self.library, self.library_db, items)
        found = [{"id": name, "title": song.title, "artist": next(iter(song.artists), "")} for name, song in songs.items() if name in hidden]
        record = discography.read_record(self.library_db)
        for group in discography.failed(self.library, self.library_db, self.sources, items, hidden=True) & record.keys():
            found.append({"id": group, "title": record[group][-1]["title"], "artist": record[group][-1].get("artist", "")})
        return sorted(found, key=lambda one: (one["artist"].casefold(), one["title"].casefold()))

    def call_inbox(self, option: str, folders: list[str], *more: str) -> None:
        if not folders:
            raise ValueError("choose a folder first")
        call("inbox", self.named, *(f"--source={source}" for source in self.sources),
             *(f"--{option}={folder}" for folder in folders), *more)

    def trash(self, folders: list[str]) -> None:
        """Move source folders to the trash of the system."""
        # A second page of this library does not save its queue, so the command cannot see it.
        if {folder for request in self.job.asked() if request["tool"] == "import" for folder in request["folders"]} & set(folders):
            raise ValueError("this folder is in the queue of imports")
        self.call_inbox("trash", folders, "--yes")

    def duplicates_now(self, albums: list[dict]) -> list[dict] | None:
        """The duplicates found, without those where either album has changed since."""
        tracks = {album["folder"]: album["tracks"] for album in albums}
        return self.duplicates and [row for row in self.duplicates if all(
            tracks.get(album["folder"]) == album["tracks"] for album in (row, row["kept"]))]

    def find_duplicates(self, options: list[str]) -> None:
        def found(record: dict) -> None:
            if record["outcome"] == "ok":
                self.duplicates, self.duplicate_options = record["data"]["albums"], options
        self.run_commands("dedupe", ["dedupe", self.named, "--dry-run", *options], found=found)

    def keep_result(self, tool: str, **more):
        """For `run_commands`: keep the result for the page of the tool. One that failed or was stopped is not complete."""
        def found(record: dict) -> None:
            if record["outcome"] in ("ok", "problems"):
                data = record["data"]
                for song in (song for one in ([data] if tool == "concert" else data.get("playlists", ())) for song in one["missing"]):
                    song["search"] = qobuz_search_url(song["artist"], song["title"])
                self.results = self.results | {tool: data | more | {"when": time.time()}}
        return found

    def forget_change(self, path: str) -> None:
        """The person said that the sound of this song is fine: the last check need not name it any more."""
        if last := self.results.get("check"):
            self.results = self.results | {"check": last | {"warnings": [
                one for one in last["warnings"] if one["kind"] != FOREIGN or str(self.library / one["path"]) != path]}}

    def keep_import(self, record: dict) -> None:
        """For `run_commands`: what an import did, for the list of the past ones."""
        data, failed = record["data"], record["outcome"] in ("problems", "failed")
        if data["dry_run"] or not (data["added"] or failed or record["outcome"] == "ok"):
            return
        self.imported = [{"when": time.time(), "added": album_names(data["added"]), "failed": failed, "log": "", "here": True, "videos": len(data["videos"]),
                          "waiting": [one["folder"] for one in data["skipped"] if one["reason"] != "downloading"]}, *self.imported][:auto.RUNS]

    def discography(self, artist: dict, fresh: bool) -> dict:
        artist = {"id": str(artist["id"]), "name": str(artist["name"]), "details": [str(value) for value in artist["details"]]}
        name = artist["name"]
        groups = discography.albums_by(artist["id"], fresh)
        discography.remember_artist(artist)
        have = discography.marks(groups, name, discography.owned(self.library, self.library_db, self.sources))
        library = self.open_library()
        qualities = {album.mb_releasegroupid: quality_text(list(album.items())) for album in library.albums()} if library else {}
        return {"groups": [group | {"mark": have.get(group["id"], ""), "quality": qualities.get(group["id"], "")} for group in groups],
                "time": discography.albums_time(artist["id"])}

    def discover(self) -> dict:
        """What is known about new releases and artists that fit. Asks nobody."""
        known = discover.read(self.library_db)
        return {"looked": known.get("last"), "releases": discover.releases(self.library, self.library_db, self.sources),
                "asked": bool(discover.similar(discover.artists(self.library, self.library_db))),
                "artists": discover.suggestions(self.library, self.library_db), "saved": discover.hidden(self.library_db, "saved"),
                "hidden": [one for kind in ("release", "artist") for one in discover.hidden(self.library_db, kind)]}

    def look_for_new(self) -> None:
        """Once a day, and not while a task runs."""
        try:
            if not self.job.running and discover.due(self.library_db):
                call("new", self.named, "--notify")
        except Exception as exc:  # MusicBrainz may be off for a while.
            print(f"new releases: {type(exc).__name__}: {exc}", file=sys.stderr)

    def keep_queue(self) -> None:
        """Continue the imports and downloads that ran or waited when the last server stopped, and save the queue from now on.
        Only the first server of a library does so: two would search for everything twice."""
        path = inbox.queue_path(self.library_db)
        lock = path.with_suffix(".lock").open("w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.job.queue_file = None
            return lock.close()
        self.queue_lock = lock  # Held until this process exits, or the library changes.
        try:
            requests = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            requests = []
        stuck = []
        for request in requests:
            try:
                request = {name: value for name, value in request.items() if name != "error"}
                if refused := self.queue([request]):
                    stuck.append(request | {"error": refused[0]["error"]})
            except AttributeError:  # Not a request at all.
                print(f"Not continued: {request}", file=sys.stderr)
        with self.job.lock:  # Only now: until all are in, the file keeps them.
            self.job.queue_file, self.job.stuck = path, stuck
            self.job.save_queue()

    def watch_downloads(self) -> None:
        """Look for new releases, and repair the downloaded albums, while the page's server runs."""
        while True:
            time.sleep(REPAIR_CHECK)
            if not self.library:
                continue
            self.look_for_new()
            try:
                record = discography.read_record(self.library_db)
                again = bool(discography.look_again(self.library_db))
                if self.job.running or not user_setting("slskd_key") or not again and all(a[-1].get("settled") for a in record.values()):
                    continue
                with discography.locked(self.library_db, wait=False):  # The record may change until then.
                    downloads = discography.Downloads(self.library, self.library_db, self.sources)
                    due = downloads.to_repair(downloads.slskd.transfers())
                    downloads.save()  # Which ones are complete.
                if due or again:
                    self.run_commands(REPAIR, ["download", "--repair", self.named])
            except Exception as exc:  # slskd may be off for a while. This thread must go on.
                print(f"repair: {type(exc).__name__}: {exc}", file=sys.stderr)

    def library_folder(self, folder: str) -> str:
        library = self.open_library()
        if library is None or not any(str(item.filepath.parent) == folder for item in library.items()):
            raise ValueError("not an album of the library")
        return folder

    def left(self, have: list[strays.Album]) -> list[dict] | None:
        """The albums of the old library that this one lacks; None without an old library."""
        if not self.old:
            return None
        keys = {album.key for album in have}
        old_db = organizer_library_db(self.old)
        old = self.kept("old", (old_db,), lambda: strays.library_albums(old_db, self.old))
        return sorted(({"artist": a.artist, "album": a.name, "tracks": len(a.tracks), "done": a.key in keys,
                        "search": qobuz_search_url(a.artist, a.name)} for a in old),
                      key=lambda a: (a["artist"].casefold(), a["album"].casefold()))

    def run_commands(self, title: str, *commands: list[str], request: dict | None = None,
                     folders: list[str] | None = None, found=None) -> None:
        """Run groovedex commands one after the other as the job of the page. `request`: see Job.start.
        `folders`: the albums to import, whose progress the page shows. `found` gets the record of each result: its outcome says whether it is complete."""
        def work(job: Job) -> bool:
            with job.lock:
                job.steps, job.after = dict.fromkeys(folders or [], ""), ""
            try:
                # All of them run: one that failed says nothing about the next one.
                return any([run(job, command) for command in commands])
            finally:
                with job.lock:
                    job.steps, job.after = {}, ""

        def run(job: Job, command: list[str]) -> bool:
            """Whether it failed."""
            if job.stopping:
                return True
            # A session of its own: stop() can then interrupt beets and ffmpeg with it.
            job.process = subprocess.Popen(
                [*GROOVEDEX, *command, "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, errors="replace", start_new_session=True, env=os.environ | ENVIRONMENT)
            if job.stopping:  # Since the look above.
                job.interrupt(job.process)
            said = [""]

            def log(process: subprocess.Popen) -> None:
                for line in process.stderr:
                    job.say(line.rstrip())
                    said[0] = line.strip() or said[0]
            reader = threading.Thread(target=log, args=(job.process,))
            reader.start()
            outcome = None
            for line in job.process.stdout:
                if record := records.read(line):
                    job.take(record)
                    outcome = record.get("outcome")
                    if outcome and found:
                        found(record)
            reader.join()
            code = job.process.wait()
            if outcome is None and not job.stopping:  # Refused, with the reason as its last words. Or killed.
                job.reason = said[0].removeprefix("groovedex: ") if code == 2 else "The task ended before it was done"
            return outcome != "ok"
        self.job.start(title, work, request)

    def check_folders(self, folders: list[str]) -> list[str]:
        if not folders or not set(folders) <= {str(folder) for folder in inbox.source_folders(self.sources, self.library_db)}:
            raise ValueError("not a folder of the sources")
        return folders

    def start_import(self, body: dict) -> None:
        typed = Path(str(body.get("path") or "").strip()).expanduser()
        path = body.get("path") and there(str(body["path"]), file=typed.is_file()).resolve()
        if path:  # Any folder, zip or song that the person typed. It is checked again when it comes from the queue.
            check_paths(self.library, [path], None)
            if not (folders := [str(folder) for folder in albums_of([path])]):
                raise ValueError(f"no music in {path}")
            body = body | {"path": str(path), "folders": folders}
        else:
            folders = self.check_folders([str(folder) for folder in body["folders"]])
        options = flags(body, IMPORT_FLAGS) + ["--auto"]
        if jobs := body.get("lyrics-jobs"):
            options.append(f"--jobs={int(jobs)}")
        release = str(body.get("release") or "")
        sources = [source for source in self.sources if any(Path(folder).is_relative_to(source) for folder in folders)]
        inside = [folder for folder in folders if any(Path(folder).is_relative_to(source) for source in sources)]
        commands = [[str(path), self.named, *options]] if path else []
        if inside and not path:
            # Together: a song in one source may complete an album in another.
            commands.append([str(sources[0]), self.named, *(f"--also={source}" for source in sources[1:]),
                             *options, *(f"--only={folder}" for folder in inside)])
        # Skipped folders from elsewhere: each one is its own source.
        commands += [[folder, self.named, *options] for folder in folders if folder not in inside and not path]
        if release:  # For the album itself; the songs that join it follow.
            commands.sort(key=lambda command: not (command[0] == folders[0] or f"--only={folders[0]}" in command))
            commands[0].append(f"--release={release}")
        self.run_commands("Import", *(["import", *command] for command in commands), folders=folders,
                          request=body | {"tool": "import"}, found=self.keep_import)

    def queue(self, requests: list[dict]) -> list[dict]:
        """Ask for several imports and downloads. Returns the refused ones, each with the reason."""
        refused = []
        for request in requests:
            try:
                if request["tool"] not in QUEUED:
                    raise ValueError("this cannot wait in the queue")
                self.start_tool(request)
            except (Busy, ValueError) as exc:
                refused.append({"request": request, "error": str(exc)})
            except (KeyError, TypeError):
                refused.append({"request": request, "error": "groovedex does not understand this request"})
        return refused

    def start_tool(self, body: dict) -> None:
        """One of the other commands, with the options of its form."""
        tool = body["tool"]
        if tool == "import":
            return self.start_import(body)
        allowed_flags, choices = TOOLS[tool]
        options = flags(body, allowed_flags)
        for name, values in choices.items():
            if value := body.get(name):
                if value not in values:
                    raise ValueError(f"{name}: {value}")
                options.append(f"--{name}={value}")
        if tool == "dedupe":
            if "folders" not in body:
                return self.find_duplicates(options)
            folders = [str(folder) for folder in body["folders"]]
            rows = {row["folder"]: row for row in self.duplicates_now(self.read()[1][0]) or []}
            if not folders or not set(folders) <= set(rows):
                raise ValueError("the library has changed: look for duplicate albums again")
            # A tick at an album with a reason against it is the person's word, but not for the others.
            against = [folder for folder in folders if rows[folder]["reasons"]]
            command = ["dedupe", self.named, "--yes", *self.duplicate_options]
            return self.run_commands("remove", *([*command, *force, *(f"--only={folder}" for folder in some)] for force, some in (
                ([], [folder for folder in folders if folder not in against]), (["--force"], against)) if some))
        if tool == "lyrics" and body.get("lyrics-jobs"):
            options.append(f"--jobs={int(body['lyrics-jobs'])}")
        if tool == "tags" and body.get("folder"):
            options.append(self.library_folder(str(body["folder"])))
        if tool == "missing":
            if body.get("m3u") is True:
                options.append(f"--output={self.outputs / 'missing.m3u8'}")
            return self.run_commands(tool, ["download", "--list", self.named, *options])
        if tool == "edit":
            values, reset = dict(body.get("values") or {}), list(body.get("reset") or [])
            if not {*values, *reset} <= set(edit.FIELDS):
                raise ValueError("not a tag that can be changed")
            options = [f"--song={body['song']}"] if body.get("song") else []
            return self.run_commands(tool, ["album", tool, self.library_folder(str(body["folder"])), self.named, *options,
                                            *(f"--reset={name}" for name in reset), *(f"{name}={value}" for name, value in values.items())])
        if tool == "cover":
            option = f"--from={body['from']}" if body.get("from") else f"--take={int(body['take'])}"
            return self.run_commands(tool, ["album", tool, self.library_folder(str(body["folder"])), self.named, option])
        if tool == "changed":
            return self.run_commands(tool, ["tags", self.named, "--from-files", *options])
        if tool in ("remove", "rematch", "better"):
            command = ["album", tool, self.library_folder(str(body["folder"])), self.named]
            command += [f"--release={body['release']}"] if tool == "rematch" else ["--yes"] if tool == "remove" else []
            return self.run_commands(tool, command, request=body if tool == "better" else None)
        if tool == "replaced":
            folder, action = replaced_dir(self.library_db), body["action"]
            paths = [str(path) for path in body["paths"]]
            known = {str(path.relative_to(folder)) for path in (*files(folder), *covers(folder), *extras(folder))}
            if action not in ("restore", "delete") or not paths or not set(paths) <= known:
                raise ValueError("not a replaced file")
            return self.run_commands(action, [tool, self.named, "--yes", *(f"--{action}={path}" for path in paths)])
        if tool == "phone":
            if not user_setting("phone"):
                raise ValueError("choose the phone folder in Settings first")
            return self.run_commands(tool, [tool, self.named, *options, *(["--yes"] if "--push" in options else [])])  # The page has asked.
        if tool == "clear":
            return self.run_commands(tool, ["inbox", self.named, "--clear", *(options or ["--yes"])])  # The page has asked.
        if tool == "clean":
            return self.run_commands(tool, ["check", self.named, "--clean", *(options or ["--yes"])])  # The page has asked.
        if tool == "smart":
            return self.run_commands(tool, ["playlist", self.named, "--smart"])
        if tool in ("listenbrainz", "listens"):
            if not user_setting("listenbrainz_user"):
                raise ValueError("enter your ListenBrainz name in Settings first")
        if tool == "listenbrainz":
            return self.run_commands(tool, ["playlist", self.named, "--listenbrainz", *options], found=self.keep_result(tool))
        if tool == "rule":  # The space: as for "search".
            return self.run_commands(tool, ["search", self.named, f" {body['query']}", f"--save={body['name']}"])
        if tool == "mix":
            return self.run_commands(tool, ["playlist", self.named, f"--mix={int(body['minutes'])}", *(f"--{name}={value}" for name in ("rule", "name") if (value := body.get(name)))])
        if tool == "concert":
            return self.run_commands(tool, ["playlist", self.named, f"--concert={body.get('link') or ''}", *options], found=self.keep_result(tool))
        if tool == "search":  # The space: a search that begins with - is no option. "--" would hide the --json that follows.
            return self.run_commands(tool, [tool, self.named, f" {body.get('query') or ''}", "--albums", f"--output={self.outputs / ALBUM_LIST}"])
        if tool == "lacking":
            return self.run_commands(tool, ["discography", self.named, "--all", *options], found=self.keep_result(tool))
        if tool == "share":
            if body.get("where") not in SHARED:
                raise ValueError("groovedex cannot send anything there")
            return self.run_commands(tool, [tool, body["where"], self.named, "--yes"])  # The page has asked.
        if tool == "server":
            return self.run_commands(tool, [tool])
        if tool == "backup":
            if (name := body.get("restore")) and name not in self.files():
                raise ValueError("no such backup")
            backup = there(str(body["path"]), file=True) if body.get("path") else name and self.outputs / name
            return self.run_commands(tool, [tool, self.named, *([f"--restore={backup}"] if backup else [])])
        if tool == "download":
            only = [str(song) for song in body.get("songs") or []]
            if body.get("playlist") is True:
                self.want(only)
            if not set(only) <= set(discography.songs_known(self.library, self.library_db, self.items())):
                raise ValueError("neither a missing song nor a suspect track")
            if only and set(only) <= set(self.asked()):
                return None  # They are on their way already.
            from_suspects = bool(only) and set(only) <= self.suspect_ids() or body.get("suspects") is True
            asked = playlist_songs(self.library_db)
            from_playlist = bool(only) and asked.exists() and set(only) <= {song_id(song) for song in read_exportify(asked)}
            songs = ["--suspects"] if from_suspects else [f"--from={asked if from_playlist else missing_list(self.library_db)}"]  # Those that the page shows.
            return self.run_commands(tool, [tool, self.named, *songs, *(f"--only={song}" for song in only)], request=body)
        if tool == "repair":
            albums = [discography.check_id(str(group)) for group in body["albums"]]
            if not albums:
                raise ValueError("choose an album first")
            if set(albums) <= set(self.asked()):
                return None
            return self.run_commands("Download", ["download", "--repair", self.named, *(f"--only={group}" for group in albums)], request=body)
        if tool == "discography":
            chosen = [discography.check_id(str(group)) for group in body["albums"]]
            if not chosen:
                raise ValueError("choose an album first")
            if set(chosen) <= set(self.asked()):
                return None
            return self.run_commands("Download", [tool, discography.check_id(str(body["artist"])), self.named,
                                                  *(f"--download={group}" for group in chosen)], request=body)
        if tool == "diff":
            other = there(str(body.get("other") or ""))
            return self.run_commands("diff", ["diff", str(other), self.named], found=self.keep_result(tool, other=str(other)))
        if tool == "playlist":
            chosen = self.checked_playlist() if body.get("checked") is True else body
            name = csv_name(str(chosen.get("filename") or ""))
            title = playlist_title(chosen if body.get("checked") is True else body)
            if self.job.occupied():
                raise Busy
            self.outputs.mkdir(exist_ok=True)
            csv_path = self.outputs / name
            csv_path.write_text(str(chosen["content"]), encoding="utf-8")
            if title:
                options.append(f"--name={title}")
            return self.run_commands("playlist", ["playlist", str(csv_path), self.named, *options])
        self.run_commands(tool, [tool, self.named, *options], found=self.keep_result(tool) if tool == "check" else None)

    def checked_playlist(self) -> dict:
        path = playlist_checked(self.library_db)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def check_playlist(self, body: dict) -> dict:
        """Which songs of a playlist the library has. Without a new one: of the last one, which stays for that and for its downloads."""
        chosen = {"filename": csv_name(str(body["filename"])), "content": str(body["content"])} if "filename" in body else self.checked_playlist()
        if not chosen:
            return {"name": ""}
        if "name" in body:  # Kept with the playlist, for the next check and for making it.
            chosen["name"] = playlist_title(body)
        title = chosen.get("name")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / chosen["filename"]
            path.write_text(chosen["content"], encoding="utf-8")
            try:
                found = call("playlist", str(path), self.named, "--dry-run", *([f"--name={title}"] if title else []))
            except ValueError as exc:
                raise ValueError(str(exc).replace(f"{folder}/", "").replace("--name", "name")) from exc
        if body:
            write_whole(playlist_checked(self.library_db), json.dumps(chosen))
        for song in found["missing"]:
            song["search"] = qobuz_search_url(song["artist"], song["title"])
        return found | {"name": title or playlist_name(path)}

    def want(self, only: list[str]) -> None:
        """Keep these songs of the playlists that the page shows: a download may run, or be tried again, when other ones are there."""
        path, chosen = playlist_songs(self.library_db), self.checked_playlist()
        known = [as_wanted(song) for one in (*self.results.get("listenbrainz", {}).get("playlists", ()), *filter(None, [self.results.get("concert")])) for song in one["missing"] + one["found"]]
        with tempfile.TemporaryDirectory() as folder, self.read_locks["want"]:
            if chosen:
                copy = Path(folder) / "checked.csv"
                copy.write_text(chosen["content"], encoding="utf-8")
                known += read_exportify(copy)
            if not (songs := [song for song in known if song_id(song) in only]):
                return
            kept = soulseek.songs_of(path, self.items()) if path.exists() else []  # Without those that arrived.
            write_whole(path, missing_text(path, list({song_id(song): song for song in kept + songs}.values())))

    def matches(self, body: dict) -> dict:
        """The releases that fit the folders, for the match picker, and the song list for MusicBrainz."""
        folders = [str(folder) for folder in body["folders"]]
        if body.get("library") is True:
            folders = [self.library_folder(folder) for folder in folders]
        else:
            self.check_folders(folders)
        words = [f"--{name}={value}" for name in ("artist", "album", "release") if (value := str(body.get(name) or "").strip())]
        words += [f"--also={name}" for name in body.get("also") or () if name in ("bandcamp", "discogs")]
        self.newest = mine = object()  # The page shows only the newest search.
        if before := self.search:
            before.terminate()
        with self.matches_lock:  # MusicBrainz takes one request per second.
            if self.newest is mine:
                self.search = search = start("album", "matches", self.named, *words, *folders)
                try:
                    if self.newest is not mine:  # Since the look above.
                        search.terminate()
                    found = result_of(search)
                except ValueError:
                    if self.newest is mine:
                        raise
                finally:
                    self.search = None
            if self.newest is not mine:
                raise ValueError("a newer search took its place")
            return found

    def settings(self) -> dict:
        values = {name: user_setting(name) for name in SETTINGS if name != "source" and name not in NOT_FROM_THE_PAGE}
        values["source"] = "\n".join(map(str, user_sources()))  # One per line on the page.
        values |= {name: bool(values[name]) for name in SECRETS}  # The page never gets the secrets themselves.
        return {"path": str(CONFIG_PATH), "values": values, "auto": auto.is_on()}

    def save_settings(self, values: dict) -> None:
        automatic = values.pop("auto", None)
        values = {name: str(value).strip() for name, value in values.items()}
        if wrong := [name for name in NOT_FROM_THE_PAGE if name in values]:
            raise ValueError(f"only the terminal can change this: groovedex config {wrong[0]}=…")
        if self.job.occupied():
            raise Busy
        sources = [line.strip() for line in values.pop("source").splitlines() if line.strip()] if "source" in values else None
        if automatic is True and not (user_sources() if sources is None else sources):
            raise ValueError("automatic import needs a source folder")
        # Other programs can read the arguments of a command, so the keys go through its standard input.
        keys = [name for name in SECRETS if values.get(name)]
        words = [f"{name}={'-' if name in keys else value}" for name, value in values.items()]
        words += [f"source={source}" for source in sources or [""]] if sources is not None else []
        if words:
            before = self.settings()["values"]
            call("config", *words, text="".join(f"{values[name]}\n" for name in values if name in keys))
            if sources is not None:
                values["source"] = "\n".join(sources)
            # What the person changes here counts, also if the page was started with something else.
            self.given -= {name for name, value in values.items() if value != before[name]}
            with self.settings_lock:
                self.settings_read = last_change(CONFIG_PATH)
                self.use_settings()
        if automatic is not None and (automatic is True) != auto.is_on():
            try:
                call("auto", "--on" if automatic is True else "--off")
            except ValueError as exc:
                raise ValueError(f"the settings are saved, but not the automatic import: {exc}") from exc

    def follow_settings(self) -> None:
        """Take over what was changed in the terminal. Not while a task uses the folders."""
        with self.settings_lock:
            if (now := last_change(CONFIG_PATH)) != self.settings_read and not self.job.occupied():
                with suppress(ValueError):  # A wrong value: the page goes on with what it has, and Settings shows it.
                    self.use_settings()
                self.settings_read = now

    def use_settings(self) -> None:
        """The folders of the settings file, but for those that the page was started with."""
        library = self.library if "library" in self.given else configured_library()
        old = self.old if "old" in self.given else user_setting("old")
        if not library:
            return
        folders = check_paths(library, self.sources if "source" in self.given else user_sources(), Path(old) if old else None)
        if folders == (self.library, self.sources, self.old):
            return
        before = self.library
        self.use(*folders)
        if before != self.library and (not before or self.job.queue_file):
            self.keep_queue()

    def files(self) -> list[str]:
        return [file["name"] for file in self.files_by_time()]

    def files_by_time(self) -> list[dict]:
        """What the commands made, the newest first."""
        found = []
        for path in self.outputs.iterdir() if self.outputs.is_dir() else ():
            with suppress(OSError):  # It may be gone since.
                if path.is_file() and path.suffix != ".tmp":
                    found.append({"name": path.name, "when": path.stat().st_mtime})
        return sorted(found, key=lambda file: -file["when"])

    def cover(self, album_id: int) -> bytes | None:
        library = self.open_library()
        album = library.get_album(album_id) if library else None
        if album is None:
            return None
        art = os.fsdecode(album.artpath) if album.artpath else ""
        item = next(iter(album.items()), None)
        source = art if art and Path(art).is_file() else os.fsdecode(item.path) if item else ""
        return thumbnail(source, Path(source).stat().st_mtime) if source and Path(source).is_file() else None

    def covers(self, folder: str) -> list[dict]:
        """The covers that the sources have for an album, for "Change cover"."""
        with self.matches_lock:
            return call("album", "cover", self.library_folder(folder), self.named)["covers"]

    def candidate(self, number: int) -> bytes | None:
        """The small picture of one of them, as it was saved. Nothing is fetched."""
        file = next((cover["file"] for cover in read_found(self.library_db)["covers"] if cover["number"] == number), None)
        path = file and found_dir(self.library_db) / file
        return thumbnail(str(path), path.stat().st_mtime) if path and path.is_file() else None

    def mark(self, body: dict) -> None:
        """Stars or a heart for a song or an album, by its ID."""
        if self.job.running:  # The command would wait for it, and the page with it.
            raise Busy
        library = self.open_library()
        of = library and (library.get_item(int(body["song"])) if "song" in body else library.get_album(int(body["album"])))
        item = of if "song" in body else of and next(iter(of.items()), None)
        if not item:
            raise ValueError("not in the library")
        value = f"--rating={int(body['rating'])}" if "rating" in body else "--favorite" if body["favorite"] is True else "--no-favorite"
        call("mark", self.named, str(item.filepath if "song" in body else item.filepath.parent), value)

    def scans(self, number: int) -> list[dict]:
        """The pictures of the release of an album but for its front."""
        library = self.open_library()
        album = library.get_album(number) if library else None
        if not album or not discography.UUID.fullmatch(album.mb_albumid or ""):
            raise ValueError("this album has no release at MusicBrainz")
        return discography.scans(album.mb_albumid)

    def album_info(self, number: str) -> dict | None:
        """What the page of an album shows beside its songs."""
        library = self.open_library()
        album = library.get_album(int(number)) if library and re.fullmatch("[0-9]{1,18}", number) else None
        return facts.info(library, album) if album else None

    def found(self, text: str, make) -> dict:
        """What `make` returns for the songs that fit a search, or what is wrong with the search."""
        library = self.open_library()
        try:
            return make(query.songs(library, text) if library else [])
        except query.WrongQuery as exc:
            return {"error": str(exc), "meant": exc.meant, "wrong": exc.wrong}

    def waiting_folder(self, name: str) -> Path | None:
        """A folder or a loose song of a source, or one that an import skipped. No other one."""
        folder = Path(name).resolve()
        inside = any(folder.is_relative_to(source.resolve()) for source in self.sources)
        return folder if name and (folder.is_dir() or folder.is_file() and folder.suffix.lower() in AUDIO_EXTENSIONS) and (inside or Path(name) in (*inbox.skipped(self.library_db), *inbox.damaged(self.library_db))) else None

    def folder_songs(self, folders: list[str]) -> list[dict]:
        """The songs of folders that wait to be imported, to hear them first."""
        found = []
        for at, name in enumerate(self.check_folders(folders)):
            folder = Path(name).resolve()
            for path in audio_files(folder) if not is_zip(folder) else ():
                with suppress(OSError, UnreadableFileError):
                    tags = MediaFile(path)
                    if path.is_relative_to(folder) and not is_video(path):  # Not a link to somewhere else.
                        found.append(((at, tags.disc or 1, tags.track or 0, str(path)), {
                            "title": tags.title or path.stem, "artist": tags.artist or tags.albumartist or "", "quality": quality_text([tags]),
                            "folder": name, "file": str(path.relative_to(folder))}))
        return [song for _, song in sorted(found, key=lambda one: one[0])]

    def folder_cover(self, name: str) -> bytes | str | None:
        """The cover of a folder that waits to be imported, or the address of the one that its download shows."""
        if not (folder := self.waiting_folder(name)):
            return None
        paths = sorted(path for path in folder.iterdir() if path.is_file()) if folder.is_dir() else [folder]
        pictures = [path for path in paths if path.suffix.lower() in (".jpg", ".jpeg", ".png")]
        named = [path for path in pictures if path.stem.lower() in ("cover", "folder", "front")]
        songs = sorted(path for path in audio_files(folder) if path.is_relative_to(folder))  # Also in disc folders.
        for path in [*named, *songs[:1]]:
            with suppress(OSError, MutagenError):  # A broken file: the next one may do.
                if data := thumbnail(str(path), path.stat().st_mtime):
                    return data
        group = discography.downloads_of([strays.known_folder(folder)], self.library_db).get(folder, "")
        if re.fullmatch("[0-9a-f-]{36}", group):
            return f"https://coverartarchive.org/release-group/{group}/front-250"
        for path in pictures:
            with suppress(OSError):
                width, height = image_size(path.read_bytes()) or (0, 1)
                if 0.8 < width / height < 1.25:  # Uploaders add spectrograms and scans of the back.
                    return thumbnail(str(path), path.stat().st_mtime)
        return None

    def audio_file(self, query: dict[str, str]) -> Path | None:
        """The song that the page asks for: by its number in the library, a replaced file by its name, or one of a folder that waits."""
        if "folder" in query:
            folder = self.waiting_folder(query["folder"])
            path = folder and (folder / query.get("file", "")).resolve()
            return path if path and path.is_relative_to(folder) and path.suffix.lower() in AUDIO_EXTENSIONS and path.is_file() else None
        if "replaced" in query:
            folder = replaced_dir(self.library_db)
            return next((path for path in audio_files(folder) if str(path.relative_to(folder)) == query["replaced"]), None)
        library = self.open_library()
        if library is None or not re.fullmatch("[0-9]{1,18}", query.get("id", "")) or not (item := library.get_item(int(query["id"]))):
            return None
        return item.filepath if item.filepath.is_relative_to(self.library) else None  # Outside: an import was cut off.

    def lyrics(self, query: dict[str, str]) -> list[dict] | None:
        """The lyrics in the song that the page asks for, as for its sound."""
        if not (path := self.audio_file(query)) or not path.is_file():
            return None
        try:
            return timed_lines(read_text(MutagenFile(path), path))
        except (OSError, MutagenError):  # Not a song that can be read.
            return []

    def spectrogram(self, path: str) -> bytes | None:
        # Only tracks groovedex has analyzed: the page cannot make ffmpeg read any other file.
        if path not in Verdicts(self.verdicts_record).entries:
            return None
        try:
            start = start_of(MutagenFile(path).info)  # The part that was analyzed.
        except (OSError, MutagenError, AttributeError):  # Gone, or no longer a song.
            return None
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-t", str(SECONDS), "-i", path, "-lavfi",
             "showspectrumpic=s=1420x560:mode=combined:scale=log:legend=0", "-frames:v", "1", "-f", "image2pipe",
             "-c:v", "png", "-"], capture_output=True)
        return result.stdout if result.returncode == 0 and result.stdout else None


def last_change(path: Path) -> tuple[int, int]:
    try:
        return path.stat().st_mtime_ns, path.stat().st_size
    except FileNotFoundError:
        return 0, 0


@lru_cache(maxsize=2000)
def thumbnail(path: str, mtime: float) -> bytes | None:  # mtime: a new cover is read again.
    data = Path(path).read_bytes() if path.lower().endswith((".jpg", ".jpeg", ".png")) else embedded_cover(MutagenFile(path))
    if not data:
        return None
    with Image.open(io.BytesIO(data)) as image:
        image = image.convert("RGB")
        image.thumbnail((360, 360))
        output = io.BytesIO()
        image.save(output, "JPEG", quality=85)
    return output.getvalue()


def handler(site: Site, port: int) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def allowed(self) -> bool:
            """Only this page: a website open in the same browser must not reach the server, neither
            under a name of its own that points here (Host) nor by a plain form post (the header)."""
            local = self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")
            # Every browser says where a request comes from. "none": the person typed the address. No header: a script on this computer.
            local &= self.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none")
            return local and (self.command == "GET" or self.headers.get("X-Groovedex") == "1")

        def refused(self) -> bool:
            """Whether this request got its answer already: it is not from this page, or there is no library yet."""
            if not self.allowed():
                self.json({"error": "forbidden"}, 403)
            elif not site.library and urllib.parse.urlsplit(self.path).path not in SETUP:
                self.json({"error": "Set the library folder first."}, 409)
            else:
                return False
            return True

        def headers_of(self, status: int, length: int, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(length))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", POLICY)
            self.send_header("X-Frame-Options", "DENY")  # Another website could lay its own page over the buttons.
            self.send_header("Cache-Control", "private, max-age=300" if kind.startswith(("image/", "font/")) else "no-store")

        def answer(self, status: int, body: bytes, kind: str) -> None:
            self.headers_of(status, len(body), kind)
            try:
                self.end_headers()
                self.wfile.write(body)
            except ConnectionError:
                pass  # The page was closed or reloaded.

        def audio(self, path: Path) -> None:
            """The file as it is, or the part of it that the browser asks for when the person goes to another position."""
            with path.open("rb") as file:
                size = os.fstat(file.fileno()).st_size
                asked = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", self.headers.get("Range") or "")
                first, last = asked.groups() if asked else ("", "")
                begin = int(first) if first else size - int(last) if last else 0
                end = min(int(last) + 1, size) if first and last else size
                part = bool(first or last) and not (first and last and int(last) < int(first))
                if part and begin >= size:
                    self.headers_of(416, 0, "text/plain")
                    self.send_header("Content-Range", f"bytes */{size}")
                    return self.end_headers()
                begin, end = (max(begin, 0), end) if part else (0, size)
                self.headers_of(206 if part else 200, end - begin, AUDIO_KINDS.get(path.suffix.lower(), "application/octet-stream"))
                self.send_header("Accept-Ranges", "bytes")
                if part:
                    self.send_header("Content-Range", f"bytes {begin}-{end - 1}/{size}")
                try:
                    self.end_headers()
                    file.seek(begin)
                    while begin < end and (block := file.read(min(AUDIO_BLOCK, end - begin))):
                        self.wfile.write(block)
                        begin += len(block)
                except OSError:  # The song was stopped, or its drive is gone. An error text would be among the sound.
                    self.close_connection = True

        def json(self, value, status: int = 200) -> None:
            self.answer(status, json.dumps(value).encode(), "application/json")

        def do_GET(self) -> None:
            if self.refused():
                return None
            url = urllib.parse.urlsplit(self.path)
            query = dict(urllib.parse.parse_qsl(url.query))
            try:
                if url.path in PAGE_FILES:
                    name, kind = PAGE_FILES[url.path]
                    return self.answer(200, (PAGE / name).read_bytes(), kind)
                if url.path == "/api/state":
                    return self.json(site.state(int(query.get("number", -1)), int(query.get("known", 0))))
                if url.path == "/file" and query.get("name") in site.files():
                    return self.answer(200, (site.outputs / query["name"]).read_bytes(), "application/octet-stream")
                if url.path == "/api/auto-log" and query.get("id") in {run["log"] for run in auto.read_runs(site.library_db)} - {""}:
                    return self.json(auto.log(query["id"]))
                if url.path == "/api/recent":
                    return self.json(discography.recent_artists())
                if url.path == "/api/discover":
                    return self.json(site.discover())
                if url.path == "/api/album" and (found := site.album_info(query.get("id", ""))):
                    return self.json(found)
                if url.path == "/api/search":
                    return self.json(site.found(query.get("q", ""), lambda songs: {
                        "songs": [song.id for song in songs], "albums": list(dict.fromkeys(song.album_id for song in songs))}))
                if url.path == "/api/stats":
                    return self.json(site.found(query.get("q", ""), facts.stats))
                if url.path == "/api/imported":
                    return self.json([str(folder) for folder in inbox.imported(site.library_db, site.sources)])
                if url.path == "/api/downloads":
                    try:
                        return self.json(site.downloads())
                    except soulseek.SlskdError as exc:
                        return self.json({"error": str(exc)}, 502)
                if url.path == "/api/job":
                    return self.json(site.job_state(int(query.get("number", -1)), int(query.get("known", 0))))
                if url.path == "/api/lyrics" and (lines := site.lyrics(query)) is not None:
                    return self.json({"lines": lines})
                if url.path == "/audio" and (path := site.audio_file(query)):
                    with suppress(FileNotFoundError, PermissionError):
                        return self.audio(path)
                image = None
                if url.path == "/cover" and query.get("id", "").isdecimal():
                    image, kind = site.cover(int(query["id"])), "image/jpeg"
                elif url.path == "/cover" and query.get("candidate", "").isdecimal():
                    image, kind = site.candidate(int(query["candidate"])), "image/jpeg"
                elif url.path == "/cover" and query.get("folder"):
                    image, kind = site.folder_cover(query["folder"]), "image/jpeg"
                elif url.path == "/spectrum":
                    image, kind = site.spectrogram(query.get("path", "")), "image/png"
                if isinstance(image, str):
                    self.headers_of(302, 0, "text/plain")
                    self.send_header("Location", image)
                    return self.end_headers()
                return self.answer(200, image, kind) if image else self.json({"error": "not found"}, 404)
            except Exception as exc:  # Shown on the page; the server goes on.
                print(f"{self.path}: {type(exc).__name__}: {exc}", file=sys.stderr)
                self.json({"error": f"{type(exc).__name__}: {exc}"}, 500)

        def do_POST(self) -> None:
            if self.refused():
                return None
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= MAX_BODY:
                    self.close_connection = True
                    return self.json({"error": "That is too large."}, 413)
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("not a request of the page")
                if self.path == "/api/analyze":
                    site.run_commands("Audio analysis", ["check", site.named, "--new-audio"])
                elif self.path == "/api/run":
                    site.start_tool(body)
                elif self.path == "/api/queue":
                    return self.json({"refused": site.queue(list(body["requests"]))})
                elif self.path == "/api/stop":
                    site.job.stop_now() if body.get("now") is True else site.job.stop(body.get("request"))
                elif self.path == "/api/matches":
                    return self.json(site.matches(body))
                elif self.path == "/api/covers":
                    return self.json(site.covers(str(body["folder"])))
                elif self.path == "/api/mark":
                    site.mark(body)
                elif self.path == "/api/open":
                    others.open_album(site.library, site.library_db, int(body["album"]))
                elif self.path == "/api/translate":
                    if (lines := site.lyrics({name: str(value) for name, value in body.items()})) is None:
                        raise ValueError("this song is not there")
                    return self.json({"lines": others.translate(["".join(text for _, text in line["parts"]) for line in lines])})
                elif self.path == "/api/scans":
                    return self.json({"scans": site.scans(int(body["album"]))})
                elif self.path == "/api/artists":
                    return self.json(discography.find_artists(str(body["name"])))
                elif self.path == "/api/discography":
                    return self.json(site.discography(body["artist"], body.get("fresh") is True))
                elif self.path == "/api/new":
                    call("new", site.named)
                elif self.path == "/api/suggest":
                    call("discover", site.named)
                elif self.path == "/api/hide-music":
                    command, hide, show = {"release": ("new", "hide", "show"), "artist": ("discover", "hide", "show"), "saved": ("discover", "save", "unsave")}[body["kind"]]
                    call(command, site.named, f"--{hide if body['hide'] is True else show}={body['id']}")
                elif self.path == "/api/playlist":
                    return self.json(site.check_playlist(body))
                elif self.path == "/api/songs":
                    return self.json({"songs": site.folder_songs(list(map(str, body["folders"])))})
                elif self.path == "/api/listen":
                    return self.json({"songs": discover.listen(str(body["artist"]))})
                elif self.path == "/api/picture":
                    if body.get("library") is True and user_setting("artist_pictures") != "yes":  # Else nobody has asked for it.
                        raise ValueError("the pictures of artists are off in Settings")
                    return self.json(discography.picture(str(body["artist"])))
                elif self.path == "/api/editions":
                    return self.json([edition._asdict() for edition in discography.editions(str(body["album"]))])
                elif self.path == "/api/settings":
                    site.save_settings(dict(body))
                elif self.path == "/api/slskd":
                    # Empty: the usual address, as it would be saved, and the key that is saved.
                    url = str(body["url"]).strip() or soulseek.DEFAULT_URL
                    checked({"slskd_url": url}, read_settings())
                    return self.json({"problem": setup.slskd_problem(url, str(body["key"]).strip())})
                elif self.path == "/api/no-hires":
                    call("hi-res", site.named, f"--{'hide' if body['recorded'] is True else 'show'}={body['name']}")
                elif self.path == "/api/hide-download":
                    call("download", site.named, f"--{'show' if body.get('hide') is False else 'hide'}={body['id']}")
                elif self.path == "/api/hide-folders":
                    site.call_inbox("hide" if body["hide"] is True else "show", [str(folder) for folder in body["folders"]])
                elif self.path == "/api/trash":
                    site.trash([str(folder) for folder in body["folders"]])
                elif self.path == "/api/ok":
                    call("check", site.named, f"--{'fine' if body['ok'] is True else 'not-fine'}={body['path']}")
                    if body["ok"] is True:
                        site.forget_change(str(body["path"]))
                else:
                    return self.json({"error": "not found"}, 404)
                self.json({"ok": True})
            except Busy as exc:
                self.json({"error": str(exc)}, 409)
            except (ValueError, KeyError, TypeError) as exc:
                self.json({"error": str(exc)}, 400)
            except Exception as exc:  # Shown on the page; the server goes on.
                print(f"{self.path}: {type(exc).__name__}: {exc}", file=sys.stderr)
                self.json({"error": f"{type(exc).__name__}: {exc}"}, 500)

        def log_message(self, *args) -> None:
            pass
    return Handler


def shown_at(port: int) -> str | None:
    """The library of the page that runs at this port, "" if it has none yet. None if there is another program."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", "/api/state")
        return json.loads(connection.getresponse().read())["library"]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return None
    finally:
        connection.close()


def run(library: Path | None, sources: list[Path], old: Path | None, port: int, open_browser: bool, given: tuple[str, ...] = ()) -> int:
    """Start the page. If it runs already, open that one, unless the person named folders: it may have others."""
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise Failed(f"cannot use port {port}: {exc}. Choose another one with `groovedex ui --port N`.") from exc
        shown = shown_at(port)
        if shown == str(library or "") and not given:
            print(f"The page runs already: http://127.0.0.1:{port}/")
            if open_browser:
                webbrowser.open(f"http://127.0.0.1:{port}/")
            return 0
        what = "Another program runs" if shown is None else f"The page of {shown} runs" if shown else "A page without a library runs"
        raise Failed(f"{what} on port {port}. Stop it, or choose another port with `groovedex ui --port N`.") from exc
    site = Site(library, sources, old, given)
    server.daemon_threads = True
    port = server.server_address[1]
    server.RequestHandlerClass = handler(site, port)
    url = f"http://127.0.0.1:{port}/"
    print(f"Library: {library or '(none: set it on the page)'}\nSource:  {', '.join(map(str, sources)) or '(none: set it under Settings)'}\n"
          f"Open {url} (only this computer can). Press Ctrl+C to stop.", flush=True)
    if library:
        site.keep_queue()
    threading.Thread(target=site.watch_downloads, daemon=True).start()
    def stop(*_) -> None:
        raise KeyboardInterrupt
    for name in ("SIGTERM", "SIGHUP"):  # Closing the terminal or shutting down, like Ctrl+C.
        signal.signal(getattr(signal, name), stop)
    try:
        if open_browser:
            webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        site.job.close()
        if site.job.running:
            print("\nWaiting for the running task to stop...", flush=True)
            site.job.thread.join()
    finally:
        server.server_close()
    return 0
