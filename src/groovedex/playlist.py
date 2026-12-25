"""`groovedex playlist`: an M3U8 playlist of library tracks, from an Exportify CSV of a Spotify playlist."""

from __future__ import annotations

import csv
import difflib
import io
import os
import re
import sys
import time
import webbrowser
from collections.abc import Callable, Iterable
from contextlib import redirect_stdout, suppress
from dataclasses import dataclass
from pathlib import Path

import platformdirs
from beets.library import Item, Library

from . import ask, query, records
from .config import Failed, write_whole
from .fields import open_library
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
    link: str = ""  # Web page of a track without a Spotify URI: MusicBrainz.
    # For a song that replaces a suspect track of the library:
    since: float = 0  # When that track was added: an older download is not the new copy.
    suspect: tuple[int, int] | None = None  # Its bit depth and sample rate.
    recording: str = ""  # MusicBrainz ID.

    def __str__(self) -> str:
        return f"{', '.join(self.artists)} - {self.title} ({self.album})"


def song_id(song: Wanted) -> str:
    """What `--only` and the page call a song."""
    return " / ".join((next(iter(song.artists), ""), song.album, song.title))


def song_data(song: Wanted) -> dict:
    """A song for programs."""
    return {"id": song_id(song), "artist": ", ".join(song.artists), "album": song.album, "title": song.title, "seconds": song.duration}


def as_wanted(song: dict) -> Wanted:
    """The song of a `song_data`. Its first artist is in the ID, so a comma in that name does no harm."""
    first = song["id"].removesuffix(f" / {song['album']} / {song['title']}")
    others = song["artist"].removeprefix(first).split(", ")
    return Wanted(song["title"], [first, *filter(None, others)], song["album"], song["seconds"], "")


def found_data(results: list[tuple[Wanted, Track | None, str]]) -> list[dict]:
    """The songs that the library has, for programs: with their number there, and how they were found."""
    return [song_data(song) | {"item": track.item, "how": how} for song, track, how in results if track]


@dataclass
class Track:
    title: str
    artist: str  # Track and album artist together, normalized.
    album: str
    duration: float
    isrcs: set[str]
    path: Path
    quality: tuple[int, int]  # Bit depth, sample rate.
    recording: str = ""  # MusicBrainz ID.
    item: int = 0  # Its number in the library.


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
                path=path, quality=(item.bitdepth or 0, item.samplerate or 0), recording=item.mb_trackid or "", item=item.id,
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
    """Each wanted track with its library track (or None) and how it matched: recording, isrc, title or close title."""
    by_recording: dict[str, list[Track]] = {}
    by_isrc: dict[str, list[Track]] = {}
    by_title: dict[str, list[Track]] = {}
    for track in tracks:
        by_recording.setdefault(track.recording, []).append(track)
        for isrc in track.isrcs:
            by_isrc.setdefault(isrc, []).append(track)
        by_title.setdefault(title_key(track.title), []).append(track)

    results = []
    for song in wanted:
        if song.recording and song.recording in by_recording:
            results.append((song, best(song, by_recording[song.recording]), "recording"))
            continue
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


def change_lines(path: Path, now: Callable[[Path], Path | None]) -> None:
    """Change the paths in an M3U file for which `now` knows another one. All other bytes stay."""
    old = path.read_bytes()
    lines = os.fsdecode(old).split("\n")
    for number, line in enumerate(lines):
        name = line.removesuffix("\r")
        if name.strip() and not name.startswith(("#", "\ufeff")) and (song := now(Path(os.path.normpath(path.parent / name)))):
            lines[number] = (str(song) if os.path.isabs(name) else os.path.relpath(song, path.parent)) + line[len(name):]
    if (new := os.fsencode("\n".join(lines))) != old:
        write_whole(path, new)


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

    With nothing missing, an older list of groovedex is removed. Returns whether it wrote one.
    """
    links = [link for link in map(spotify_link, (song.uri for song in missing)) if link]
    if not links:
        if is_missing_list(path):
            path.unlink()
        return False
    write_whole(path, "\n".join(links) + "\n")
    return True


def is_missing_list(path: Path) -> bool:
    """Whether `path` is a list that groovedex wrote: only that one may be removed."""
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
    with Exportify's columns, so `groovedex playlist` reads it too."""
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
    of groovedex is removed. Returns whether it wrote one."""
    if not missing:
        if is_missing_list(path):
            path.unlink()
        return False
    write_whole(path, missing_text(path, missing))
    return True


def write_missing_lists(folder: Path, name: str, missing: list[Wanted]) -> None:
    for suffix in ("csv", "m3u8"):
        if write_missing(path := folder / f"{name} - missing.{suffix}", missing):
            print(f"The missing tracks as {suffix.upper()}: {path}")


def show_missing(missing: list[Wanted]) -> None:
    if missing:
        print(f"\nWARNING: {len(missing)} track(s) are not in the library:", file=sys.stderr)
        for song in missing:
            print(f"  {song}", file=sys.stderr)


def show_close(results: list[tuple[Wanted, Track | None, str]], library: Path) -> None:
    close = [(song, track) for song, track, how in results if how == "close title"]
    if close:
        print(f"Matched by a similar title ({len(close)}), check these:")
        for song, track in close:
            print(f"  {song}\n    -> {os.path.relpath(track.path, library)}")


# ---- Smart playlists

SMART = "#TUNEDEX:smart"  # In every playlist that groovedex keeps current. Only these are replaced or removed.
RULE = "#TUNEDEX:rule "  # Then the search whose songs the playlist has.
MIX = "#TUNEDEX:mix"  # In a mix: the next one of that name takes its place.
LATEST = "Added in the last 30 days"
MOST_PLAYED = 100  # Songs.


def file_name(name: str) -> str:
    """Good on a phone and a USB disk too."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).rstrip(". ")


def is_smart(path: Path, mark: str = SMART) -> bool:
    """Also by its name: a copy that the person made under another one is theirs."""
    with suppress(OSError), path.open(encoding="utf-8", errors="replace") as file:
        lines = [file.readline().strip() for _ in range(3)]
        return mark in lines and any(file_name(line.removeprefix("#PLAYLIST:")).casefold() == path.stem.casefold() for line in lines if line.startswith("#PLAYLIST:"))
    return False


def rule_of(path: Path) -> str | None:
    """The search of a smart playlist that the person made. None: it is one of the fixed kinds, or no smart one."""
    if not is_smart(path):
        return None
    with path.open(encoding="utf-8", errors="replace") as file:
        return next((line.removeprefix(RULE).strip() for line in (file.readline() for _ in range(4)) if line.startswith(RULE)), None)


def _there(items: Iterable[Item], library: Path) -> list[Item]:
    return [item for item in items if item.filepath.is_relative_to(library) and item.filepath.is_file()]


def _text(path: Path, name: str, items: list[Item], *marks: str) -> str:
    """The playlist, with our lines below its name."""
    tracks = [(Wanted(item.title, [item.artist], item.album, item.length, ""), Track(item.title, "", item.album, item.length, set(), item.filepath, (0, 0))) for item in items]
    first, title, *songs = m3u8_text(path, name, tracks).split("\n")
    return "\n".join((first, marks[0], title, *marks[1:], *songs))


def _changed(path: Path, text: str) -> bool:
    return not path.exists() or path.read_text(encoding="utf-8", errors="replace") != text


def follow_rules(library: Path, library_db: Path, dry_run: bool = False) -> list[str]:
    """Bring the playlists with a rule up to date, and return their names. One whose rule is no longer right stays as it is."""
    known, found = open_library(library, library_db), []
    for path in sorted(library.glob("*.m3u8")):
        if (rule := rule_of(path)) is None:
            continue
        found.append(path.name)
        try:
            items = _there(query.songs(known, rule), library)
        except query.WrongQuery as exc:
            records.note("rule", f"The playlist {path.stem} stays as it is. {exc}")
            continue
        name = next(line.strip().removeprefix("#PLAYLIST:") for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.startswith("#PLAYLIST:"))
        if not dry_run and _changed(path, text := _text(path, name, items, SMART, RULE + rule)):
            write_whole(path, text)
        print(f"{path.name}: {len(items)} song(s)")
    return found


def _named(library: Path, name: str) -> Path:
    if not file_name(name).strip():
        raise ValueError("the playlist needs a name")
    return library / f"{file_name(name)}.m3u8"


def save_rule(library: Path, library_db: Path, name: str, rule: str) -> Path:
    """Make the smart playlist of a search."""
    path = _named(library, name := " ".join(name.split()))
    if len(rule.splitlines()) > 1:
        raise ValueError("the search must be one line")
    if other := next((one for one in library.glob("*.m3u8") if one.name.casefold() == path.name.casefold()), None):
        raise ValueError(f"there is a playlist {other.stem} already: choose another name, or delete its file first")
    items = _there(query.songs(open_library(library, library_db), rule), library)
    write_whole(path, _text(path, name, items, SMART, RULE + rule.strip()))
    return path


def mix(library: Path, library_db: Path, minutes: int, rule: str, name: str | None, assume_yes: bool, dry_run: bool) -> int:
    """Make a playlist of songs in random order, of all that fit `rule`."""
    name = " ".join((name or f"Mix of {minutes} minutes").split())
    path = _named(library, name)
    if is_smart(path):
        raise ValueError(f"{path.name} is a smart playlist, which groovedex keeps up to date. Choose another --name")
    items = query.mix(_there(query.songs(open_library(library, library_db), rule), library), minutes)
    if not items:
        raise Failed("no song fits, so there is no mix")
    text = _text(path, name, items, MIX)
    if path.exists() and not is_smart(path, MIX):
        confirm_update(path, path.read_text(encoding="utf-8", errors="replace"), text, assume_yes or dry_run)
    records.data(dry_run=dry_run)
    if not dry_run:
        write_whole(path, text)
        records.data(file=str(path))
    for item in items:
        print(f"  {item.artist} - {item.title}")
    print(f"\n{len(items)} song(s), {round(sum(item.length or 0 for item in items) / 60)} minutes: {path}")
    return 0


def smart_lists(library: Path, library_db: Path) -> dict[str, list[Item]]:
    """Each smart playlist of the fixed kinds with its songs."""
    items = _there(open_library(library, library_db).items(), library)
    items.sort(key=lambda item: ((item.albumartist or "").casefold(), item.year or 0, (item.album or "").casefold(), item.album_id or 0, item.disc or 0, item.track or 0))
    since, newest = time.time() - 30 * 86400, {}
    latest = [item for item in items if (item.added or 0) >= since]
    for item in latest:
        newest[item.album_id] = max(newest.get(item.album_id, 0), item.added)
    lists = {LATEST: sorted(latest, key=lambda item: -newest[item.album_id]), "24-bit": [item for item in items if (item.bitdepth or 0) >= 24]}
    played = [item for item in items if item.get("plays")]
    lists |= {"Most played": sorted(played, key=lambda item: -item.plays)[:MOST_PLAYED], "Never played": [item for item in items if item.get("plays") == 0],
              "Not heard for a year": sorted((item for item in played if item.last_played < time.time() - 365 * 86400), key=lambda item: item.last_played)}
    genres: dict[str, tuple[str, list[Item]]] = {}  # Two spellings may be one file on a phone.
    below: dict[str, set[str]] = {}  # The exact genres of each broad one.

    def add(name: str, item: Item) -> str:
        key = file_name(name).casefold()
        found = genres.setdefault(key, (name, []))[1]
        if not found or found[-1].id != item.id:
            found.append(item)
        return key
    for item in items:
        for genre in dict.fromkeys(genre.strip() for genre in item.genres or ()):
            if genre:
                add(f"Genre - {genre}", item)
                below.setdefault(add(f"All {query.broad(genre)}", item), set()).add(genre.casefold())
    for key, exact in below.items():
        if len(exact) < 2:  # The same songs as in the exact one.
            del genres[key]
    return lists | dict(sorted(genres.values()))


def smart(library: Path, library_db: Path, dry_run: bool = False) -> int:
    """Make the smart playlists, or bring them up to date."""
    if not library_db.exists() or not library.is_dir():
        raise Failed(f"there is no library in {library} yet")
    records.data(dry_run=dry_run)
    made = set()
    for name, items in smart_lists(library, library_db).items():
        path = library / f"{file_name(name)}.m3u8"
        if path.exists() and (not is_smart(path) or rule_of(path) is not None):
            print(f"{path.name} is a playlist of yours, so it stays as it is.")
            continue
        if not items and name != LATEST:
            continue
        made.add(path.name)
        if not dry_run and _changed(path, text := _text(path, name, items, SMART)):
            write_whole(path, text)
        print(f"{path.name}: {len(items)} song(s)")
    for path in library.glob("*.m3u8"):
        # samefile: a disk that knows no upper and lower case, and a genre that is spelled in another way now.
        if path.name not in made and is_smart(path) and rule_of(path) is None and not dry_run and not any(path.samefile(library / name) for name in made):
            path.unlink()
    records.data(files=sorted([*made, *follow_rules(library, library_db, dry_run)]))
    return 0


def refresh(library: Path, library_db: Path) -> None:
    """Bring the smart playlists up to date if the person has any. Deleting them all ends that. A failure is no failure of the task."""
    rules = [rule_of(path) for path in library.glob("*.m3u8") if is_smart(path)]
    if not rules:
        return
    try:
        with redirect_stdout(io.StringIO()):
            if None in rules:  # A search that was saved brings no other playlists.
                smart(library, library_db)
            else:
                follow_rules(library, library_db)
    except (OSError, Failed) as exc:
        records.note("playlist", f"The smart playlists could not be brought up to date: {exc}")


def confirm_update(output: Path, old_text: str, new_text: str, assume_yes: bool) -> None:
    """Show what an update changes and ask before replacing an existing playlist."""
    added, removed = playlist_changes(old_text, new_text, output.parent)
    print(f"{output.name} already exists: {len(added)} track(s) to add, {len(removed)} to remove"
          f"{' (and a new order)' if not added and not removed else ''}.")
    for sign, entries in (("+", added), ("-", removed)):
        for entry in entries:
            print(f"  {sign} {entry}")
    sys.stdout.flush()
    if not assume_yes:
        ask.confirm("Update the playlist?", f"use --yes to update {output}, or --dry-run", "The playlist is unchanged.", default=True)


EXPORTIFY_URL = "https://exportify.net"
# A browser writes the download to one of these, then renames it to the CSV.
# Firefox also creates the CSV itself, empty, when the download starts.
IN_PROGRESS_SUFFIXES = (".part", ".crdownload")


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
        assume_yes: bool = False, dry_run: bool = False) -> int:
    csv_path = csv_path or wait_for_export(platformdirs.user_downloads_path())
    try:
        wanted = read_exportify(csv_path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"cannot read {csv_path}: {exc}") from exc
    return make(wanted, name or playlist_name(csv_path), library, library_db, csv_path.parent, output, assume_yes, dry_run)


def make(wanted: list[Wanted], name: str, library: Path, library_db: Path, folder: Path, output: Path | None = None,
         assume_yes: bool = False, dry_run: bool = False) -> int:
    """Make a playlist of the songs of `wanted` that the library has. The lists of the others go to `folder`."""
    output = output or library / f"{name}.m3u8"
    if is_smart(output):
        raise ValueError(f"{output.name} is a smart playlist, which groovedex keeps up to date. Choose another --name")
    results = match(wanted, library_tracks(library, library_db))
    matched = [(song, track) for song, track, _ in results if track]

    show_close(results, library)

    text = m3u8_text(output, name, matched)
    records.data(dry_run=dry_run)
    old_text = output.read_text(encoding="utf-8", errors="replace") if output.exists() else None
    change = "same" if old_text == text else "created" if old_text is None else "updated"
    if change == "same":
        status = "already up to date"
    else:
        if old_text is not None:
            confirm_update(output, old_text, text, assume_yes or dry_run)
        try:
            if not dry_run:
                write_whole(output, text)
        except OSError as exc:
            raise Failed(f"cannot write {output}: {exc}") from exc
        status = f"{'would be ' if dry_run else ''}{change}"

    missing = [song for song, track, _ in results if not track]
    records.data(file=str(output), change=change, missing=list(map(song_data, missing)), found=found_data(results))
    print(f"\nPlaylist {status}: {output}\n{len(matched)} of {len(wanted)} track(s) found in the library.",
          flush=True)
    show_missing(missing)
    if dry_run:
        return 0
    # Next to the CSV, not in the library: it must not be copied to the phone with the music.
    links_path = folder / f"{name} - missing.txt"
    try:
        folder.mkdir(exist_ok=True)
        if write_missing_links(links_path, missing):
            print(f"\nSpotify links of the missing tracks: {links_path}\n"
                  "Copy them all and paste them into an empty playlist in the Spotify desktop app.")
        write_missing_lists(folder, name, missing)
    except OSError as exc:
        print(f"Cannot write the list of missing tracks: {exc}", file=sys.stderr)
    return 0


# ---- Playlists from ListenBrainz

RECOMMENDED = "#TUNEDEX:ListenBrainz"  # In every playlist made from there: only these are replaced without a question.


def recommended(lists: dict[str, list[Wanted]], library: Path, library_db: Path, folder: Path, assume_yes: bool, dry_run: bool) -> int:
    """Make a playlist of each of `lists` (see `discover.recommended`). The lists of missing songs go to `folder`."""
    records.data(dry_run=dry_run)
    if not lists:
        print("ListenBrainz has no playlists for you now. It makes them from time to time, once it knows some weeks of your listening.")
        return 0
    tracks = library_tracks(library, library_db)
    found = {name: match(wanted, tracks) for name, wanted in lists.items()}
    texts = {library / f"{name}.m3u8": m3u8_text(library / f"{name}.m3u8", name, matched).replace("\n", f"\n{RECOMMENDED}\n", 1)
             for name, results in found.items() if (matched := [(song, track) for song, track, _ in results if track])}
    if theirs := [path.name for path in texts if path.exists() and not is_smart(path, RECOMMENDED)]:
        print(f"Not from ListenBrainz, but with the same name: {', '.join(theirs)}", flush=True)
        if not assume_yes and not dry_run:
            ask.confirm("Replace them?", "use --yes to replace them, or --dry-run", "No playlist is changed.")
    try:
        for name, results in found.items():
            path, missing = library / f"{name}.m3u8", [song for song, track, _ in results if not track]
            print(f"\n{name}: {len(results) - len(missing)} of {len(results)} track(s) found in the library."
                  + ("" if path in texts else " No playlist is written."))
            show_close(results, library)
            show_missing(missing)
            if not dry_run:
                if path in texts:
                    write_whole(path, texts[path])
                folder.mkdir(exist_ok=True)
                write_missing_lists(folder, name, missing)
            records.data(playlists=[{"name": name, "file": str(path) if path in texts else None, "missing": list(map(song_data, missing)),
                                     "found": found_data(results)}])
    except OSError as exc:
        raise Failed(f"cannot write the playlists: {exc}") from exc
    return 0
