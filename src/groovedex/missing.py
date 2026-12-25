"""`groovedex download --list`: the tracks missing from the library's albums, from MusicBrainz."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from beets.library import Library

from . import fingerprint as fingerprints
from . import records
from .config import BEET, Failed, added_since, write_whole
from .playlist import Wanted, missing_text, song_data, title_key, write_missing
from .strays import LENGTH_GAP, Track
from .text import is_live, version_kind

# `beet missing` fields: "album name\ttrack\ttitle\tartist\talbum\tm:ss\trecording ID\talbum artist\t
# disambiguation\trelease types". group_missing reads the first three, missing_songs seven.
FORMAT = ("$albumartist - $album\t$track\t$title\t$artist\t$album\t$length\t$mb_trackid\t$albumartist\t"
          "$trackdisambig\t$albumtypes")


def group_missing(beet_missing_output: str) -> list[str]:
    """Console lines from `beet missing` rows "album\ttrack\ttitle[\t...]", one block per album."""
    albums: dict[str, list[str]] = {}
    for row in beet_missing_output.splitlines():
        album, track, title = (row.split("\t") + ["", ""])[:3]
        if album and title:
            albums.setdefault(album, []).append(f"    {track}. {title}")
    lines = []
    for album, tracks in sorted(albums.items()):
        lines += [f"  {album} ({len(tracks)} missing):", *tracks]
    return lines


def seconds(length: str) -> float:
    """Seconds of a beets "m:ss" or "h:mm:ss" length; 0 if it is not one."""
    return sum(int(part) * 60 ** i for i, part in enumerate(reversed(length.split(":"))) if part.isdigit())


def missing_songs(beet_missing_output: str) -> list[Wanted]:
    """The tracks of `beet missing` rows in FORMAT, for a CSV or an M3U."""
    songs = []
    for row in beet_missing_output.splitlines():
        fields = row.split("\t")
        if len(fields) >= 7 and fields[2]:
            _, _, title, artist, album, length, recording = fields[:7]
            link = f"https://musicbrainz.org/recording/{recording}" if recording else ""
            songs.append(Wanted(title, [artist], album, seconds(length) or None, "", link=link))
    return songs


def leave_out(beet_missing_output: str, items, *, live: bool = False, fingerprint: bool = True,
              keep: str | None = None, lookup=fingerprints.recordings) -> tuple[str, list[str]]:
    """Drop from `beet missing` rows the tracks the library already has under another album,
    and live tracks unless `live`. Returns the rows kept and a line for each one dropped.

    A track is in the library when one of `items` is its MusicBrainz recording, or, with
    keep (a text.VERSIONS kind), when the library has the song in that version. Else, a
    track of the same album artist, title and version (explicit, clean, radio) is looked up
    on AcoustID (`lookup`), which says whether its audio is that recording; when AcoustID does
    not know it (or with fingerprint off), a length within LENGTH_GAP decides.
    """
    albums_by_recording = {item.mb_trackid: item.album for item in items if item.mb_trackid}
    by_artist: dict[str, list] = {}
    for item in items:
        by_artist.setdefault(item.albumartist.casefold(), []).append(item)
    known: dict[str, set[str] | None] = {}

    def already_have(title: str, length: float, recording: str, album_artist: str, disambiguation: str) -> str | None:
        if recording in albums_by_recording:
            return f"same recording in {albums_by_recording[recording]}"
        version = version_kind(title, disambiguation)
        songs = [item for item in by_artist.get(album_artist.casefold(), []) if title_key(item.title) == title_key(title)]
        if keep and version != keep:
            for item in songs:
                if version_kind(item.title, item.trackdisambig) == keep:
                    return f"you have the {keep} version in {item.album}"
        candidates = [item for item in songs if version_kind(item.title, item.trackdisambig) == version]
        answered = False
        for item in candidates if fingerprint else []:
            path = os.fsdecode(item.path)
            if path not in known:
                known[path] = lookup(Path(path))
            if known[path] is not None:
                answered = True
                if recording in known[path]:
                    return f"same audio in {item.album}, by AcoustID"
        if answered:  # AcoustID knows these files and none is this recording: another version.
            return None
        for item in candidates:
            if length and abs(item.length - length) <= LENGTH_GAP:
                return f"same title and length in {item.album}"
        return None

    kept, dropped = [], []
    for row in beet_missing_output.splitlines():
        fields = row.split("\t")
        if len(fields) < 10:
            kept.append(row)
            continue
        name, _, title, _, _, length, recording, album_artist, disambiguation, release_types = fields[:10]
        if not live and is_live(title, disambiguation, release_types):
            dropped.append(f"  {name}: {title} (live)")
        elif reason := already_have(title, seconds(length), recording, album_artist, disambiguation):
            dropped.append(f"  {name}: {title} ({reason})")
        else:
            kept.append(row)
    return "\n".join(kept), dropped


def missing_by_album(config_path: Path, album_ids: list[int]) -> dict[int, list[Track]]:
    """The tracks that library albums lack, from MusicBrainz. An album it could not look up is left out."""
    query = [word for album_id in album_ids for word in (",", f"id:{album_id}")][1:]
    result = subprocess.run(
        [*BEET, "-c", str(config_path), "-p", "musicbrainz,missing", "missing", "-f",
         "$album_id\t$track\t$length\t$title", *query], capture_output=True, text=True)
    albums: dict[int, list[Track]] = {}
    for row in result.stdout.splitlines():
        album_id, number, length, title = (row.split("\t", 3) + [""] * 4)[:4]
        if album_id.isdigit() and title:
            albums.setdefault(int(album_id), []).append(
                Track(1, int(number) if number.isdigit() else 0, 0, title, seconds(length)))
    if result.returncode == 0 and "Error" not in result.stderr:
        for album_id in album_ids:  # Looked up, and MusicBrainz lists nothing more.
            albums.setdefault(album_id, [])
    return albums


def print_missing_tracks(config_path: Path, library: Path, library_db: Path, since: float | None = None,
                         output: Path | None = None, record: Path | None = None, *, live: bool = False, fingerprint: bool = True,
                         keep: str | None = None) -> int:
    """List, from MusicBrainz, the tracks missing from the albums added since `since`
    (default: every album of the library); also write them to `output` (CSV, or M3U by its
    extension) if given. Tracks the library has under another album, and live tracks
    unless `live`, are left out. `record`: the library's own list (config.missing_list), there also when it is empty."""
    query = [added_since(since)] if since else []
    which = "the albums just added" if since else "the library's albums"
    print(f"\nLooking up the tracks missing from {which}...", flush=True)
    # -p: only these plugins, so no lyrics, art or ReplayGain plugin runs.
    result = subprocess.run(
        [*BEET, "-c", str(config_path), "-p", "musicbrainz,missing", "missing", "-f", FORMAT, *query],
        capture_output=True, text=True,
    )
    if result.returncode or "Error" in result.stderr:  # beets exits with 0 when MusicBrainz is down.
        raise Failed(f"could not list the missing tracks: {result.stderr.strip()}")
    rows, dropped = leave_out(result.stdout, Library(str(library_db), directory=str(library)).items(),
                              live=live, fingerprint=fingerprint, keep=keep)
    if dropped:
        print(f"\nLeft out ({len(dropped)}): already in the library under another album, or live:")
        print("\n".join(dropped))
    songs = missing_songs(rows)
    records.data(songs=[song_data(song) for song in songs])
    if record:
        try:
            write_whole(record, missing_text(record, songs))
        except OSError as exc:
            raise Failed(f"cannot write {record}: {exc}") from exc
    lines = group_missing(rows)
    print(f"\nAlbums with missing tracks, to buy them ({sum(not line.startswith('    ') for line in lines)}):"
          if lines else f"None of {which} is missing tracks.")
    print("\n".join(lines))
    if output:
        try:
            if write_missing(output, songs):
                print(f"\nThe missing tracks: {output}")
        except OSError as exc:
            raise Failed(f"cannot write {output}: {exc}") from exc
    return 0
