"""Folders that fill holes: songs of an album that arrived in another folder, or later."""

from __future__ import annotations

import json
import os
from contextlib import suppress
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

from beets.importer.state import ImportState
from beets.library import Library
from mediafile import MediaFile, UnreadableFileError

from .config import write_whole
from .playlist import title_key
from .scan import audio_files, is_video, is_zip
from .text import is_live, norm_match, strip_edition, version_kind


class Track(NamedTuple):
    disc: int
    number: int  # 0: no track number.
    total: int  # Tracks on the disc by the tags; 0 if they do not say.
    title: str
    seconds: float = 0


@dataclass
class Album:
    """An album folder of a source, or an album of the library."""
    artist: str
    name: str
    tracks: list[Track]
    path: Path | None = None  # Source folders only.
    release: str = ""  # MusicBrainz release ID, for a folder by its tags.
    id: int = 0  # Library albums only.
    albums: int = 1  # How many albums the tags of a folder name.

    @property
    def key(self) -> tuple[str, str]:
        return norm_match(self.artist), norm_match(strip_edition(self.name) or self.name)

    def discs(self) -> dict[int, tuple[set[int], int]]:
        """Per disc: the track numbers here, and how many tracks it should have."""
        discs: dict[int, tuple[set[int], int]] = {}
        for track in self.tracks:
            if track.number:
                numbers, total = discs.get(track.disc, (set(), 0))
                discs[track.disc] = (numbers | {track.number}, max(total, track.total, track.number))
        return discs

    def holes(self) -> list[tuple[int, int]]:
        """The (disc, track number) pairs that are missing, as far as the tags tell."""
        return [(disc, number) for disc, (numbers, total) in sorted(self.discs().items())
                for number in range(1, total + 1) if number not in numbers]

    def expected(self) -> int:
        return max(len(self.tracks), sum(total for _, total in self.discs().values()))


def read_folder(path: Path) -> Album:
    """An album folder by its tags. The most common artist and album name count."""
    if is_zip(path):  # Closed until its import. Bandcamp names it "Artist - Album.zip".
        artist, name = path.stem.split(" - ", 1) if " - " in path.stem else ("", path.stem)
        return Album(artist, name, [], path)
    artists, names, releases, tracks, albums = [], [], [], [], set()
    for file in sorted(audio_files(path)):
        if is_video(file):
            continue  # beetsplug/no_videos.py leaves it out of the import.
        try:
            tags = MediaFile(file)
        except (UnreadableFileError, OSError):
            continue  # beets reports it when it reads the folder.
        artists.append(tags.albumartist or tags.artist or "")
        names.append(tags.album or "")
        albums.add((artists[-1], names[-1]))  # As beets groups them, with --by-tags.
        tracks.append(Track(tags.disc or 1, tags.track or 0, tags.tracktotal or 0, tags.title or file.stem,
                            tags.length or 0))
        releases.append(tags.mb_albumid or "")
    def common(values: list[str]) -> str:
        return max(values, key=values.count, default="")
    return Album(common(artists), common(names), tracks, path, common(releases), albums=len(albums))


def known_folder(path: Path) -> Album:
    """`read_folder`, read again only if a file has changed."""
    stamps = []
    for file in audio_files(path):
        with suppress(OSError):
            stat = file.stat()
            stamps.append((str(file), stat.st_mtime_ns, stat.st_size))
    album = _known_folder(path, tuple(sorted(stamps)))
    return replace(album, tracks=list(album.tracks))  # The caller changes it.


@lru_cache(maxsize=1000)
def _known_folder(path: Path, stamps: tuple) -> Album:
    return read_folder(path)


def library_albums(library_db: Path, library: Path) -> list[Album]:
    """Only the columns that an Album needs: beets would make an object of every song, which takes seconds in a large library."""
    if not library_db.exists():
        return []
    with Library(str(library_db), directory=str(library)).transaction() as database:
        albums = {row["id"]: Album(row["albumartist"] or "", row["album"] or "", [], release=row["mb_albumid"] or "", id=row["id"])
                  for row in database.query("SELECT id, albumartist, album, mb_albumid FROM albums ORDER BY albumartist, album, id")}
        for row in database.query("SELECT album_id, path, disc, track, tracktotal, title, length FROM items ORDER BY disc, track, id"):
            path = Path(os.fsdecode(row["path"]))  # beets keeps the paths inside the library without its folder.
            # A path outside the library: an import was cut off before it copied that song.
            if (album := albums.get(row["album_id"])) and (not path.is_absolute() or path.is_relative_to(library)):
                album.tracks.append(Track(row["disc"] or 1, row["track"] or 0, row["tracktotal"] or 0, row["title"] or "", row["length"] or 0.0))
    return [album for album in albums.values() if album.tracks]


def library_songs(library_db: Path, library: Path) -> list[SimpleNamespace]:
    """The songs with what the lists of missing, suspect and downloaded songs need, read like `library_albums`.
    `group`: the MusicBrainz release group of the album."""
    if not library_db.exists():
        return []
    with Library(str(library_db), directory=str(library)).transaction() as database:
        groups = {row["id"]: row["mb_releasegroupid"] or "" for row in database.query("SELECT id, mb_releasegroupid FROM albums")}
        vinyl = {row["entity_id"] for row in database.query("SELECT entity_id FROM item_attributes WHERE key = 'vinyl' AND value != ''")}
        return [SimpleNamespace(
            title=row["title"] or "", artist=row["artist"] or "", albumartist=row["albumartist"] or "", album=row["album"] or "",
            comp=bool(row["comp"]), length=row["length"] or 0.0, added=row["added"] or 0.0, format=row["format"] or "",
            bitdepth=row["bitdepth"] or 0, samplerate=row["samplerate"] or 0, bitrate=row["bitrate"] or 0,
            filepath=library / os.fsdecode(row["path"]), vinyl=row["id"] in vinyl, group=groups.get(row["album_id"], ""))
            for row in database.query("SELECT id, album_id, path, title, artist, albumartist, album, comp, length, added, format, bitdepth, "
                                      "samplerate, bitrate FROM items")]


def album_for(folder: Album, albums: list[Album]) -> Album | None:
    """The album `folder` belongs to: the same release, or the same artist and name, edition marks
    aside. Of several, the one of the same release, then of exactly its name, then one whose holes its track
    numbers fit, then the largest."""
    numbers = {(track.disc, track.number) for track in folder.tracks}
    same = [album for album in albums if folder.release and album.release == folder.release
            or album.key == folder.key and all(folder.key)]
    return max(same, key=lambda album: (bool(folder.release) and album.release == folder.release,
                                        norm_match(album.name) == norm_match(folder.name),
                                        len(numbers & set(album.holes())), len(album.tracks)), default=None)


def other_songs(tracks, album_tracks) -> bool:
    """Whether these are the tracks of another album that happens to have the same name:
    other songs at the same track numbers. One song says too little."""
    return (len(tracks) > 1
            and not {title_key(t.title) for t in tracks} & {title_key(t.title) for t in album_tracks}
            and bool({(t.disc, t.number) for t in tracks} & {(t.disc, t.number) for t in album_tracks}))


def fills(folder: Album, album: Album) -> bool:
    """Whether `folder` holds songs for `album`, rather than being another copy or edition of it."""
    if other_songs(folder.tracks, album.tracks):
        return False
    if folder.holes():
        return True
    if (len(folder.tracks) == 1 and not folder.tracks[0].total
            and title_key(folder.tracks[0].title) != title_key(strip_edition(folder.name))):
        return True  # Track 1 without a track total has no hole before it. A single has the name of its song.
    if album.holes() and len(folder.tracks) <= album.expected():
        return True
    return not {title_key(t.title) for t in folder.tracks} & {title_key(t.title) for t in album.tracks}


@dataclass
class Plan:
    normal: list[Album] = field(default_factory=list)
    incomplete: list[Album] = field(default_factory=list)  # Have holes that a stray may fill.
    strays: list[Album] = field(default_factory=list)  # Import last, against the release of their album.


def plan(folders: list[Album], library: list[Album], force: bool = False) -> Plan:
    """Sort source folders by how to import them.

    The largest folder of an album is the album, and the others that fill it are strays; a
    folder that fills an album of the library is a stray too. With `force`, a folder as large
    as its library album replaces it, as before.
    """
    result = Plan()
    albums: list[Album] = list(library)
    brought: dict[Path | None, set[str]] = {}  # The titles that strays have for each album.
    for folder in sorted(folders, key=lambda f: (-len(f.tracks), f.path is not None and f.path.is_file(), str(f.path))):  # A folder before a loose song.
        album = album_for(folder, albums)
        if album and force and album.id and len(folder.tracks) >= len(album.tracks):
            album = None
        if album and fills(folder, album):
            result.strays.append(folder)
            brought.setdefault(album.path, set()).update(title_key(track.title) for track in folder.tracks)
        else:
            albums.append(folder)
            result.normal.append(folder)
    result.incomplete = [f for f in result.normal if f.path in brought and (
        f.holes() or brought[f.path] - {title_key(track.title) for track in f.tracks})]
    result.normal = [f for f in result.normal if f not in result.incomplete]
    # In the order of the source, as beets asks about them one by one.
    for group in (result.normal, result.incomplete, result.strays):
        group.sort(key=lambda f: str(f.path))
    return result


LENGTH_GAP = 2.0  # Seconds: the same track on two releases differs by about 1 s at most.


def maybe_songs_of(folder: Album, albums: list[Album]) -> list[Album]:
    """The albums of the same artist with enough holes for all of `folder`: songs downloaded one
    by one often carry the name of their single instead of the album."""
    return [album for album in albums if album is not folder and album.key[0] == folder.key[0] and folder.key[0]
            and 0 < len(folder.tracks) <= len(album.holes()) and len(folder.tracks) < len(album.tracks)]


def all_in(folder: Album, tracks: list[Track], gap: float) -> bool:
    """Whether every song of `folder` is one of `tracks`: same title, version and length."""
    def same(song: Track, other: Track) -> bool:
        return (title_key(song.title) == title_key(other.title) and version_kind(song.title) == version_kind(other.title)
                and is_live(song.title) == is_live(other.title)
                and 0 < min(song.seconds, other.seconds) and abs(song.seconds - other.seconds) <= gap)
    return bool(folder.tracks) and all(any(same(song, other) for other in tracks) for song in folder.tracks)


def album_missing(folder: Album, missing: dict[int, list[Track]]) -> int:
    """The ID of the album that lacks every song of `folder`, or 0. A single with a B-side is a release of its own."""
    return next((album for album, holes in missing.items() if all_in(folder, holes, LENGTH_GAP)), 0)


def copies(folder: Album, album: Album) -> bool:
    """Whether `folder` holds other copies of songs that its `album` has. The name of the album fits already,
    so the lengths may differ more: a suspect file may be cut."""
    return all_in(folder, album.tracks, 5)


# beets remembers which folders it imported, not their files: a folder that gets more songs
# later would never be read again. So groovedex records the files next to that history.

def read_contents(record: Path) -> dict[str, list[str]]:
    try:
        return json.loads(record.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def folder_files(folder: Path) -> list[str]:
    folder = folder.resolve()
    return sorted(str(path.relative_to(folder)) for path in audio_files(folder) if path.is_relative_to(folder))


def write_contents(record: Path, contents: dict[str, list[str]]) -> None:
    """Add the files of imported folders to `record`; files moved away since stay recorded."""
    known = read_contents(record)
    for folder, files in contents.items():
        known[folder] = sorted({*known.get(folder, ()), *files})
    write_whole(record, json.dumps(known, indent=0))


def grown(contents: dict[str, list[str]], record: dict[str, list[str]]) -> list[Path]:
    """Folders with files that were not there when they were imported. A folder without a
    record (imported by an older groovedex) counts as unchanged."""
    return [Path(folder) for folder, files in contents.items()
            if folder in record and set(files) - set(record[folder])]


def remember(statefile: Path, folders: list[Path]) -> None:
    """Add `folders` to beets' history: with --force it does not do so itself."""
    if directories := {folder if folder.is_file() else file.parent for folder in folders for file in audio_files(folder)}:
        with ImportState(path=os.fsencode(statefile)) as state:
            state.taghistory |= {(os.fsencode(directory),) for directory in directories}


def forget(statefile: Path, folders: list[Path]) -> None:
    """Take `folders` out of beets' history, so that it imports them again."""
    if not folders or not statefile.exists():
        return
    with ImportState(path=os.fsencode(statefile)) as state:
        state.taghistory = {
            paths for paths in state.taghistory
            if not any(path == folder or path.parent == folder
                       for path in map(Path, map(os.fsdecode, paths)) for folder in folders)
        }
