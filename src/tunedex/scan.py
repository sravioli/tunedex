"""Find the album folders in a source tree."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import zipfile
from functools import lru_cache
from pathlib import Path

AUDIO_EXTENSIONS = {
    ".flac", ".mp3", ".m4a", ".m4b", ".mp4", ".ogg", ".opus",
    ".oga", ".wav", ".aif", ".aiff", ".ape", ".wv", ".wma",
}


# What comes along with an album (beetsplug/keep_extras.py): beside the songs, and in folders for pictures.
EXTRAS = {".pdf", ".log", ".cue", ".txt"}
PICTURE_FOLDERS = {"scans", "artwork", "booklet"}
PICTURE_EXTRAS = EXTRAS | {".m3u", ".jpg", ".jpeg", ".png"}

# Audio types whose files may hold a video as well.
MAY_BE_VIDEO = {".m4a", ".m4b", ".mp4", ".ogg", ".oga", ".wma"}
PICTURES = {"mjpeg", "png", "bmp", "gif", "webp"}  # A cover, or the pictures of chapters.


def is_video(path: Path) -> bool:
    """Whether a file with the name of a song is a video. False if ffprobe is not installed."""
    return path.suffix.lower() in MAY_BE_VIDEO and path.is_file() and _has_video(path, path.stat().st_mtime)


@lru_cache(maxsize=5000)
def _has_video(path: Path, mtime: float) -> bool:  # mtime: a changed file is read again.
    try:
        result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                                 "stream=codec_name:stream_disposition=attached_pic", "-of", "json", f"file:{path}"],
                                capture_output=True, text=True, errors="replace")
        streams = json.loads(result.stdout or "{}").get("streams", [])
    except (FileNotFoundError, json.JSONDecodeError):
        return False
    return any(stream.get("codec_name") not in PICTURES and not stream.get("disposition", {}).get("attached_pic") for stream in streams)


def has_audio(directory: Path) -> bool:
    return any(
        item.is_file() and item.suffix.lower() in AUDIO_EXTENSIONS
        for item in directory.rglob("*")
    )


# "CD1", "Disc 2", "Disk 3 - Bonus": the folders of one multi-disc album.
DISC_FOLDER = re.compile(r"(cd|dis[ck])\s*\d+", re.IGNORECASE)


def audio_subdirs(directory: Path) -> list[Path]:
    return [child for child in sorted(directory.iterdir()) if child.is_dir() and has_audio(child)]


def is_multi_disc(subdirs: list[Path]) -> bool:
    return bool(subdirs) and all(DISC_FOLDER.match(child.name) for child in subdirs)


def loose_songs(directory: Path) -> list[Path]:
    """The songs beside the album folders: each one is imported by itself."""
    return sorted(path for path in directory.iterdir() if path.suffix.lower() in AUDIO_EXTENSIONS and path.is_file() and not is_video(path))


def is_zip(path: Path) -> bool:
    return path.suffix.lower() == ".zip" and path.is_file()


def in_zip(name: str) -> tuple[str, ...]:
    """The folders and the name of a file in a zip; () for what a Mac or a hidden folder adds."""
    parts = tuple(part for part in name.replace("\\", "/").split("/") if part not in ("", "."))
    return () if any(part == "__MACOSX" or part.startswith(".") and part != ".." for part in parts) else parts


def zip_songs(path: Path) -> int:
    """How many songs are in a zip, by their names. 0 if it cannot be read, as while a browser still writes it."""
    try:
        stat = path.stat()
        return _zip_songs(path, stat.st_mtime_ns, stat.st_size)
    except OSError:
        return 0


@lru_cache(maxsize=1000)
def _zip_songs(path: Path, mtime: int, size: int) -> int:  # Another one is read again.
    try:
        with zipfile.ZipFile(path) as file:
            return sum(bool(parts := in_zip(info.filename)) and Path(parts[-1]).suffix.lower() in AUDIO_EXTENSIONS for info in file.infolist() if not info.is_dir())
    except (zipfile.BadZipFile, ValueError, NotImplementedError):
        return 0


def zips_in(source: Path) -> list[Path]:
    return sorted(path for path in source.rglob("*") if is_zip(path) and in_zip(str(path.relative_to(source))) and zip_songs(path))


def albums_below(directory: Path) -> list[Path]:
    """The album in this folder, or the albums, if it only holds their folders ("Discography/Albums/2003 - Fallen")."""
    folders = audio_subdirs(directory)
    direct = any(item.is_file() and item.suffix.lower() in AUDIO_EXTENSIONS for item in directory.iterdir())
    if direct or len(folders) < 2 or any(DISC_FOLDER.match(folder.name) for folder in folders):
        return [directory]
    return [album for folder in folders for album in albums_below(folder)]


def album_directories(source: Path) -> list[Path]:
    """Return source/artist/album directories, including multi-disc albums.

    SOURCE may also be one artist (source/album) or one album, such as a
    finished torrent folder.
    """
    top = audio_subdirs(source)
    if (not top and has_audio(source)) or is_multi_disc(top):
        return [source]
    found: list[Path] = loose_songs(source)

    for artist_dir in top:
        albums = audio_subdirs(artist_dir)

        if is_multi_disc(albums):
            found.append(artist_dir)
        elif albums:
            found.extend(album for folder in albums for album in albums_below(folder))
            found.extend(loose_songs(artist_dir))
        else:
            # An artist folder containing tracks directly, or an album in a discography folder.
            found.append(artist_dir)

    return found


# Files that a download client is still writing (qBittorrent: "Append .!qB extension
# to incomplete files"). shortcut: a client that writes under the final name can't be detected.
INCOMPLETE_SUFFIXES = {".!qb", ".part", ".crdownload"}


def still_downloading(directory: Path) -> bool:
    if directory.is_file():  # A browser makes "x.zip" and writes "x.zip.part".
        return any(directory.with_name(directory.name + suffix).exists() for suffix in (*INCOMPLETE_SUFFIXES, ".!qB"))
    return any(path.suffix.lower() in INCOMPLETE_SUFFIXES for path in directory.rglob("*"))


def paths_overlap(source: Path, destination: Path) -> bool:
    return (
        source == destination
        or source in destination.parents
        or destination in source.parents
    )


def albums_of(sources: list[Path]) -> list[Path]:
    """The album folders of all sources, with the loose songs and the zips. A source may be one of those itself, and has none
    if it is not there (an unplugged drive)."""
    return [album for source in sources for album in (
        [*album_directories(source), *zips_in(source)] if source.is_dir()
        else [source] if source.is_file() and (source.suffix.lower() in AUDIO_EXTENSIONS or zip_songs(source)) else [])]


def need_sources(sources: list[Path]) -> None:
    """Say which sources are not there. Without any of them, there is nothing to look at."""
    gone = [source for source in sources if not source.is_dir()]
    if gone:
        text = f"not there, is the drive connected? {', '.join(map(str, gone))}"
        if len(gone) == len(sources):
            raise FileNotFoundError(text)
        print(f"Passed over, {text}", file=sys.stderr)


def check_paths(library: Path, sources: list[Path], old: Path | None) -> tuple[Path, list[Path], Path | None]:
    """The configured folders, resolved. The library may not exist yet: the first import creates it."""
    library, old = library.expanduser().resolve(), old and old.expanduser().resolve()
    sources = list(dict.fromkeys(source.expanduser().resolve() for source in sources))
    if old and not old.is_dir():
        raise ValueError(f"old: no such directory: {old}")
    for i, source in enumerate(sources):
        if paths_overlap(source, library):
            raise ValueError(f"The source and the library must be separate, non-overlapping directories: {source}")
        if other := next((other for other in sources[:i] if paths_overlap(source, other)), None):
            raise ValueError(f"One source folder is inside the other: {source}, {other}")
    return library, sources, None if old == library else old


def audio_files(directory: Path) -> set[Path]:
    """The songs in a folder. A loose song or a zip that waits is its own only file."""
    if directory.is_file():
        return {directory.resolve()}
    return {
        path.resolve() for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS
    }

