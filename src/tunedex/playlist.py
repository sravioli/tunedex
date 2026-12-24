"""`tunedex playlist`: an M3U8 playlist of library tracks, from an Exportify CSV of a Spotify playlist."""

from __future__ import annotations

import csv
import difflib
import io
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from beets.library import Library

from .text import norm_match, strip_edition

# Exportify has renamed some columns over the years: each field lists the names it has used.
COLUMNS = {
    "title": ("Track Name",),
    "artists": ("Artist Name(s)", "Artist Name"),
    "album": ("Album Name",),
    "duration": ("Duration (ms)", "Track Duration (ms)"),
    "isrc": ("ISRC",),
    "uri": ("Track URI",),
}
# " - Remastered 2011", " - 2011 Remaster" and "(feat. X)" are not part of the song's title.
# Spotify's " - 2012 Remaster", " - Album Version (Edited)", " - Radio Edit": the same song as the library's plain title.
VERSION_SUFFIX = re.compile(r"\s+-\s+(?:(?:\d{4}\s+)?remaster(?:ed)?|album version|edited|clean|radio (?:edit|version|mix))\b.*$",
                            re.IGNORECASE)
FEATURING = re.compile(r"\s*[(\[](?:feat|ft|with)\.?\s[^)\]]*[)\]]", re.IGNORECASE)
CLOSE_TITLE = 0.85  # difflib ratio for a title that differs only a little (punctuation, a word).
MAX_DURATION_GAP = 5.0  # Seconds: a close title must also have about the same length.


@dataclass
class Wanted:
    title: str
    artists: list[str]
    album: str
    duration: float | None
    isrc: str
    uri: str = ""  # spotify:track:ID
    link: str = ""  # Web page of a track without a Spotify URI (MusicBrainz, for `tunedex missing`).
    # For a song that replaces a suspect track of the library:
    since: float = 0  # When that track was added: an older download is not the new copy.
    suspect: tuple[int, int] | None = None  # Its bit depth and sample rate.

    def __str__(self) -> str:
        return f"{', '.join(self.artists)} - {self.title} ({self.album})"


@dataclass
class Track:
    title: str
    artist: str  # Track and album artist together, normalized.
    album: str
    duration: float
    isrcs: set[str]
    path: Path
    quality: tuple[int, int]  # Bit depth, sample rate.


def title_key(title: str) -> str:
    return norm_match(strip_edition(FEATURING.sub("", VERSION_SUFFIX.sub("", title))))


def search_words(*values: str) -> str:
    """The words to search a file-sharing network for: it matches them against file names, which
    rarely have the guests, the edition or the same punctuation ("Hearts/Wires")."""
    return " ".join(re.sub(r"[\W_]+", " ", strip_edition(FEATURING.sub("", VERSION_SUFFIX.sub("", value)))) for value in values).strip()


def read_exportify(path: Path) -> list[Wanted]:
    """The tracks of an Exportify CSV, in playlist order."""
    with path.open(newline="", encoding="utf-8-sig") as csv_file:
        reader = csv.DictReader(csv_file)
        fields = reader.fieldnames or []
        columns = {key: next((name for name in names if name in fields), None) for key, names in COLUMNS.items()}
        if not columns["title"] or not columns["artists"]:
            raise ValueError(f"{path} is not an Exportify CSV: it has no 'Track Name' and 'Artist Name(s)' column")
        tracks = []
        for row in reader:
            def get(key: str, row=row) -> str:
                return (row.get(columns[key]) or "").strip() if columns[key] else ""
            if not get("title"):
                continue
            duration = get("duration")
            tracks.append(Wanted(
                title=get("title"),
                # Exportify joins artists with ";": "Tyler, The Creator" stays one artist.
                artists=[artist.strip() for artist in get("artists").split(";") if artist.strip()],
                album=get("album"),
                duration=int(duration) / 1000 if duration.isdigit() else None,
                isrc=get("isrc").upper(),
                uri=get("uri"),
            ))
    return tracks


def library_tracks(library: Path, library_db: Path) -> list[Track]:
    """Every track of the beets database whose file exists."""
    tracks = []
    for item in Library(str(library_db), directory=str(library)).items():
        path = Path(os.fsdecode(item.path))
        if path.is_file():
            tracks.append(Track(
                title=item.title, artist=norm_match(f"{item.artist} {item.albumartist}"), album=item.album,
                duration=item.length, isrcs={isrc.strip().upper() for isrc in (item.get("isrc") or "").split(";") if isrc.strip()},
                path=path, quality=(item.bitdepth or 0, item.samplerate or 0),
            ))
    return tracks


def same_artist(wanted: Wanted, track: Track) -> bool:
    return any(norm_match(artist) and norm_match(artist) in track.artist for artist in wanted.artists)


def close_duration(wanted: Wanted, track: Track) -> bool:
    return wanted.duration is None or abs(wanted.duration - track.duration) <= MAX_DURATION_GAP


def best(wanted: Wanted, candidates: list[Track]) -> Track:
    """The same album first, then the best quality, then the closest length."""
    album = norm_match(strip_edition(wanted.album))
    return min(candidates, key=lambda track: (
        norm_match(strip_edition(track.album)) != album,
        tuple(-value for value in track.quality),
        abs((wanted.duration or track.duration) - track.duration),
    ))


def match(wanted: list[Wanted], tracks: list[Track]) -> list[tuple[Wanted, Track | None, str]]:
    """Each wanted track with its library track (or None) and how it matched: isrc, title or close title."""
    by_isrc: dict[str, list[Track]] = {}
    by_title: dict[str, list[Track]] = {}
    for track in tracks:
        for isrc in track.isrcs:
            by_isrc.setdefault(isrc, []).append(track)
        by_title.setdefault(title_key(track.title), []).append(track)

    results = []
    for song in wanted:
        if song.isrc in by_isrc:
            results.append((song, best(song, by_isrc[song.isrc]), "isrc"))
            continue
        key = title_key(song.title)
        candidates = [track for track in by_title.get(key, []) if same_artist(song, track)]
        if candidates:
            results.append((song, best(song, candidates), "title"))
            continue
        close = [track for close_key in difflib.get_close_matches(key, by_title, n=5, cutoff=CLOSE_TITLE)
                 for track in by_title[close_key] if same_artist(song, track) and close_duration(song, track)]
        results.append((song, best(song, close), "close title") if close else (song, None, ""))
    return results


def m3u8_text(output: Path, name: str, matched: list[tuple[Wanted, Track]]) -> str:
    """An extended M3U8 with paths relative to its own folder, as Namida reads them."""
    lines = ["#EXTM3U", f"#PLAYLIST:{name}"]
    for song, track in matched:
        lines.append(f"#EXTINF:{round(track.duration)},{', '.join(song.artists)} - {song.title}")
        lines.append(os.path.relpath(track.path, output.parent))
    return "\n".join(lines) + "\n"


def m3u8_entries(text: str, folder: Path) -> dict[Path, str]:
    """Each track of an M3U8 (its resolved path) with its #EXTINF label, in order."""
    entries: dict[Path, str] = {}
    label = ""
    for line in text.splitlines():
        if line.startswith("#EXTINF:"):
            label = line.partition(",")[2]
        elif line.strip() and not line.startswith("#"):
            entries[(folder / line).resolve()] = label or line
            label = ""
    return entries


def playlist_changes(old_text: str, new_text: str, folder: Path) -> tuple[list[str], list[str]]:
    """The tracks the new playlist adds and removes, by their labels."""
    old, new = m3u8_entries(old_text, folder), m3u8_entries(new_text, folder)
    return [label for path, label in new.items() if path not in old], [label for path, label in old.items() if path not in new]


def playlist_name(csv_path: Path) -> str:
    """The playlist name from the CSV's file name, without a browser's " (1)" for a second download."""
    return re.sub(r"\s*\(\d+\)$", "", csv_path.stem).replace("_", " ")


def spotify_link(uri: str) -> str | None:
    """https://open.spotify.com/track/ID for a spotify:track:ID URI; None for a local file or an episode."""
    kind, _, track_id = uri.removeprefix("spotify:").partition(":")
    return f"https://open.spotify.com/track/{track_id}" if kind == "track" and track_id else None


def write_missing_links(path: Path, missing: list[Wanted]) -> bool:
    """Write the Spotify links of the missing tracks, to paste into a Spotify playlist.

    With nothing missing, an older list of tunedex is removed. Returns whether it wrote one.
    """
    links = [link for link in map(spotify_link, (song.uri for song in missing)) if link]
    if not links:
        if is_missing_list(path):
            path.unlink()
        return False
    write_atomically(path, "\n".join(links) + "\n")
    return True


def is_missing_list(path: Path) -> bool:
    """Whether `path` is a list that tunedex wrote: only that one may be removed."""
    try:
        first, *rest = path.read_text(encoding="utf-8").splitlines() or [""]
    except (OSError, UnicodeDecodeError):
        return False
    web = ("https://open.spotify.com/track/", "https://musicbrainz.org/recording/")
    if first == ",".join(names[0] for names in COLUMNS.values()):
        return True
    songs = rest if first == "#EXTM3U" else [first, *rest]
    return any(line.startswith(web) for line in songs) and all(line.startswith((*web, "#EXTINF:")) for line in songs)


def missing_text(path: Path, missing: list[Wanted]) -> str:
    """The missing tracks as an M3U (.m3u, .m3u8: one web link per track) or else as a CSV
    with Exportify's columns, so `tunedex playlist` reads it too."""
    if path.suffix.lower() in (".m3u", ".m3u8"):
        lines = ["#EXTM3U"]
        for song in missing:
            if location := spotify_link(song.uri) or song.link:
                seconds = -1 if song.duration is None else round(song.duration)
                lines += [f"#EXTINF:{seconds},{', '.join(song.artists)} - {song.title}", location]
        return "\n".join(lines) + "\n"
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(names[0] for names in COLUMNS.values())
    writer.writerows([song.title, ";".join(song.artists), song.album,
                      "" if song.duration is None else round(song.duration * 1000), song.isrc, song.uri]
                     for song in missing)
    return text.getvalue()


def write_missing(path: Path, missing: list[Wanted]) -> bool:
    """Write the missing tracks (see missing_text). With nothing missing, an older list
    of tunedex is removed. Returns whether it wrote one."""
    if not missing:
        if is_missing_list(path):
            path.unlink()
        return False
    write_atomically(path, missing_text(path, missing))
    return True


def write_atomically(output: Path, text: str) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(output)  # Never leave a half-written playlist.


def confirm_update(output: Path, old_text: str, new_text: str, assume_yes: bool) -> bool:
    """Show what an update changes and ask before replacing an existing playlist."""
    added, removed = playlist_changes(old_text, new_text, output.parent)
    print(f"{output.name} already exists: {len(added)} track(s) to add, {len(removed)} to remove"
          f"{' (and a new order)' if not added and not removed else ''}.")
    for sign, entries in (("+", added), ("-", removed)):
        for entry in entries:
            print(f"  {sign} {entry}")
    sys.stdout.flush()
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        print("Not replaced: run with --yes to update it without asking.", file=sys.stderr)
        return False
    try:
        return input("Update the playlist? [Y/n] ").strip().lower() in ("", "y", "yes")
    except EOFError:
        return False


EXPORTIFY_URL = "https://exportify.net"
# A browser writes the download to one of these, then renames it to the CSV.
# Firefox also creates the CSV itself, empty, when the download starts.
IN_PROGRESS_SUFFIXES = (".part", ".crdownload")


def downloads_folder() -> Path:
    """The desktop's download folder (XDG user dirs), or ~/Downloads."""
    if shutil.which("xdg-user-dir"):
        folder = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True).stdout.strip()
        if folder and Path(folder).is_dir():
            return Path(folder)
    return Path.home() / "Downloads"


def finished_downloads(folder: Path, since: float) -> dict[Path, int]:
    """CSVs that appeared in `folder` after `since`, with their sizes, that no browser is still writing."""
    found = {}
    for path in folder.glob("*.csv"):
        try:
            stat = path.stat()
        except FileNotFoundError:  # Renamed or deleted since glob listed it.
            continue
        if (stat.st_mtime >= since and stat.st_size > 0
                and not any(path.with_name(path.name + suffix).exists() for suffix in IN_PROGRESS_SUFFIXES)):
            found[path] = stat.st_size
    return found


def wait_for_export(folder: Path) -> Path:
    """Open Exportify in the browser and return the first CSV downloaded into `folder`."""
    since = time.time() - 1
    print(f"Opening {EXPORTIFY_URL}: sign in with Spotify and export the playlist (not \"Export All\").\n"
          f"Waiting for the CSV in {folder} (Ctrl+C to stop)...", flush=True)
    webbrowser.open_new_tab(EXPORTIFY_URL)
    sizes: dict[Path, int] = {}
    while True:
        found = finished_downloads(folder, since)
        # The same size twice, a second apart: the browser has finished writing it.
        done = [path for path, size in found.items() if sizes.get(path) == size]
        if done:
            print(f"Downloaded: {done[0].name}\n", flush=True)
            return done[0]
        sizes = found
        time.sleep(1)


def run(csv_path: Path | None, library: Path, library_db: Path, output: Path | None, name: str | None,
        assume_yes: bool = False) -> int:
    csv_path = csv_path or wait_for_export(downloads_folder())
    try:
        wanted = read_exportify(csv_path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"Cannot read {csv_path}: {exc}", file=sys.stderr)
        return 2
    name = name or playlist_name(csv_path)
    output = output or library / f"{name}.m3u8"
    results = match(wanted, library_tracks(library, library_db))
    matched = [(song, track) for song, track, _ in results if track]

    close = [(song, track) for song, track, how in results if how == "close title"]
    if close:
        print(f"Matched by a similar title ({len(close)}), check these:")
        for song, track in close:
            print(f"  {song}\n    -> {os.path.relpath(track.path, library)}")

    text = m3u8_text(output, name, matched)
    old_text = output.read_text(encoding="utf-8", errors="replace") if output.exists() else None
    if old_text == text:
        status = "already up to date"
    elif old_text is not None and not confirm_update(output, old_text, text, assume_yes):
        status = "left unchanged"
    else:
        try:
            write_atomically(output, text)
        except OSError as exc:
            print(f"Cannot write {output}: {exc}", file=sys.stderr)
            return 2
        status = "updated" if old_text is not None else "created"

    missing = [song for song, track, _ in results if not track]
    print(f"\nPlaylist {status}: {output}\n{len(matched)} of {len(wanted)} track(s) found in the library.",
          flush=True)
    if missing:
        print(f"\nWARNING: {len(missing)} track(s) are not in the library:", file=sys.stderr)
        for song in missing:
            print(f"  {song}", file=sys.stderr)
    # Next to the CSV, not in the library: it must not be copied to the phone with the music.
    links_path = csv_path.with_name(f"{name} - missing.txt")
    try:
        if write_missing_links(links_path, missing):
            print(f"\nSpotify links of the missing tracks: {links_path}\n"
                  "Copy them all and paste them into an empty playlist in the Spotify desktop app.")
        for suffix in ("csv", "m3u8"):
            if write_missing(path := csv_path.with_name(f"{name} - missing.{suffix}"), missing):
                print(f"The missing tracks as {suffix.upper()}: {path}")
    except OSError as exc:
        print(f"Cannot write the list of missing tracks: {exc}", file=sys.stderr)
    return 0
