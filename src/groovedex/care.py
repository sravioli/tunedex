"""Look after the files of a library: what belongs to nothing, and sound that another program changed."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from beets.library import Library
from mutagen import File as MutagenFile
from send2trash import send2trash

from . import ask, records
from .config import CONFIG_PATH, organizer_data_dir, user_sources
from .fields import extras as extras_of
from .playlist import is_missing_list
from .scan import AUDIO_EXTENSIONS, INCOMPLETE_SUFFIXES
from .spectrum import Verdicts

# Songs that groovedex cannot import are songs all the same.
OTHER_SONGS = {".aac", ".ac3", ".aifc", ".alac", ".amr", ".au", ".caf", ".dff", ".dsf", ".dts", ".eac3", ".m4p", ".mid", ".midi", ".mka", ".mp2", ".mpc", ".oma",
               ".ra", ".shn", ".spx", ".tak", ".thd", ".tta", ".w64", ".webm"}
PLAYLISTS = {".m3u", ".m3u8", ".pls", ".wpl", ".xspf"}
PICTURES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
# Made by other systems. Those with a dot in front are hidden anyway.
OF_THE_SYSTEM = {"$recycle.bin", "system volume information", "lost+found", "@eadir", "#recycle", "thumbs.db", "ehthumbs.db", "desktop.ini", "icon\r"}


def _mark(path: Path) -> tuple[int, int] | None:
    """What a file is, by whatever name: a disk may write the letters of a name in another way than the database."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_dev, stat.st_ino


def leftovers(library: Path, library_db: Path) -> list[Path]:
    """The files in the library folder that belong to nothing. Never a song, also not one that the database lacks, nor what lies with such a song."""
    if not library_db.exists():
        return []
    used, unsure = set(), set()
    known = Library(str(library_db), directory=str(library))
    homes = {item.filepath.parent for item in known.items()}
    for album in known.albums():
        cover, extras = album.art_filepath and _mark(album.art_filepath), extras_of(album)
        used.add(cover)
        if extras or not cover:
            folders = {item.filepath.parent for item in album.items()}
            used |= {_mark(folder / name) for folder in folders for name in extras}
            unsure |= folders if not cover else set()  # A player may show the picture that lies there.
    own, found, strange = (organizer_data_dir(), CONFIG_PATH.parent, *user_sources()), [], set()
    for place, folders, names in os.walk(library):
        folder = Path(place)
        folders[:] = [name for name in folders if not name.startswith(".") and name.casefold() not in OF_THE_SYSTEM and folder / name not in own]
        songs = {Path(name).stem for name in names if not name.startswith(".") and Path(name).suffix.lower() in AUDIO_EXTENSIONS | OTHER_SONGS}
        if songs and folder not in homes:
            strange.add(folder)
        for name in names:
            path = folder / name
            kind = path.suffix.lower()
            if not (name.startswith(".") or name.casefold() in OF_THE_SYSTEM or kind in AUDIO_EXTENSIONS | OTHER_SONGS | PLAYLISTS | INCOMPLETE_SUFFIXES
                    or path.stem in songs  # "Song.lrc" belongs to "Song.flac".
                    or folder in unsure and kind in PICTURES and path.stem.lower() in ("cover", "folder", "front")
                    or (mark := _mark(path)) is None or mark in used or kind == ".csv" and is_missing_list(path)):
                found.append(path)
    # The cover of an album in "CD 1" and "CD 2" lies above them.
    above = {folder.parent for folder in strange} - {library}
    return sorted(path for path in found if path.parent not in above and strange.isdisjoint(path.parents))


def clean(library: Path, library_db: Path, data_dir: Path, *, yes: bool, dry_run: bool) -> int:
    """Move the leftover files to the trash of the system."""
    from .importer import lock_library  # It needs `check`, which needs this module.
    if not yes and not dry_run:
        ask.need("use --yes, or --dry-run")
    lock = lock_library(library, library_db, data_dir)  # noqa: F841 (held until this process exits)
    records.data(dry_run=dry_run)
    if not (files := leftovers(library, library_db)):
        print("No leftover file is in the library.")
        return 0
    print(f"{'Would go' if dry_run else 'To go'} to the trash, they belong to nothing ({len(files)}):", *(f"  {path}" for path in files), sep="\n")
    if dry_run:
        records.data(removed=list(map(str, files)))
        return 0
    if not yes:
        ask.confirm(f"Move {len(files)} file(s) to the trash?", "use --yes", "Nothing removed.")
    for path in files:
        try:
            send2trash(path)
        except OSError as exc:  # The others go all the same.
            print(f"{path} cannot be moved to the trash: {exc}")
            records.problem("not removed", path, f"cannot be moved to the trash: {exc}")
    gone = [path for path in files if not path.exists()]
    records.data(removed=list(map(str, gone)))
    print(f"Moved to the trash: {len(gone)}.")
    return int(len(gone) < len(files))


def sound(path: Path) -> str | None:
    """A sum of the sound alone: tags, lyrics and the cover do not change it. None if it cannot be read."""
    try:
        if path.suffix.lower() == ".flac" and (md5 := MutagenFile(path).info.md5_signature):
            return f"{md5:032x}"
        result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-c", "copy", "-f", "md5", "-"],
                                capture_output=True, text=True, errors="replace")
    except Exception:  # mutagen raises many kinds, and ffmpeg may not be installed.
        return None
    return result.stdout.strip().removeprefix("MD5=") or None if not result.returncode else None


def sums_path(library_db: Path) -> Path:
    return library_db.with_suffix(".sums.json")


class Sums(Verdicts):
    """The sound of each song as the check found it first, kept in a JSON file: {path: {"sum", "added"}}.

    `added` is the date on which the song came into the library: with another one, groovedex has exchanged the song.
    """

    def foreign(self, path: Path, added: float, now: str | None) -> bool:
        """Whether another program changed the sound of `path`, which is `now`. A song that is new here is recorded."""
        entry = self.entries.get(str(path))
        if now is None or entry == {"sum": now, "added": added}:
            return False
        if entry and entry["added"] == added:
            return self._read().get(str(path)) == entry  # Else groovedex exchanged it since this check began.
        self.put(path, {"sum": now, "added": added})
        return False
