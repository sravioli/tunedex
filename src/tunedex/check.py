"""`tunedex check`: decode every track and check its tags, cover, lyrics and the database."""

from __future__ import annotations

import base64
import io
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from beets.library import Library
from mediafile import MediaFile
from mutagen import File as MutagenFile
from mutagen.flac import Picture
from PIL import Image

from . import care, records, strays
from .config import BEET, Failed, organizer_library_db, verdicts_path, write_config
from .lyrics.formats import LRC_LINE_RE, is_word_synced
from .lyrics.tags import read_embedded_lyrics
from .playlist import title_key
from .pool import thread_pool
from .scan import audio_files, is_video
from .spectrum import Verdicts
from .text import is_live, version_kind

# Raw tag names per format (Vorbis, ID3, MP4), casefolded.
BASIC_TAGS = {
    "title": {"title", "tit2", "\xa9nam"},
    "artist": {"artist", "tpe1", "\xa9art", "author"},
    "album": {"album", "talb", "\xa9alb", "wm/albumtitle"},
    "track number": {"tracknumber", "trck", "trkn", "track", "wm/tracknumber"},
}


PICTURE_KEYS = ("apic", "covr", "metadata_block_picture", "cover art", "wm/picture")


MIN_COVER_PX = 1000  # Same floor fetchart uses on import.
VIDEO = "a video, not a song"
FAKE = "probably upsampled, or made from a lossy file"
FOREIGN = "sound changed without tunedex"
LEFT = "leftover files"


# Only the header is read: never refuse a large scan as a "decompression bomb".
Image.MAX_IMAGE_PIXELS = None


def image_size(data: bytes) -> tuple[int, int] | None:
    """Width and height of an image, or None if it is not one Pillow can read."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            return image.size
    except OSError:  # Includes PIL.UnidentifiedImageError.
        return None


def embedded_cover(audio) -> bytes | None:
    pictures = getattr(audio, "pictures", None)
    if pictures:
        return pictures[0].data
    tags = getattr(audio, "tags", None) or {}
    for key in tags.keys():
        folded = str(key).casefold()
        if folded.startswith("apic"):
            return tags[key].data
        if folded == "covr" and tags[key]:
            return bytes(tags[key][0])
        if folded == "metadata_block_picture" and tags[key]:
            return Picture(base64.b64decode(tags[key][0])).data
        if folded.startswith(("cover art", "wm/picture")):  # APE and WMA: beets' own reader knows their layout.
            return MediaFile(audio.filename).art
    return None


def track_report(audio, path: Path) -> dict[str, object]:
    """What one file carries: tags, ReplayGain, cover, lyrics resolution."""
    tags = getattr(audio, "tags", None) or {}
    # Tag names differ per format (Vorbis REPLAYGAIN_*, ID3 TXXX:REPLAYGAIN_*,
    # MP4 ----:com.apple.iTunes:replaygain_*, Opus R128_*); the suffix is shared.
    keys = [str(key).casefold() for key in tags.keys()]
    squashed = [re.sub(r"[ _/]", "", key) for key in keys]
    def has(*suffixes: str) -> bool:
        return any(key.endswith(suffix) for key in keys for suffix in suffixes)
    lyrics = read_embedded_lyrics(audio, path)
    if is_word_synced(lyrics):
        lyrics_kind = "word"
    elif any(LRC_LINE_RE.match(line) for line in lyrics.splitlines()):
        lyrics_kind = "line"
    else:
        lyrics_kind = "plain" if lyrics.strip() else "none"
    cover = embedded_cover(audio)
    junk = any(
        "pmedia" in str(tags[key]).casefold()
        for key in tags.keys() if not str(key).casefold().startswith(PICTURE_KEYS)
    )
    return {
        "track_gain": has("replaygain_track_gain", "r128_track_gain"),
        "album_gain": has("replaygain_album_gain", "r128_album_gain"),
        "cover": cover is not None,
        "cover_size": image_size(cover) if cover else None,
        "lyrics": lyrics_kind,
        "musicbrainz": any(key.endswith("musicbrainzalbumid") for key in squashed),
        "missing_tags": [name for name, aliases in BASIC_TAGS.items() if not aliases.intersection(keys)],
        "junk": junk,
    }


def decode_error(path: Path) -> str | None:
    """Decode the whole file; return the decoder's complaint, or None if clean."""
    if path.suffix.lower() == ".flac" and shutil.which("flac"):
        # -t checks every frame CRC, and the MD5 when the encoder stored one.
        result = subprocess.run(["flac", "-t", "-s", str(path)], capture_output=True, text=True, errors="replace")
        return (result.stderr.strip() or "decode failed") if result.returncode else None
    if shutil.which("ffmpeg"):
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "null", "-"],  # Not the cover.
            capture_output=True, text=True, errors="replace",
        )
        if result.returncode or result.stderr.strip():
            return result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "decode failed"
        return None
    return None


def check_tracks(library: Path, tracks: list[Path] | None = None, *, decode: bool = True) -> int:
    """Report every track (or only `tracks`) that fails a check; return 1 on any failure.

    Without `decode`, only tags are read: seconds instead of minutes.
    """

    whole, library_db = not tracks, organizer_library_db(library)
    tracks = sorted(tracks or audio_files(library))
    # By problem: the files, with a detail for some.
    failures: dict[str, list[tuple[Path, str]]] = {name: [] for name in (
        "unreadable", "decode errors", "no track gain", "no album gain", "no cover",
        "missing tags", "PMEDIA tags left", VIDEO,
    )}
    warnings: dict[str, list[tuple[Path, str]]] = {name: [] for name in (
        "no MusicBrainz match (imported as-is)", f"cover under {MIN_COVER_PX} px",
        "no synced lyrics", FAKE, FOREIGN,
    )}
    if whole:
        warnings[LEFT] = [(path, "") for path in care.leftovers(library, library_db)]
    lyrics_counts = {"word": 0, "line": 0, "plain": 0, "none": 0}

    if decode and not (shutil.which("flac") or shutil.which("ffmpeg")):
        print("Neither flac nor ffmpeg found: skipping the decode check.", file=sys.stderr)
    print(f"Checking {len(tracks)} track(s){', decoding each one' if decode else ' (audio not decoded)'}...",
          flush=True)
    verdicts, sums = Verdicts(verdicts_path(library_db)), care.Sums(care.sums_path(library_db))
    added = {str(song.filepath): song.added for song in strays.library_songs(library_db, library)}
    if whole:
        for path in sums.entries.keys() - added.keys():
            sums.take(path)
    # Decoding is local and CPU-bound, so one job per CPU thread.
    try:
        with thread_pool(os.cpu_count() or 4) as pool:
            # Both read the whole file, so one right after the other.
            decode_results = pool.map(lambda path: (decode_error(path), care.sound(path)), tracks) if decode else ((None, None) for _ in tracks)
            fakes = pool.map(verdicts.notes, tracks) if decode else ([] for _ in tracks)
            for number, (path, (error, sound), notes) in enumerate(zip(tracks, decode_results, fakes, strict=True), 1):
                records.progress("song", relative(path, library), number, len(tracks))
                if notes:
                    warnings[FAKE].append((path, "; ".join(notes)))
                if str(path) in added and sums.foreign(path, added[str(path)], sound):
                    warnings[FOREIGN].append((path, ""))
                if decode and is_video(path):
                    failures[VIDEO].append((path, ""))
                if error:
                    failures["decode errors"].append((path, error))
                try:
                    audio = MutagenFile(path)
                    report = track_report(audio, path) if audio is not None else None
                except Exception:  # Many kinds: a damaged tag or cover.
                    report = None
                if report is None:
                    failures["unreadable"].append((path, ""))
                    continue
                lyrics_counts[report["lyrics"]] += 1
                for problem, ok in (("no track gain", report["track_gain"]),
                                    ("no album gain", report["album_gain"]),
                                    ("no cover", report["cover"]),
                                    ("PMEDIA tags left", not report["junk"])):
                    if not ok:
                        failures[problem].append((path, ""))
                if report["missing_tags"]:
                    failures["missing tags"].append((path, ", ".join(report["missing_tags"])))
                if not report["musicbrainz"]:
                    warnings["no MusicBrainz match (imported as-is)"].append((path, ""))
                size = report["cover_size"]
                if size and min(size) < MIN_COVER_PX:
                    warnings[f"cover under {MIN_COVER_PX} px"].append((path, f"{size[0]}x{size[1]}"))
                if report["lyrics"] in ("plain", "none"):
                    warnings["no synced lyrics"].append((path, ""))
    finally:  # Also after Ctrl+C: the analysis takes minutes.
        verdicts.save()
        sums.save()

    for title, groups in (("FAILED", failures), ("WARNING", warnings)):
        for problem, entries in groups.items():
            if entries:
                print(f"\n{title}: {problem} ({len(entries)}):")
                for path, detail in entries:
                    print(f"  {relative(path, library)}{': ' if detail else ''}{detail}")
    print(f"\nChecked {len(tracks)} track(s) in {library}")
    for problem, entries in (*failures.items(), *warnings.items()):
        print(f"  {problem}: {len(entries) if decode or problem not in ('decode errors', VIDEO, FAKE, FOREIGN) else 'not checked'}")
    # Missing lyrics, small covers, suspect audio and as-is albums are allowed, so they never fail the check.
    print(f"  lyrics: word-synced {lyrics_counts['word']}, line-synced {lyrics_counts['line']}, "
          f"unsynced {lyrics_counts['plain']}, none {lyrics_counts['none']}")
    for problem, entries in failures.items():
        for path, detail in entries:
            records.problem(problem, relative(path, library), detail)
    records.data(checked=len(tracks), lyrics=lyrics_counts, warnings=[
        {"kind": kind, "path": relative(path, library), "text": detail} for kind, entries in warnings.items() for path, detail in entries])
    return 1 if any(failures.values()) else 0


def relative(path: Path, library: Path) -> str:
    """The name of a track for people and records. `audio_files` follows links, so it may lie outside."""
    return os.path.relpath(path, library)


def incomplete_albums(rows: list[str]) -> list[str]:
    """Albums with fewer tracks than their tags expect, from `beet ls` rows
    "album_id\talbumtotal\tname\t..."."""
    albums: dict[str, list] = {}
    for row in rows:
        album_id, total, name, _ = (row.split("\t", 3) + ["", "", "", ""])[:4]
        if album_id and total.isdigit():
            albums.setdefault(album_id, [int(total), name, 0])[2] += 1
    return sorted(f"{name}: {count} of {total} tracks"
                  for total, name, count in albums.values() if count < total)


# title_key of "Intro", "Outro 2", "Skit": many albums have one, so sharing it means nothing.
GENERIC_TITLE = re.compile(r"(?:intro|outro|interlude|skit)\d*")


def largest_overlaps(albums: dict) -> dict:
    """For each album (key: (album artist, set of title_key)), the larger album of the same
    artist that shares the most titles with it, generic titles left out: key: (other key,
    shared titles). Of two albums with the same titles, only one gets an entry."""
    overlaps = {}
    for key, (artist, titles) in albums.items():
        shared, other = max(((sum(not GENERIC_TITLE.fullmatch(title) for title in titles & other_titles), other)
                             for other, (other_artist, other_titles)
                             in albums.items() if other != key and other_artist == artist
                             and (len(other_titles), other) > (len(titles), key)), default=(0, None))
        if shared:
            overlaps[key] = (other, shared)
    return overlaps


def overlapping_albums(rows: list[str]) -> list[str]:
    """Albums that share track titles with a larger album of the same album artist (e.g. a
    deluxe edition next to the standard one), from `beet ls` rows
    "album_id\talbumtotal\tname\talbumartist\ttitle\tpath"."""
    names: dict[str, str] = {}
    albums: dict[str, tuple[str, set[str]]] = {}
    for row in rows:
        album_id, _, name, artist, title, _ = (row.split("\t", 5) + [""] * 6)[:6]
        if album_id and title:
            names[album_id] = name
            albums.setdefault(album_id, (artist.casefold(), set()))[1].add(title_key(title))
    lines = []
    for album_id, (other, shared) in largest_overlaps(albums).items():
        if albums[album_id][1] <= albums[other][1]:
            lines.append(f"{names[album_id]}: all its tracks are also in {names[other]}, "
                         "`tunedex dedupe` can remove it")
        else:
            lines.append(f"{names[album_id]}: {shared} of {len(albums[album_id][1])} tracks are also in {names[other]}")
    return sorted(lines)


def repeated_titles(rows: list[str]) -> list[str]:
    """Titles that an album holds more than once in the same version (generic ones left out),
    from `beet ls` rows "album_id\talbumtotal\tname\talbumartist\ttitle\tdisambiguation\t..."."""
    copies: dict[tuple[str, str, str], list] = {}
    for row in rows:
        album_id, _, name, _, title, disambiguation = (row.split("\t", 6) + [""] * 7)[:6]
        if album_id and title and not GENERIC_TITLE.fullmatch(key := title_key(title)):
            copies.setdefault((album_id, key, version_kind(title, disambiguation)), [name, title, 0])[2] += 1
    return sorted(f"{name}: {count} copies of {title}" for name, title, count in copies.values() if count > 1)


def live_tracks(rows: list[str]) -> list[str]:
    """Live tracks, one line per album, from `beet ls` rows "album_id\talbumtotal\tname\t
    albumartist\ttitle\tdisambiguation\trelease types\tpath"."""
    albums: dict[str, list] = {}
    for row in rows:
        album_id, _, name, _, title, disambiguation, release_types, _ = (row.split("\t", 7) + [""] * 8)[:8]
        if album_id and title:
            album = albums.setdefault(album_id, [name, 0, []])
            album[1] += 1
            if is_live(title, disambiguation, release_types):
                album[2].append(title)
    return sorted(f"{name}: {'all ' + str(count) + ' tracks (a live album)' if len(titles) == count else ', '.join(titles)}"
                  for name, count, titles in albums.values() if titles)


def database_mismatches(config_path: Path, library: Path) -> int:
    """Compare the beets DB with the folder: files it does not know, entries without
    files; also warn about albums missing tracks."""
    result = subprocess.run(
        [*BEET, "-c", str(config_path), "ls", "-f",
         "$album_id\t$albumtotal\t$albumartist - $album\t$albumartist\t$title\t$trackdisambig\t$albumtypes\t$path"],
        capture_output=True, text=True,
    )
    if result.returncode:
        print(f"\nCould not list the beets database: {result.stderr.strip()}", file=sys.stderr)
        records.problem("step failed", None, "beets could not list its database")
        return 1
    rows = [line for line in result.stdout.splitlines() if line.strip()]
    known = {Path(row.split("\t", 7)[-1]) for row in rows}
    incomplete = incomplete_albums(rows)
    # None of these fails the check: a partial album can be on purpose (e.g. one track kept), and the same titles
    # are not always the same recordings (live, remastered).
    for kind, entries in (("albums missing tracks", incomplete),
                          ("albums sharing tracks with another album of the same artist", overlapping_albums(rows)),
                          ("albums holding the same track more than once", repeated_titles(rows)),
                          ("albums with live tracks", live_tracks(rows))):
        if entries:
            print(f"\nWARNING: {kind} ({len(entries)}):", *(f"  {entry}" for entry in entries), sep="\n")
        records.data(warnings=[{"kind": kind, "path": None, "text": entry} for entry in entries])
    on_disk = audio_files(library)
    not_in_db = sorted(on_disk - known)
    outside = sorted(path for path in known if not path.is_relative_to(library))
    missing = sorted(path for path in known - on_disk - set(outside) if not path.exists())
    for title, paths in (("not in the beets database", not_in_db),
                         ("in the beets database but the file is gone", missing),
                         ("never copied to the library, import the album again", outside)):
        if paths:
            print(f"\nFAILED: {title} ({len(paths)}):")
            for path in paths:
                print(f"  {path}")
                records.problem(title, relative(path, library))
    print(f"\nDatabase: {len(known)} track(s); not in database {len(not_in_db)}; "
          f"missing files {len(missing)}; never copied {len(outside)}; albums missing tracks {len(incomplete)}")
    return 1 if not_in_db or missing or outside else 0


def need_drive(library: Path, library_db: Path) -> None:
    """End if no song of the library is there: its drive is not connected, and the songs are not lost."""
    if library_db.exists():
        files = [path for item in Library(str(library_db), directory=str(library)).items()
                 if (path := item.filepath).is_relative_to(library)]
        if files and not any(path.exists() for path in files):
            raise Failed(f"none of the {len(files)} songs of the library are in {library}. Is its drive connected? "
                         f"Nothing was changed. If the music is gone for good, move {library_db} away to start again.")


def run_check(data_dir: Path, library: Path, tracks: list[Path] | None = None, *, decode: bool = True) -> int:
    """Check `tracks` (default: the whole library, plus the beets DB) and print fixes."""
    library_db = organizer_library_db(library)
    if tracks is None:
        need_drive(library, library_db)
    result = check_tracks(library, tracks, decode=decode)
    if not library_db.exists():
        print("\nThis folder was not imported by this script: no database to compare.")
        return result
    config_path = write_config(library, library_db)
    if tracks is None:
        result = max(result, database_mismatches(config_path, library))
    if result == 1:
        print("\nFixes: missing ReplayGain or cover art:\n"
              f"  BEETSDIR={data_dir} beet -c {config_path} replaygain\n"
              f"  BEETSDIR={data_dir} beet -c {config_path} fetchart && "
              f"BEETSDIR={data_dir} beet -c {config_path} embedart\n"
              f"Files not in the database: import them again; entries without files:\n"
              f"  BEETSDIR={data_dir} beet -c {config_path} update")
    return result


def analyze_new(library: Path, library_db: Path) -> int:
    """Look only for fake quality, and only in the songs whose sound was never looked at."""
    verdicts = Verdicts(verdicts_path(library_db))
    paths = [item.filepath for item in Library(str(library_db), directory=str(library)).items()
             if str(item.filepath) not in verdicts.entries and item.filepath.is_file()]
    print(f"Analyzing the sound of {len(paths)} track(s)...", flush=True)
    try:
        with thread_pool(max(1, (os.cpu_count() or 4) // 2)) as pool:
            for number, (path, notes) in enumerate(zip(paths, pool.map(verdicts.notes, paths), strict=True), 1):
                records.progress("song", relative(path, library), number, len(paths))
                records.data(checked=number)
                if notes:
                    records.data(warnings=[{"kind": "suspect audio quality", "path": relative(path, library), "text": "; ".join(notes)}])
                    print(f"  {relative(path, library)}: {'; '.join(notes)}", flush=True)
                if number % 64 == 0:
                    verdicts.save()
    finally:  # A stop keeps what was analyzed.
        verdicts.save()
    print(f"Analyzed {len(paths)} track(s).")
    return 0


def mark_fine(library: Path, library_db: Path, files: list[Path], fine: bool) -> int:
    """Keep the person's word that the sound of these tracks is fine, also if another program changed it, or take it back."""
    verdicts, sums, changed = Verdicts(verdicts_path(library_db)), care.Sums(care.sums_path(library_db)), []
    for file in files:
        path = file.expanduser() if file.expanduser().is_absolute() else library / file  # As the check writes them.
        if str(path) not in verdicts.entries.keys() | sums.entries.keys():
            path = path.resolve()
        entry, before = verdicts.entries.get(str(path)), sums.entries.get(str(path))
        if not entry and not before:
            raise ValueError(f"not a track whose sound was checked: {file}")
        now = care.sound(path) if before and fine else None
        if other := bool(now) and now != before["sum"]:
            sums.put(path, before | {"sum": now})
        if entry and entry["ok"] != fine:
            verdicts.set_ok(path, fine)
            other = True
        if other:
            changed.append(str(path))
    verdicts.save()
    sums.save()
    records.data(changed=changed)
    print("\n".join(f"{'Marked as fine' if fine else 'Suspect again'}: {path}" for path in changed) or "Nothing to change.")
    return 0
