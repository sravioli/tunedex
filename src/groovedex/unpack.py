"""Zips of a source: unpack them for the time of their import. A zip is the word of a stranger, and stays as it is."""

from __future__ import annotations

import fcntl
import lzma
import os
import re
import shutil
import stat
import tempfile
import zipfile
import zlib
from pathlib import Path

from . import records
from .care import PICTURES
from .config import Failed
from .scan import AUDIO_EXTENSIONS, DISC_FOLDER, PICTURE_EXTRAS, albums_below, audio_subdirs, in_zip, loose_songs

MAX_FILES, MAX_BYTES = 2000, 10_000_000_000
WANTED = AUDIO_EXTENSIONS | PICTURES | PICTURE_EXTRAS
CHUNK = 1 << 20


def _checked(infos: list[zipfile.ZipInfo]) -> list[tuple[zipfile.ZipInfo, tuple[str, ...]]]:
    """The files to unpack. Raises Failed for a zip that nobody makes of an album."""
    if len(infos) > MAX_FILES:
        raise Failed(f"it has more than {MAX_FILES} files")
    found = []
    for info in infos:
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or re.match("[A-Za-z]:", name) or ".." in name.split("/"):
            raise Failed(f"a file in it would go to another place: {info.filename!r}")
        if stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise Failed(f"it has a link or a device in it: {info.filename!r}")
        if info.flag_bits & 0x1:
            raise Failed("it is encrypted")
        if not info.is_dir() and (parts := in_zip(name)) and Path(parts[-1]).suffix.lower() in WANTED:
            found.append((info, parts))
    return found


def unpack(archive: Path, folder: Path) -> None:
    """Unpack the songs, pictures and texts of a zip into the new folder `folder`. Raises Failed with the reason if it refuses."""
    try:
        folder.mkdir(parents=True)
        with zipfile.ZipFile(archive) as file:
            wanted = _checked(file.infolist())
            size, free = sum(info.file_size for info, _ in wanted), shutil.disk_usage(folder).free
            if size > MAX_BYTES:
                raise Failed(f"it is too large, more than {MAX_BYTES / 1e9:.0f} GB")
            if size >= free:
                raise Failed(f"not enough space in {folder.parent}: it takes {size / 1e9:.1f} GB, and {free / 1e9:.1f} GB are free")
            left = min(MAX_BYTES, free)  # What the zip says of its size may be wrong.
            for info, parts in wanted:
                target = folder.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with file.open(info) as source, target.open("xb") as output:  # x: two files of one name.
                    while data := source.read(CHUNK):
                        if (left := left - len(data)) < 0:
                            raise Failed("it is larger than it says")
                        output.write(data)
    except Failed as exc:
        raise Failed(f"{archive.name} cannot be imported: {exc}") from exc
    except (OSError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error, lzma.LZMAError) as exc:  # NotImplementedError is a RuntimeError.
        raise Failed(f"{archive.name} cannot be unpacked: {exc}") from exc


def _albums(folder: Path) -> list[Path]:
    """The albums in an unpacked zip: often one folder in another."""
    inside = audio_subdirs(folder)
    if len(inside) == 1 and not loose_songs(folder) and not DISC_FOLDER.match(inside[0].name):
        return _albums(inside[0])
    return albums_below(folder) if inside or loose_songs(folder) else []


class Space:
    """A place for unpacked zips, in `<library>.unpacked`. It is gone at the end, also after a stop. What a killed run left goes with the next one."""

    def __init__(self, library_db: Path) -> None:
        self.place = library_db.with_suffix(".unpacked")
        self.home: Path | None = None
        self.held = -1
        self.roots: dict[Path, Path] = {}  # By zip: where its content is,
        self.albums: dict[Path, list[Path]] = {}  # and the album folders in it.

    def __enter__(self) -> Space:
        if self.place.is_dir():
            self._own(make=False)
        return self

    def _own(self, make: bool) -> None:
        """Remove what dead runs left, and make a folder of our own. A run holds a lock on its folder while it lives."""
        self.place.mkdir(parents=True, exist_ok=True)
        gate = os.open(self.place, os.O_RDONLY)
        try:
            fcntl.flock(gate, fcntl.LOCK_EX)
            for folder in self.place.iterdir():
                held = os.open(folder, os.O_RDONLY)
                try:
                    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    shutil.rmtree(folder, ignore_errors=True)
                except BlockingIOError:
                    pass  # Another run is at work there.
                finally:
                    os.close(held)
            if make:
                self.home = Path(tempfile.mkdtemp(dir=self.place)).resolve()
                self.held = os.open(self.home, os.O_RDONLY)
                fcntl.flock(self.held, fcntl.LOCK_EX)
        finally:
            os.close(gate)

    def add(self, archive: Path) -> list[Path]:
        """Unpack a zip, and return the albums in it. Raises Failed with the reason if that cannot be."""
        if self.home is None:
            self._own(make=True)
        top = self.home / str(len(self.roots))
        root = top / (archive.stem.strip(".") or "zip")  # The name says something about the album.
        self.roots[archive] = root
        try:
            unpack(archive, root)
            if not (found := _albums(root)):
                raise Failed(f"{archive.name} has no songs in it")
        except BaseException:
            del self.roots[archive]
            shutil.rmtree(top, ignore_errors=True)
            raise
        self.albums[archive] = found
        records.names[str(root)] = str(archive)
        return found

    def __exit__(self, *_) -> None:
        for root in self.roots.values():
            records.names.pop(str(root), None)
        if self.home:
            shutil.rmtree(self.home, ignore_errors=True)
            os.close(self.held)
