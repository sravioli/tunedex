"""Find the album folders in a source tree."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

AUDIO_EXTENSIONS = {
    ".flac", ".mp3", ".m4a", ".m4b", ".mp4", ".ogg", ".opus",
    ".oga", ".wav", ".aif", ".aiff", ".ape", ".wv", ".wma",
}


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


def warn_loose_tracks(directory: Path) -> None:
    """Tracks beside album folders are not imported: say so."""
    loose = [p.name for p in directory.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS]
    if loose:
        print(f"Warning: skipping {len(loose)} loose track(s) in {directory} "
              "(move them into an album folder to import them).", file=sys.stderr)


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
    warn_loose_tracks(source)
    found: list[Path] = []

    for artist_dir in top:
        albums = audio_subdirs(artist_dir)

        if is_multi_disc(albums):
            found.append(artist_dir)
        elif albums:
            found.extend(album for folder in albums for album in albums_below(folder))
            warn_loose_tracks(artist_dir)
        else:
            # An artist folder containing tracks directly, or an album in a discography folder.
            found.append(artist_dir)

    return found


# Files that a download client is still writing (qBittorrent: "Append .!qB extension
# to incomplete files"). shortcut: a client that writes under the final name can't be detected.
INCOMPLETE_SUFFIXES = {".!qb", ".part", ".crdownload"}


def still_downloading(directory: Path) -> bool:
    return any(path.suffix.lower() in INCOMPLETE_SUFFIXES for path in directory.rglob("*"))


def paths_overlap(source: Path, destination: Path) -> bool:
    return (
        source == destination
        or source in destination.parents
        or destination in source.parents
    )


def albums_of(sources: list[Path]) -> list[Path]:
    """The album folders of all sources. A source that is not there (an unplugged drive) has none."""
    return [album for source in sources if source.is_dir() for album in album_directories(source)]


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
    return {
        path.resolve() for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS
    }

