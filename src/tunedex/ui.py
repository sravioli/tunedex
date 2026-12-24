"""`tunedex ui`: a local web page to follow and run the building of a library."""

from __future__ import annotations

import fcntl
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import replace
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from beets import config
from beets.library import Library
from mutagen import File as MutagenFile
from mutagen import MutagenError
from PIL import Image
from send2trash import send2trash

from . import auto, dedupe, discography, fingerprint, records, soulseek, strays
from .backup import output_dir
from .check import embedded_cover
from .config import (
    CONFIG_PATH,
    SECRETS,
    SETTINGS,
    make_config,
    organizer_library_db,
    save_user_settings,
    user_setting,
    user_sources,
    verdicts_path,
    write_whole,
)
from .dedupe import quality_text
from .hires import forget_no_hires, qobuz_search_url, record_no_hires, recorded_no_hires
from .importer import pending_albums, skipped_albums
from .playlist import search_words, song_id
from .replaced import Tracks, files, original_path, read_record, replaced_dir
from .scan import AUDIO_EXTENSIONS, albums_of, audio_files, check_paths, still_downloading
from .spectrum import Verdicts
from .text import VERSIONS

PAGE = Path(__file__).with_name("page")
PAGE_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/page.css": ("page.css", "text/css; charset=utf-8"),
    "/page.js": ("page.js", "text/javascript; charset=utf-8"),
    "/basecoat.css": ("vendor/basecoat.css", "text/css; charset=utf-8"),
    "/geist.woff2": ("vendor/geist.woff2", "font/woff2"),
    "/geist-mono.woff2": ("vendor/geist-mono.woff2", "font/woff2"),
}
TUNEDEX = [sys.executable, "-c", "from tunedex.cli import main; raise SystemExit(main())"]
LOG_LINES = 2000
MAX_BODY = 32 * 1024 * 1024  # A playlist CSV is the largest.

# What the forms of the page may pass on: per command, its flags and its options with fixed values.
IMPORT_FLAGS = ("dry-run", "force", "fingerprint", "partial", "move", "no-lyrics", "no-check", "as-is")
TOOLS = {
    "check": (("fast",), {}),
    "missing": (("live", "no-fingerprint"), {"keep": VERSIONS}),
    "dedupe": (("force", "no-fingerprint"), {"keep": VERSIONS, "prefer": dedupe.PREFERENCES}),
    "lyrics": (("force",), {}),
    "diff": ((), {}),
    "playlist": (("yes",), {}),
    "remove": ((), {}),
    "rematch": ((), {}),
    "replaced": ((), {}),
    "backup": ((), {}),
    "download": ((), {}),
    "discography": ((), {}),
    "better": ((), {}),
    "repair": ((), {}),
}


QUEUED = ("import", "download", "discography", "better", "repair")  # These wait for their turn.


def flags(body: dict, allowed: tuple[str, ...]) -> list[str]:
    return [f"--{name}" for name in allowed if body.get(name) is True]


REPAIR_CHECK = 5 * 60  # Seconds.
REPAIR = "Repair"  # The title of the task that tunedex starts by itself.


class Busy(Exception):
    """Another job is running."""

    def __str__(self) -> str:
        return "Another task is running. Wait until it has finished."


def core(request: dict | None) -> dict | None:
    """A request without what the page only shows: two of the same thing may differ in it."""
    return request and {name: value for name, value in request.items() if name not in ("title", "art")}


def goes_first(request: dict | None) -> bool:
    """Whether a task passes the waiting downloads: their searches can take hours."""
    return request is None or request.get("tool") == "import"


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
        self.queue_file: Path | None = None  # Keeps what runs or waits, for the next start.
        self.closed = False  # The server stops.
        self.number = 0  # Of the log: the page asks for the new lines of the one it has.
        self.dropped = 0  # How many of its first lines are gone.

    def start(self, title: str, work, request: dict | None = None) -> None:
        """Run `work`. If another task is running: Busy, or with a `request`, run it after that one.
        The repair that tunedex starts by itself gives way: it goes on later."""
        with self.lock:
            if self.closed:
                raise Busy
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
                    self.lines.append(f"{type(exc).__name__}: {exc}")
                    failed = True
                self.failed |= failed and not self.stopping  # Stopped by the person: not a problem.
                with self.lock:
                    work = self.request = self.process = None
                    if self.waiting:
                        self.title, work, self.request = self.waiting.pop(0)
                        self.stopping = False  # Only the one before was stopped.
                        self.done = self.total = 0
                        self.lines.append("")
                        if (extra := len(self.lines) - LOG_LINES) > 0:  # A long queue would keep them all.
                            del self.lines[:extra]
                            self.dropped += extra
                    else:
                        self.running = False
                    self.save_queue()
        self.thread = threading.Thread(target=run, args=(work,))
        self.thread.start()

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
                write_whole(self.queue_file, json.dumps(requests))
            except OSError as exc:  # The disk may be full: the downloads go on all the same.
                print(f"The queue is not saved: {exc}", file=sys.stderr)

    def close(self) -> None:
        """Stop because the server stops: the saved queue stays for the next start."""
        with self.lock:
            self.queue_file, self.closed = None, True
        self.stop()

    def stop(self, request: dict | None = None) -> None:
        """Interrupt the task as Ctrl+C does: beets finishes the file it is writing. What waits is dropped.
        With a `request`, only that download: the others go on."""
        with self.lock:
            if request is not None and core(request) != core(self.request):
                self.waiting = [waiting for waiting in self.waiting if core(waiting[2]) != core(request)]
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
                "request": self.request, "waiting": [request for _, _, request in self.waiting if request]}


class Site:
    def __init__(self, library: Path, sources: list[Path], old: Path | None) -> None:
        self.verdicts_lock, self.matches_lock, self.no_hires_lock = threading.Lock(), threading.Lock(), threading.Lock()
        self.read_lock, self.last_read = threading.Lock(), (None, None)
        self.search: subprocess.Popen | None = None  # The match search that runs.
        self.job = Job()
        config.resolve()  # beets reads its settings on first use, which is not safe in two requests at once.
        self.use(library, sources, old)

    def use(self, library: Path, sources: list[Path], old: Path | None) -> None:
        self.library, self.sources, self.old = library, sources, old
        self.duplicates: list[dict] | None = None  # What the last search for duplicate albums found.
        self.library_db = organizer_library_db(library)
        self.verdicts_record = verdicts_path(self.library_db)
        # The lists of missing tracks and the playlists' CSVs, to download from the page.
        self.outputs = output_dir(self.library_db)

    def open_library(self) -> Library | None:
        return Library(str(self.library_db), directory=str(self.library)) if self.library_db.exists() else None

    def read(self) -> tuple[list[strays.Album], list, tuple[list[dict], list[dict], int]]:
        """The library as `strays.library_albums`, as items and as `albums`. Read again only after a change."""
        with self.read_lock:
            stamps = [(path.stat().st_mtime_ns, path.stat().st_size) if path.exists() else (0, 0)
                      for path in (self.library_db, self.verdicts_record)]
            key = (self.library, *stamps)
            if self.last_read[0] == key:
                return self.last_read[1]
            library, have = self.open_library(), strays.library_albums(self.library_db, self.library)
            found = have, list(library.items()) if library else [], self.albums({album.id: album for album in have})
            # Changed a moment ago: another change may get the same time.
            if time.time_ns() - max(changed for changed, _ in stamps) > 10**9:
                self.last_read = key, found
            return found

    def state(self, number: int = -1, known: int = 0) -> dict:
        """`number`, `known`: see `Job.state`."""
        have, _, (albums, suspects, unchecked) = self.read()
        settings = self.settings()
        # The timer imports into the library of the settings; the page may show another one.
        automatic = settings["auto"] and Path(user_setting("library")).expanduser().resolve() == self.library.resolve()
        return {
            "library": str(self.library), "sources": [{"path": str(source), "found": source.is_dir()} for source in self.sources],
            "old": str(self.old or ""),
            "albums": albums, "suspects": suspects, "unchecked": unchecked,
            "files": self.files_by_time(),
            "waiting": self.waiting(have, automatic), "looking": self.looking(), "hidden": [{"folder": str(folder), "name": folder.name} for folder in self.hidden_folders() if folder.is_dir()], "left": self.left(have), "job": self.job.state(number, known),
            "replaced": self.replaced(), "wanted": self.wanted(),
            "noHires": recorded_no_hires(), "duplicates": self.duplicates_now(albums), "settings": settings,
            "automatic": {"last": auto.last_look()} if automatic else None, "imports": auto.read_runs(self.library_db),
        }

    def albums(self, by_id: dict[int, strays.Album]) -> tuple[list[dict], list[dict], int]:
        library = self.open_library()
        if library is None:
            return [], [], 0
        entries = Verdicts(self.verdicts_record).entries
        albums, suspects, unchecked = [], [], 0
        for album in library.albums():
            items = list(album.items())
            fakes, songs = 0, []
            for item in items:
                path = os.fsdecode(item.path)
                entry = entries.get(path)
                unchecked += entry is None
                songs.append({"disc": item.disc or 1, "number": item.track or 0, "title": item.title, "seconds": item.length or 0,
                              "artist": item.artist if item.artist != album.albumartist else "", "quality": quality_text([item]),
                              "notes": entry["notes"] if entry and not entry["ok"] else []})
                if entry and entry["notes"]:
                    fakes += not entry["ok"]
                    suspects.append({"path": path, "album_id": album.id, "id": song_id(soulseek.suspect_song(item)), "title": item.title, "artist": album.albumartist, "album": album.album,
                                     "quality": quality_text([item]), "notes": entry["notes"], "ok": entry["ok"],
                                     "search": qobuz_search_url(album.albumartist, item.title)})
            known = by_id.get(album.id)
            albums.append({
                "id": album.id, "folder": str(items[0].filepath.parent) if items else "",
                "release": album.mb_albumid or "", "artistId": album.mb_albumartistid or "", "artist": album.albumartist, "album": album.album,
                "year": album.original_year or album.year or 0, "tracks": len(items), "quality": quality_text(items),
                "vinyl": any(item.get("vinyl") for item in items),
                "holes": hole_names(known) if known else [], "fakes": fakes,
                "bits": max((item.bitdepth or 0 for item in items), default=0),
                "songs": sorted(songs, key=lambda song: (song["disc"], song["number"])), "genres": list(album.genres or []),
                "added": album.added or 0, "edition": {name: value for name, value in (
                    ("media", items[0].media if items else ""), ("country", album.country), ("label", album.label),
                    ("number", album.catalognum), ("note", album.albumdisambig)) if value and value != "[none]"},
                "search": qobuz_search_url(album.albumartist, album.album),
            })
        albums.sort(key=lambda a: (a["artist"].casefold(), a["year"], a["album"].casefold()))
        return albums, suspects, unchecked

    def replaced(self) -> list[dict]:
        """The replaced files, per album folder, with what the library has in their place."""
        folder = replaced_dir(self.library_db)
        found = files(folder)
        if not found or not self.library_db.exists():
            return []
        record, tracks = read_record(folder), Tracks(self.read()[1])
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
                                   "quality": quality_text([item]), "size": stat.st_size, "now": quality_text([now]) if now else ""})
            album["size"] += stat.st_size
            album["when"] = max(album["when"], stat.st_ctime)  # When it was moved here.
        return sorted(albums.values(), key=lambda album: -album["when"])

    def wanted(self) -> list[dict]:
        """The songs that the last "Missing tracks" found and the library still lacks, with what to search for."""
        path = self.outputs / "missing.csv"
        if not path.exists() or not self.library_db.exists():
            return []
        return [{"id": song_id(song), "artist": (artist := next(iter(song.artists), "")), "album": song.album,
                 "title": song.title, "search": search_words(artist, song.title)}
                for song in soulseek.songs_of(path, self.read()[1])]

    def downloads(self) -> dict[str, dict]:
        """How far slskd is with the missing songs, the copies of suspect tracks and the albums (by their MusicBrainz ID). Not part
        of state(): slskd may be slow or off."""
        path, items = self.outputs / "missing.csv", self.read()[1]
        songs = soulseek.songs_of(path, items) if items and path.exists() else []
        songs += soulseek.suspects_of(items, Verdicts(self.verdicts_record).entries)
        albums = discography.read_record(self.library_db)
        if not songs and not albums or not user_setting("slskd_key"):
            return {}
        downloads = discography.Downloads(self.library, self.library_db, self.sources)
        transfers = downloads.slskd.transfers(timeout=5)
        states = {song_id(song): state | {"title": song.title} for song in songs
                  if (state := downloads.song_status(soulseek.progress(song, transfers)))}
        states |= {group: downloads.status(group, transfers) for group in downloads.record}
        hidden = discography.read_hidden(self.library_db)
        return {name: state for name, state in states.items()
                if state and not (name in hidden and state["state"] in (*discography.FAILED, "checking"))}

    def song_ids(self) -> tuple[set[str], set[str]]:
        """What `download --only` may name: the suspect tracks, and the missing songs."""
        items, path = self.read()[1], self.outputs / "missing.csv"
        return ({song_id(song) for song in soulseek.suspects_of(items, Verdicts(self.verdicts_record).entries)},
                {song_id(song) for song in soulseek.songs_of(path, items)} if path.exists() else set())

    def looking(self) -> list[dict]:
        """What nobody shared, with links to the shops."""
        return [{"id": name, "title": one["title"], "artist": one["artist"], "album": one.get("album"), "last": one["last"],
                 "search": qobuz_search_url(one["artist"], one["title"])}
                for name, one in discography.read_looking(self.library_db).items()]

    def hide_download(self, name: str) -> None:
        """Take a failed download off the list, until the person asks for it again."""
        if name in discography.read_looking(self.library_db):
            return discography.keep_looking(self.library_db, name, None)
        if name not in discography.read_record(self.library_db) and not any(name in ids for ids in self.song_ids()):
            raise ValueError("not a download")
        discography.set_hidden(self.library_db, {name}, True)

    def hidden_folders(self) -> list[Path]:
        """The source folders that the person took off the list. Kept with the hidden downloads."""
        return sorted(Path(name) for name in discography.read_hidden(self.library_db) if name.startswith("/"))

    def hide_folders(self, folders: list[str], hide: bool) -> None:
        discography.set_hidden(self.library_db, set(self.check_folders(folders)), hide)

    def trash(self, folders: list[str]) -> None:
        """Move source folders to the trash of the system."""
        self.check_folders(folders)
        paths = [Path(folder) for folder in folders]
        busy = {folder for request in self.job.asked() if request.get("tool") == "import" for folder in request["folders"]}
        if busy & set(folders):
            raise ValueError("this folder is in the queue of imports")
        if any(still_downloading(path) for path in paths):
            raise ValueError("this folder is still downloading")
        others = {*self.sources, *self.source_folders()} - set(paths)
        if any(other.is_relative_to(path) for path in paths for other in others) or set(paths) & set(self.sources):
            raise ValueError("other albums are in this folder")

        def songs_here() -> set[str]:
            try:
                return {name for name, state in self.downloads().items() if state["state"] == "done"}
            except ValueError:  # slskd may be off.
                return set()
        # Or their downloads would count as lost, and tunedex would get them again.
        albums, before = discography.downloads_of([read_folder(path) for path in paths], self.library_db), songs_here()
        problems = []
        for path in paths:
            try:
                send2trash(path)
            except OSError as exc:  # The others go all the same.
                problems.append(f"{path.name} cannot be moved to the trash: {exc}")
        gone = {path for path in paths if not path.exists()}
        discography.set_hidden(self.library_db, {albums[path] for path in gone if path in albums} | (before - songs_here()), True)
        if problems:
            raise ValueError("; ".join(problems))

    def duplicates_now(self, albums: list[dict]) -> list[dict] | None:
        """The duplicates found, without those where either album has changed since."""
        tracks = {album["folder"]: album["tracks"] for album in albums}
        return self.duplicates and [row for row in self.duplicates if all(
            tracks.get(album["folder"]) == album["tracks"] for album in (row, row["kept"]))]

    def find_duplicates(self, body: dict) -> None:
        def work(job: Job) -> int:
            library = self.open_library()
            albums = {album.id: (f"{album.albumartist} - {album.album}", album.albumartist, list(album.items()))
                      for album in (library.albums() if library else [])}

            def compare(first: Path, second: Path) -> float | None:
                return None if job.stopping else fingerprint.similarity(first, second)
            found = dedupe.redundant_albums(albums, body.get("keep") or user_setting("keep") or None,
                                            body.get("prefer") or user_setting("prefer") or "deluxe",
                                            None if body.get("no-fingerprint") is True else compare)
            if job.stopping:
                return 1

            rows, left_out = [], 0
            for row in found:
                if body.get("force") is not True and any(len(albums[k][2]) < dedupe.release_total(albums[k][2]) for k in row[:2]):
                    left_out += 1
                    continue
                rows.append(dedupe.row_data(library, albums, row))
            self.duplicates = rows
            job.lines.append(f"{len(rows)} duplicate album(s) found." + (f" {left_out} incomplete left out." if left_out else ""))
            return 0
        self.job.start("dedupe", work)

    def remove_duplicates(self, folders: list[str]) -> None:
        """Remove the chosen duplicates. For each of them, an album with its songs must stay."""
        rows = {row["folder"]: row for row in self.duplicates_now(self.read()[2][0]) or []}
        if not folders or not set(folders) <= set(rows):
            raise ValueError("the library has changed: look for duplicate albums again")
        library = self.open_library()
        albums = {str(items[0].filepath.parent): ("", "", items) for album in library.albums() if (items := list(album.items()))}
        if dedupe.with_a_copy([(folder, rows[folder]["kept"]["folder"], [], rows[folder].get("lost", [])) for folder in folders], albums)[1]:
            raise ValueError("these albums hold the same songs: keep one of them")
        self.run_commands("remove", *(["remove", folder, str(self.library), "--yes"] for folder in folders))

    def discography(self, artist: dict, fresh: bool) -> dict:
        artist = {"id": str(artist["id"]), "name": str(artist["name"]), "details": [str(value) for value in artist["details"]]}
        name = artist["name"]
        groups = discography.albums_by(artist["id"], fresh)
        discography.remember_artist(artist)
        have = discography.marks(groups, name, self.library, self.library_db, self.sources)
        library = self.open_library()
        qualities = {album.mb_releasegroupid: quality_text(list(album.items())) for album in library.albums()} if library else {}
        return {"groups": [group | {"mark": have.get(group["id"], ""), "quality": qualities.get(group["id"], "")} for group in groups],
                "time": discography.albums_time(artist["id"])}

    def keep_queue(self) -> None:
        """Continue the imports and downloads that ran or waited when the last server stopped, and save the queue from now on.
        Only the first server of a library does so: two would search for everything twice."""
        path = self.library_db.with_suffix(".queue.json")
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
        self.job.queue_file = path
        for request in requests:
            try:
                self.start_tool(request)
            except (KeyError, TypeError, ValueError) as exc:  # For example a song that has come since.
                print(f"Not continued: {request}: {exc}", file=sys.stderr)

    def watch_downloads(self) -> None:
        """Repair the downloaded albums while the page's server runs."""
        while True:
            time.sleep(REPAIR_CHECK)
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
                    self.run_commands(REPAIR, ["repair", str(self.library)])
            except Exception as exc:  # slskd may be off for a while. This thread must go on.
                print(f"repair: {type(exc).__name__}: {exc}", file=sys.stderr)

    def library_folder(self, folder: str) -> str:
        library = self.open_library()
        if library is None or not any(str(item.filepath.parent) == folder for item in library.items()):
            raise ValueError("not an album of the library")
        return folder

    def waiting(self, have: list[strays.Album], automatic: bool = False) -> list[dict]:
        """The folders of the sources not imported yet, songs in separate folders under their album.
        `automatic`: with the time of their automatic import."""
        hidden = set(self.hidden_folders())
        folders = [folder for folder in self.source_folders() if folder not in hidden]
        downloading = [folder for folder in folders if still_downloading(folder)]
        _, pending = pending_albums([f for f in folders if f not in downloading], self.library_db)
        skipped = set(self.skipped())
        read = [read_folder(folder) for folder in pending]
        known = discography.releases_of(read, self.library_db, wait=False)
        for folder in read:
            folder.release = known.get(folder.path, folder.release)
        plan = strays.plan(read, have)
        downloads = discography.downloads_of(read, self.library_db)
        rows = {folder.path: self.waiting_row(folder, folder.path in skipped)
                for folder in (*plan.normal, *plan.incomplete)}
        folders_by_path = {folder.path: folder for folder in (*plan.normal, *plan.incomplete)}
        for stray in plan.strays:
            target = strays.album_for(stray, [*have, *folders_by_path.values()])
            if target and target.path in rows:
                target.tracks = [*target.tracks, *stray.tracks]
                row = rows[target.path]
                row["folders"].append(str(stray.path))
                row["extra"] += [track.title for track in stray.tracks]
                row["parts"][str(stray.path)] = [track.title for track in stray.tracks]
                row["tracks"], row["holes"] = len(target.tracks), hole_names(target)
            else:
                rows[stray.path] = self.waiting_row(stray, stray.path in skipped and not (target and strays.copies(stray, target))) | {
                    "joins": f"{target.artist} – {target.name}" if target else "",
                    "extra": [track.title for track in stray.tracks], "holes": [],
                    "parts": {str(stray.path): [track.title for track in stray.tracks]} if target else {}}
        # The numbers in the files may be those of a longer edition: these albums are complete.
        for path in known:
            if path in rows:
                rows[path] |= {"known": True, "holes": [], "skipped": False}
        for row in rows.values():  # The page hides them while these downloads go on.
            row["downloads"] = sorted({downloads[path] for folder in row["folders"] if (path := Path(folder)) in downloads})
        for row in rows.values() if automatic else ():
            paths = [Path(folder) for folder in row["folders"]]
            if all(any(path.is_relative_to(source) for source in self.sources) for path in paths):
                row["auto"] = auto.next_try(paths, self.library_db)
        rows |= {folder: {"name": folder.name, "downloading": True} for folder in downloading}
        return sorted(rows.values(), key=lambda row: row["name"].casefold())

    @staticmethod
    def waiting_row(folder: strays.Album, skipped: bool) -> dict:
        return {"name": folder.path.name, "folders": [str(folder.path)], "artist": folder.artist, "album": folder.name,
                "tracks": len(folder.tracks), "holes": hole_names(folder), "extra": [], "joins": "",
                "parts": {},  # The folders that hold only songs for the album, with their titles.
                "skipped": skipped, "downloading": False}

    def left(self, have: list[strays.Album]) -> list[dict] | None:
        """The albums of the old library that this one lacks; None without an old library."""
        if not self.old:
            return None
        keys = {album.key for album in have}
        old = strays.library_albums(organizer_library_db(self.old), self.old)
        return sorted(({"artist": a.artist, "album": a.name, "tracks": len(a.tracks), "done": a.key in keys,
                        "search": qobuz_search_url(a.artist, a.name)} for a in old),
                      key=lambda a: (a["artist"].casefold(), a["album"].casefold()))

    def run_commands(self, title: str, *commands: list[str], request: dict | None = None,
                     folders: list[str] | None = None) -> None:
        """Run tunedex commands one after the other as the job of the page. `request`: see Job.start.
        `folders`: the albums to import, whose progress the page shows."""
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
                [*TUNEDEX, *command, "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, errors="replace", start_new_session=True, env=os.environ | {"PYTHONUNBUFFERED": "1", "NO_COLOR": "1"})
            if job.stopping:  # Since the look above.
                job.interrupt(job.process)
            said = [""]

            def log(process: subprocess.Popen) -> None:
                for line in process.stderr:
                    job.lines.append(line.rstrip())
                    said[0] = line.strip() or said[0]
            reader = threading.Thread(target=log, args=(job.process,))
            reader.start()
            outcome = None
            for line in job.process.stdout:
                if record := records.read(line):
                    job.take(record)
                    outcome = record.get("outcome")
            reader.join()
            code = job.process.wait()
            if outcome is None and not job.stopping:  # Refused, with the reason as its last words. Or killed.
                job.reason = said[0].removeprefix("tunedex: ") if code == 2 else "The task ended before it was done"
            return outcome != "ok"
        self.job.start(title, work, request)

    def source_folders(self) -> list[Path]:
        """The album folders of the sources, then those that imports from elsewhere skipped."""
        folders = albums_of(self.sources)
        return [*folders, *(folder for folder in self.skipped() if folder not in folders)]

    def skipped(self) -> list[Path]:
        import_log = self.library_db.with_suffix(".import.log")
        return skipped_albums(import_log.read_text(encoding="utf-8", errors="replace")) if import_log.exists() else []

    def check_folders(self, folders: list[str]) -> list[str]:
        if not folders or not set(folders) <= {str(folder) for folder in self.source_folders()}:
            raise ValueError("not a folder of the sources")
        return folders

    def start_import(self, body: dict) -> None:
        folders = self.check_folders([str(folder) for folder in body["folders"]])
        options = flags(body, IMPORT_FLAGS) + ["--auto"]
        if jobs := body.get("lyrics-jobs"):
            options.append(f"--lyrics-jobs={int(jobs)}")
        release = str(body.get("release") or "")
        sources = [source for source in self.sources if any(Path(folder).is_relative_to(source) for folder in folders)]
        inside = [folder for folder in folders if any(Path(folder).is_relative_to(source) for source in sources)]
        commands = []
        if inside:
            # Together: a song in one source may complete an album in another.
            commands.append([str(sources[0]), str(self.library), *(f"--also={source}" for source in sources[1:]),
                             *options, *(f"--only={folder}" for folder in inside)])
        # Skipped folders from elsewhere: each one is its own source.
        commands += [[folder, str(self.library), *options] for folder in folders if folder not in inside]
        if release:  # For the album itself; the songs that join it follow.
            commands.sort(key=lambda command: not (command[0] == folders[0] or f"--only={folders[0]}" in command))
            commands[0].append(f"--release={release}")
        self.run_commands("Import", *(["import", *command] for command in commands), folders=folders,
                          request=body | {"tool": "import"})

    def queue(self, requests: list[dict]) -> list[dict]:
        """Ask for several imports and downloads. Returns the refused ones, each with the reason."""
        refused = []
        for request in requests:
            try:
                if request["tool"] not in QUEUED:
                    raise ValueError("this cannot wait in the queue")
                self.start_tool(request)
            except (Busy, KeyError, TypeError, ValueError) as exc:
                refused.append({"request": request, "error": str(exc)})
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
            return self.remove_duplicates([str(folder) for folder in body["folders"]]) if "folders" in body else self.find_duplicates(body)
        library = str(self.library)
        if tool == "lyrics" and body.get("lyrics-jobs"):
            options.append(f"--lyrics-jobs={int(body['lyrics-jobs'])}")
        if tool == "missing":
            self.outputs.mkdir(exist_ok=True)
            options.append(f"--output={self.outputs / ('missing.m3u8' if body.get('m3u') is True else 'missing.csv')}")
        if tool in ("remove", "rematch", "better"):
            command = [tool, self.library_folder(str(body["folder"])), library]
            command += [f"--release={body['release']}"] if tool == "rematch" else ["--yes"] if tool == "remove" else []
            return self.run_commands(tool, command, request=body if tool == "better" else None)
        if tool == "replaced":
            folder, action = replaced_dir(self.library_db), body["action"]
            paths = [str(path) for path in body["paths"]]
            known = {str(path.relative_to(folder)) for path in files(folder)}
            if action not in ("restore", "delete") or not paths or not set(paths) <= known:
                raise ValueError("not a replaced file")
            return self.run_commands(action, [tool, library, "--yes", *(f"--{action}={path}" for path in paths)])
        if tool == "backup":
            if (name := body.get("restore")) and name not in self.files():
                raise ValueError("no such backup")
            return self.run_commands(tool, [tool, library, *([f"--restore={self.outputs / name}"] if name else [])])
        if tool == "download":
            only = [str(song) for song in body.get("songs") or []]
            suspects, wanted = self.song_ids() if only else (set(), set())
            if not set(only) <= suspects | wanted:
                raise ValueError("neither a missing song nor a suspect track")
            discography.set_hidden(self.library_db, set(only) or discography.read_hidden(self.library_db) - set(map(str, self.hidden_folders())), False)
            from_suspects = bool(only) and set(only) <= suspects or body.get("suspects") is True
            return self.run_commands(tool, [tool, str(self.outputs / "missing.csv"), library,
                                            *(["--suspects"] if from_suspects else []), *(f"--only={song}" for song in only)], request=body)
        if tool == "repair":
            albums = [discography.check_id(str(group)) for group in body["albums"]]
            if not albums:
                raise ValueError("choose an album first")
            return self.run_commands("Download", [tool, library, *(f"--album={group}" for group in albums)], request=body)
        if tool == "discography":
            chosen = [discography.check_id(str(group)) for group in body["albums"]]
            if not chosen:
                raise ValueError("choose an album first")
            return self.run_commands("Download", [tool, discography.check_id(str(body["artist"])), library,
                                                  *(f"--download={group}" for group in chosen)], request=body)
        if tool == "diff":
            other = Path(str(body.get("other") or "")).expanduser()
            if not other.is_absolute() or not other.is_dir():
                raise ValueError(f"no such folder: {other}")
            return self.run_commands("diff", ["diff", library, str(other)])
        if tool == "playlist":
            name = Path(str(body["filename"])).name
            if not name.lower().endswith(".csv"):
                raise ValueError("choose the CSV file that Exportify made")
            if name.lstrip(".").lower() == "missing.csv":  # tunedex keeps its own list under that name.
                raise ValueError("missing.csv is the name of tunedex's own list: rename the file first")
            if (title := str(body.get("name") or "").strip()) and "/" in title:
                raise ValueError("a playlist name cannot contain /")
            if self.job.occupied():
                raise Busy
            self.outputs.mkdir(exist_ok=True)
            csv_path = self.outputs / name.lstrip(".")
            csv_path.write_text(str(body["content"]), encoding="utf-8")
            if title:
                options.append(f"--name={title}")
            return self.run_commands("playlist", ["playlist", str(csv_path), library, *options])
        self.run_commands(tool, [tool, library, *options])

    def matches(self, body: dict) -> list[dict]:
        """The releases that fit the folders, for the match picker."""
        folders = [str(folder) for folder in body["folders"]]
        if body.get("library") is True:
            folders = [self.library_folder(folder) for folder in folders]
        else:
            self.check_folders(folders)
        request = {"folders": folders, "config": make_config(self.library, self.library_db, preview=True),
                   **{key: str(body.get(key) or "").strip() for key in ("artist", "album", "release")}}
        if before := self.search:  # The page shows only the newest search.
            before.kill()
        with self.matches_lock:  # MusicBrainz takes one request per second.
            with subprocess.Popen([sys.executable, "-m", "tunedex.matches"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) as search:
                self.search = search
                try:
                    output, errors = search.communicate(json.dumps(request), timeout=180)
                finally:
                    search.kill()
                    self.search = None
        if search.returncode:
            raise ValueError((errors.strip().splitlines() or ["the search was stopped"])[-1])
        found = json.loads(output.splitlines()[-1])
        if not found and "Error" in errors:  # A failed request is not "no such release".
            raise ValueError("MusicBrainz did not answer (it may be busy). Try again in a minute.")
        return found

    def settings(self) -> dict:
        values = {name: user_setting(name) for name in SETTINGS if name != "source"}
        values["source"] = "\n".join(map(str, user_sources()))  # One per line on the page.
        values |= {name: bool(values[name]) for name in SECRETS}  # The page never gets the secrets themselves.
        return {"path": str(CONFIG_PATH), "values": values, "auto": auto.is_on()}

    def save_settings(self, values: dict) -> None:
        automatic = values.pop("auto", None)
        values = {name: str(value).strip() for name, value in values.items()}
        for name, choices in (("keep", VERSIONS), ("prefer", dedupe.PREFERENCES)):
            if values.get(name) and values[name] not in choices:
                raise ValueError(f"{name} must be one of {', '.join(choices)}")
        library, old = (values.get(name, user_setting(name)) for name in ("library", "old"))
        if not library:
            raise ValueError("the library folder is needed")
        if self.job.occupied():
            raise Busy
        lines = [line.strip() for line in values["source"].splitlines()] if "source" in values else None
        sources = user_sources() if lines is None else [Path(line) for line in lines if line]
        folders = check_paths(Path(library), sources, Path(old) if old else None)
        for source in folders[1]:  # A folder already in use may be on an unplugged drive.
            if source not in self.sources and not source.is_dir():
                raise ValueError(f"source: no such directory: {source}")
        if automatic is True and not sources:
            raise ValueError("automatic import needs a source folder")
        if lines is not None:
            values["source"] = str(sources[0]) if len(sources) == 1 else [str(source) for source in sources]
        save_user_settings(values)
        same = self.library == folders[0]
        self.use(*folders)
        if not same and self.job.queue_file:
            self.keep_queue()
        if automatic is not None and (automatic is True) != auto.is_on():
            auto.switch(automatic is True)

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

    def set_no_hires(self, name: str, recorded: bool) -> None:
        with self.no_hires_lock:
            if recorded:
                record_no_hires([name], set(recorded_no_hires()))
            else:
                forget_no_hires(name)

    def start_analysis(self) -> None:
        def work(job: Job) -> int:
            library = self.open_library()
            verdicts = Verdicts(self.verdicts_record)
            paths = [path for item in (library.items() if library else [])
                     if str(path := Path(os.fsdecode(item.path))) not in verdicts.entries and path.is_file()]
            job.total = len(paths)

            def one(path: Path) -> None:
                if not job.stopping:
                    verdicts.notes(path)
                    job.done += 1
            try:
                for start in range(0, len(paths), 64):  # Saved in parts, so an interruption loses little.
                    with ThreadPoolExecutor(max(1, (os.cpu_count() or 4) // 2)) as pool:
                        list(pool.map(one, paths[start:start + 64]))
                    with self.verdicts_lock:
                        verdicts.save()
            finally:
                found = sum(bool(verdicts.entries.get(str(path), {}).get("notes")) for path in paths)
                job.lines.append(f"Analyzed {job.done} track(s), {found} suspect.")
            return 0
        self.job.start("Audio analysis", work)

    def set_ok(self, path: str, ok: bool) -> None:
        with self.verdicts_lock:
            verdicts = Verdicts(self.verdicts_record)
            if path not in verdicts.entries:
                raise ValueError("unknown track")
            verdicts.set_ok(Path(path), ok)
            verdicts.save()

    def cover(self, album_id: int) -> bytes | None:
        library = self.open_library()
        album = library.get_album(album_id) if library else None
        if album is None:
            return None
        art = os.fsdecode(album.artpath) if album.artpath else ""
        item = next(iter(album.items()), None)
        source = art if art and Path(art).is_file() else os.fsdecode(item.path) if item else ""
        return thumbnail(source, Path(source).stat().st_mtime) if source and Path(source).is_file() else None

    def folder_cover(self, name: str) -> bytes | None:
        """The cover of a folder that waits to be imported."""
        folder = Path(name).resolve()
        inside = any(folder.is_relative_to(source.resolve()) for source in self.sources)
        if not folder.is_dir() or not (inside or Path(name) in self.skipped()):
            return None
        paths = sorted(path for path in folder.iterdir() if path.is_file())
        pictures = [path for path in paths if path.suffix.lower() in (".jpg", ".jpeg", ".png")]
        named = [path for path in pictures if path.stem.lower() in ("cover", "folder", "front")]
        for path in [*named, *pictures, *[path for path in paths if path.suffix.lower() in AUDIO_EXTENSIONS][:1]]:
            try:
                if data := thumbnail(str(path), path.stat().st_mtime):
                    return data
            except (OSError, MutagenError):  # A broken file: the next one may do.
                continue
        return None

    def spectrogram(self, path: str) -> bytes | None:
        # Only tracks tunedex has analyzed: the page cannot make ffmpeg read any other file.
        if path not in Verdicts(self.verdicts_record).entries:
            return None
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-ss", "30", "-t", "60", "-i", path, "-lavfi",
             "showspectrumpic=s=1420x560:mode=combined:scale=log:legend=0", "-frames:v", "1", "-f", "image2pipe",
             "-c:v", "png", "-"], capture_output=True)
        return result.stdout if result.returncode == 0 and result.stdout else None


def hole_names(album: strays.Album) -> list[str]:
    """"7", or "2-07" on an album of several discs."""
    several = len(album.discs()) > 1
    return [f"{disc}-{number:02d}" if several else str(number) for disc, number in album.holes()]


def read_folder(path: Path) -> strays.Album:
    """`strays.read_folder`, read again only if a file has changed."""
    stamps = []
    for file in audio_files(path):
        with suppress(OSError):
            stat = file.stat()
            stamps.append((str(file), stat.st_mtime_ns, stat.st_size))
    album = _read_folder(path, tuple(sorted(stamps)))
    return replace(album, tracks=list(album.tracks))  # The caller changes it.


@lru_cache(maxsize=1000)
def _read_folder(path: Path, stamps: tuple) -> strays.Album:
    return strays.read_folder(path)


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
            return local and (self.command == "GET" or self.headers.get("X-Tunedex") == "1")

        def answer(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")  # Another website could lay its own page over the buttons.
            self.send_header("Cache-Control", "private, max-age=300" if kind.startswith(("image/", "font/")) else "no-store")
            try:
                self.end_headers()
                self.wfile.write(body)
            except ConnectionError:
                pass  # The page was closed or reloaded.

        def json(self, value, status: int = 200) -> None:
            self.answer(status, json.dumps(value).encode(), "application/json")

        def do_GET(self) -> None:
            if not self.allowed():
                return self.json({"error": "forbidden"}, 403)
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
                if url.path == "/api/downloads":
                    try:
                        return self.json(site.downloads())
                    except soulseek.SlskdError as exc:
                        return self.json({"error": str(exc)}, 502)
                if url.path == "/api/job":
                    return self.json(site.job.state(int(query.get("number", -1)), int(query.get("known", 0))))
                image = None
                if url.path == "/cover" and query.get("id", "").isdecimal():
                    image, kind = site.cover(int(query["id"])), "image/jpeg"
                elif url.path == "/cover" and query.get("folder"):
                    image, kind = site.folder_cover(query["folder"]), "image/jpeg"
                elif url.path == "/spectrum":
                    image, kind = site.spectrogram(query.get("path", "")), "image/png"
                return self.answer(200, image, kind) if image else self.json({"error": "not found"}, 404)
            except Exception as exc:  # Shown on the page; the server goes on.
                print(f"{self.path}: {type(exc).__name__}: {exc}", file=sys.stderr)
                self.json({"error": f"{type(exc).__name__}: {exc}"}, 500)

        def do_POST(self) -> None:
            if not self.allowed():
                return self.json({"error": "forbidden"}, 403)
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= MAX_BODY:
                    self.close_connection = True
                    return self.json({"error": "That is too large."}, 413)
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("not a request of the page")
                if self.path == "/api/analyze":
                    site.start_analysis()
                elif self.path == "/api/run":
                    site.start_tool(body)
                elif self.path == "/api/queue":
                    return self.json({"refused": site.queue(list(body["requests"]))})
                elif self.path == "/api/stop":
                    site.job.stop(body.get("request"))
                elif self.path == "/api/matches":
                    return self.json(site.matches(body))
                elif self.path == "/api/artists":
                    return self.json(discography.find_artists(str(body["name"])))
                elif self.path == "/api/discography":
                    return self.json(site.discography(body["artist"], body.get("fresh") is True))
                elif self.path == "/api/picture":
                    return self.json(discography.picture(str(body["artist"])))
                elif self.path == "/api/editions":
                    return self.json([edition._asdict() for edition in discography.editions(str(body["album"]))])
                elif self.path == "/api/settings":
                    site.save_settings(dict(body))
                elif self.path == "/api/no-hires":
                    site.set_no_hires(str(body["name"]), body["recorded"] is True)
                elif self.path == "/api/hide-download":
                    site.hide_download(str(body["id"]))
                elif self.path == "/api/hide-folders":
                    site.hide_folders([str(folder) for folder in body["folders"]], body["hide"] is True)
                elif self.path == "/api/trash":
                    site.trash([str(folder) for folder in body["folders"]])
                elif self.path == "/api/ok":
                    site.set_ok(str(body["path"]), body["ok"] is True)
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


def run(library: Path, sources: list[Path], old: Path | None, port: int, open_browser: bool) -> int:
    site = Site(library, sources, old)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    except OSError as exc:
        print(f"Cannot use port {port}: {exc}. Choose another one with --port.", file=sys.stderr)
        return 1
    server.daemon_threads = True
    port = server.server_address[1]
    server.RequestHandlerClass = handler(site, port)
    url = f"http://127.0.0.1:{port}/"
    print(f"Library: {library}\nSource:  {', '.join(map(str, sources)) or '(none: set it under Settings)'}\n"
          f"Open {url} (only this computer can). Press Ctrl+C to stop.", flush=True)
    site.keep_queue()
    threading.Thread(target=site.watch_downloads, daemon=True).start()
    if open_browser:
        webbrowser.open(url)
    def stop(*_) -> None:
        raise KeyboardInterrupt
    for name in ("SIGTERM", "SIGHUP"):  # Closing the terminal or shutting down, like Ctrl+C.
        signal.signal(getattr(signal, name), stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        site.job.close()
        if site.job.running:
            print("\nWaiting for the running task to stop...", flush=True)
            site.job.thread.join()
    finally:
        server.server_close()
    return 0
