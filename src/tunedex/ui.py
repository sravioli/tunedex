"""`tunedex ui`: a local web page to follow and run the building of a library."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from beets.library import Library
from mutagen import File as MutagenFile
from PIL import Image

from . import strays
from .check import embedded_cover
from .config import organizer_library_db, verdicts_path
from .hires import qobuz_search_url
from .importer import pending_albums, skipped_albums
from .scan import album_directories, still_downloading
from .spectrum import Verdicts

PAGE = Path(__file__).with_name("ui.html")
TUNEDEX = [sys.executable, "-c", "from tunedex.cli import main; raise SystemExit(main())"]
LOG_LINES = 400


class Busy(Exception):
    """Another job is running."""


class Job:
    """The one long task the page can run at a time: an import or an audio analysis."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.title, self.running, self.failed = "", False, False
        self.lines: list[str] = []
        self.done = self.total = 0
        self.stopping = False
        self.thread: threading.Thread | None = None

    def start(self, title: str, work) -> None:
        with self.lock:
            if self.running:
                raise Busy
            self.title, self.running, self.failed, self.lines, self.done, self.total = title, True, False, [], 0, 0

        def run() -> None:
            try:
                self.failed = bool(work(self))
            except Exception as exc:  # Shown on the page; the server goes on.
                self.lines.append(f"{type(exc).__name__}: {exc}")
                self.failed = True
            finally:
                self.running = False
        self.thread = threading.Thread(target=run)
        self.thread.start()

    def state(self) -> dict:
        return {"title": self.title, "running": self.running, "failed": self.failed,
                "lines": self.lines[-LOG_LINES:], "done": self.done, "total": self.total}


def quality_text(items: list) -> str:
    """"24/96" for lossless albums, "24/96, 16/44.1" for mixed ones, "MP3" for lossy ones."""
    kinds = sorted({(item.bitdepth or 0, item.samplerate or 0, item.format) for item in items}, reverse=True)
    return ", ".join(dict.fromkeys(f"{bits}/{rate / 1000:g}" if bits else kind for bits, rate, kind in kinds))


class Site:
    def __init__(self, library: Path, source: Path | None, old: Path | None) -> None:
        self.library, self.source, self.old = library, source, old
        self.library_db = organizer_library_db(library)
        self.verdicts_record = verdicts_path(self.library_db)
        self.verdicts_lock = threading.Lock()
        self.job = Job()

    def open_library(self) -> Library | None:
        return Library(str(self.library_db), directory=str(self.library)) if self.library_db.exists() else None

    def state(self) -> dict:
        have = strays.library_albums(self.library_db, self.library)
        albums, suspects, unchecked = self.albums({album.id: album for album in have})
        return {
            "library": str(self.library), "source": str(self.source or ""), "old": str(self.old or ""),
            "albums": albums, "suspects": suspects, "unchecked": unchecked,
            "waiting": self.waiting(have), "left": self.left(have), "job": self.job.state(),
        }

    def albums(self, by_id: dict[int, strays.Album]) -> tuple[list[dict], list[dict], int]:
        library = self.open_library()
        if library is None:
            return [], [], 0
        entries = Verdicts(self.verdicts_record).entries
        albums, suspects, unchecked = [], [], 0
        for album in library.albums():
            items = list(album.items())
            fakes = 0
            for item in items:
                path = os.fsdecode(item.path)
                entry = entries.get(path)
                unchecked += entry is None
                if entry and entry["notes"]:
                    fakes += not entry["ok"]
                    suspects.append({"path": path, "title": item.title, "artist": album.albumartist, "album": album.album,
                                     "quality": quality_text([item]), "notes": entry["notes"], "ok": entry["ok"],
                                     "search": qobuz_search_url(album.albumartist, item.title)})
            known = by_id.get(album.id)
            albums.append({
                "id": album.id, "artist": album.albumartist, "album": album.album,
                "year": album.original_year or album.year or 0, "tracks": len(items), "quality": quality_text(items),
                "holes": hole_names(known) if known else [], "fakes": fakes,
                "search": qobuz_search_url(album.albumartist, album.album),
            })
        albums.sort(key=lambda a: (a["artist"].casefold(), a["year"], a["album"].casefold()))
        return albums, suspects, unchecked

    def waiting(self, have: list[strays.Album]) -> list[dict]:
        """The folders of the source not imported yet, songs in separate folders under their album."""
        if not self.source or not self.source.is_dir():
            return []
        folders = album_directories(self.source)
        downloading = [folder for folder in folders if still_downloading(folder)]
        _, pending = pending_albums([f for f in folders if f not in downloading], self.library_db)
        import_log = self.library_db.with_suffix(".import.log")
        skipped = set(skipped_albums(import_log.read_text(encoding="utf-8", errors="replace"))
                      if import_log.exists() else [])
        plan = strays.plan([strays.read_folder(folder) for folder in pending], have)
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
                row["tracks"], row["holes"] = len(target.tracks), hole_names(target)
            else:
                rows[stray.path] = self.waiting_row(stray, stray.path in skipped) | {
                    "joins": f"{target.artist} – {target.name}" if target else "",
                    "extra": [track.title for track in stray.tracks], "holes": []}
        rows |= {folder: {"name": folder.name, "downloading": True} for folder in downloading}
        return sorted(rows.values(), key=lambda row: row["name"].casefold())

    @staticmethod
    def waiting_row(folder: strays.Album, skipped: bool) -> dict:
        return {"name": folder.path.name, "folders": [str(folder.path)], "artist": folder.artist, "album": folder.name,
                "tracks": len(folder.tracks), "holes": hole_names(folder), "extra": [], "joins": "",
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

    def start_import(self, folders: list[str]) -> None:
        if not self.source:
            raise ValueError("no source folder")
        known = {str(folder) for folder in album_directories(self.source)}
        if not folders or not set(folders) <= known:
            raise ValueError("not a folder of the source")
        command = [*TUNEDEX, "import", str(self.source), str(self.library), "--auto"]
        for folder in folders:
            command += ["--only", folder]

        def work(job: Job) -> int:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True,
                                       stderr=subprocess.STDOUT, errors="replace",
                                       env={**os.environ, "PYTHONUNBUFFERED": "1"})
            for line in process.stdout:
                job.lines.append(line.rstrip())
            return process.wait()
        self.job.start("Import", work)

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

    def spectrogram(self, path: str) -> bytes | None:
        # Only tracks tunedex has analyzed: the page cannot make ffmpeg read any other file.
        if path not in Verdicts(self.verdicts_record).entries:
            return None
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-ss", "30", "-t", "60", "-i", path, "-lavfi",
             "showspectrumpic=s=900x360:mode=combined:scale=log:legend=1", "-frames:v", "1", "-f", "image2pipe",
             "-c:v", "png", "-"], capture_output=True)
        return result.stdout if result.returncode == 0 and result.stdout else None


def hole_names(album: strays.Album) -> list[str]:
    """"7", or "2-07" on an album of several discs."""
    several = len(album.discs()) > 1
    return [f"{disc}-{number:02d}" if several else str(number) for disc, number in album.holes()]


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
            self.send_header("Cache-Control", "private, max-age=300" if kind.startswith("image/") else "no-store")
            self.end_headers()
            self.wfile.write(body)

        def json(self, value, status: int = 200) -> None:
            self.answer(status, json.dumps(value).encode(), "application/json")

        def do_GET(self) -> None:
            if not self.allowed():
                return self.json({"error": "forbidden"}, 403)
            url = urllib.parse.urlsplit(self.path)
            query = dict(urllib.parse.parse_qsl(url.query))
            try:
                if url.path == "/":
                    return self.answer(200, PAGE.read_bytes(), "text/html; charset=utf-8")
                if url.path == "/api/state":
                    return self.json(site.state())
                if url.path == "/api/job":
                    return self.json(site.job.state())
                image = None
                if url.path == "/cover" and query.get("id", "").isdecimal():
                    image, kind = site.cover(int(query["id"])), "image/jpeg"
                elif url.path == "/spectrum":
                    image, kind = site.spectrogram(query.get("path", "")), "image/png"
                return self.answer(200, image, kind) if image else self.json({"error": "not found"}, 404)
            except BrokenPipeError:
                pass  # The page was closed or reloaded.
            except Exception as exc:
                print(f"{self.path}: {type(exc).__name__}: {exc}", file=sys.stderr)
                self.json({"error": f"{type(exc).__name__}: {exc}"}, 500)

        def do_POST(self) -> None:
            if not self.allowed():
                return self.json({"error": "forbidden"}, 403)
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if self.path == "/api/import":
                    site.start_import([str(folder) for folder in body["folders"]])
                elif self.path == "/api/analyze":
                    site.start_analysis()
                elif self.path == "/api/ok":
                    site.set_ok(str(body["path"]), body["ok"] is True)
                else:
                    return self.json({"error": "not found"}, 404)
                self.json({"ok": True})
            except Busy:
                self.json({"error": "Another task is running. Wait until it has finished."}, 409)
            except (ValueError, KeyError, TypeError) as exc:
                self.json({"error": f"bad request: {exc}"}, 400)

        def log_message(self, *args) -> None:
            pass
    return Handler


def run(library: Path, source: Path | None, old: Path | None, port: int, open_browser: bool) -> int:
    site = Site(library, source, old)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    except OSError as exc:
        print(f"Cannot use port {port}: {exc}. Choose another one with --port.", file=sys.stderr)
        return 1
    server.daemon_threads = True
    port = server.server_address[1]
    server.RequestHandlerClass = handler(site, port)
    url = f"http://127.0.0.1:{port}/"
    print(f"Library: {library}\nSource:  {source or '(none: set `source` or use --source)'}\n"
          f"Open {url} (only this computer can). Press Ctrl+C to stop.", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        # Ctrl+C also reaches a running import, which then stops on its own.
        site.job.stopping = True
        if site.job.running:
            print("\nWaiting for the running task to stop...", flush=True)
            site.job.thread.join()
    finally:
        server.server_close()
    return 0
