"""Get the lyrics of songs: the best timed ones that are sure to be theirs (proof.py)."""

from __future__ import annotations

import subprocess
import sys
import time
from concurrent.futures import as_completed
from pathlib import Path

from mutagen import File as MutagenFile

from .. import records
from ..config import BEET, run_beets, user_setting
from ..pool import thread_pool
from . import providers
from .formats import is_word_synced
from .proof import INSTRUMENTAL, MASKED, Found, Song, best, level, same_text
from .tags import LYRICS_WRITABLE, get_easy_tag, lyrics_source, read_embedded_lyrics, read_text, write_embedded_lyrics


def search(song: Song, in_file: Found | None, force: bool) -> tuple[Found | None, bool]:
    """The best sure lyrics, and whether any source had some. Asks only the sources that can still change the result."""
    token, found = user_setting("genius_token"), []
    enough = level(in_file.lyrics) if in_file and not force else 0
    sure = None
    for timing, origin, ask in providers.sources(song, token):
        have = max(enough, level(sure.lyrics) if sure else 0)
        # Better ones that no second source has confirmed yet.
        doubtful = any(level(one.lyrics) > have and not MASKED.search(one.lyrics) for one in found)
        if timing <= have and not doubtful or any(one.origin == origin and level(one.lyrics) >= timing for one in found):
            continue
        if have == 3:
            break
        if one := ask():
            found.append(one)
            sure = best(song, found, in_file, alone=False)
    return sure or best(song, found, in_file), bool(found)


def upgrade_track_lyrics(path: Path, index: int, total: int, force: bool, dry_run: bool = False) -> tuple[str, list[str]]:
    """Get the lyrics of one track; return (word|line|plain: what was written, kept|none, log lines).
    `force`: search also if there is nothing better to find. It never makes doubtful lyrics good enough.
    `dry_run`: search, but write nothing."""

    log: list[str] = []
    looked_up, unchanged = False, "none"
    try:
        easy_audio = MutagenFile(path, easy=True)
        if easy_audio is None:
            return unchanged, log
        tags = easy_audio.tags or {}
        song = Song(get_easy_tag(tags, "title") or path.stem, get_easy_tag(tags, "artist", "albumartist", "album artist"),
                    get_easy_tag(tags, "album"), float(getattr(getattr(easy_audio, "info", None), "length", 0) or 0))
        raw_audio = MutagenFile(path, easy=False)
        current = read_embedded_lyrics(raw_audio, path)
        unchanged = "kept" if current.strip() else "none"
        if (is_word_synced(current) or current.strip() == INSTRUMENTAL) and not force:
            return unchanged, log
        looked_up = True

        log.append(f"  [{index}/{total}] {song.artist} — {song.title}")
        text, source = read_text(raw_audio, path), lyrics_source(raw_audio)
        in_file = Found(source, providers.ORIGINS.get(source, "file"), text) if text.strip() else None
        sure, any_found = search(song, in_file, force)
        if sure and not (in_file and same_text(text, sure.lyrics) and level(sure.lyrics) <= max(level(text), level(current))):
            if dry_run or write_embedded_lyrics(path, sure.lyrics, sure.source):
                log.append(f"      {'replaced' if in_file and not same_text(text, sure.lyrics) else 'found'}: {sure.source} "
                           f"({('plain text', 'a time for each line', 'a time for each word')[level(sure.lyrics) - 1]})")
                return ("plain", "line", "word")[level(sure.lyrics) - 1], log
        elif sure:
            log.append("      kept the lyrics in the file: they are right, and nothing better was found")
        elif any_found:
            log.append(f"      {'kept the lyrics in the file' if in_file else 'none written'}: the sources are not sure enough")
        else:
            log.append(f"      {'kept the lyrics in the file: ' if in_file else ''}no source has this song")
        return unchanged, log
    except Exception as exc:
        log.append(f"      lyrics lookup failed for {path.name}: {exc}")
        return unchanged, log
    finally:
        # Keep polite spacing between lookups made by the same worker.
        if looked_up:
            time.sleep(0.25)


def lyrics_worker(track_paths: list[Path], jobs: int, force: bool, upgraded: list[Path], dry_run: bool = False) -> None:
    """Get the lyrics of the tracks. Adds the changed files to `upgraded`."""
    tracks = sorted(
        path for path in track_paths
        if path.is_file() and path.suffix.lower() in LYRICS_WRITABLE
    )
    print(f"Looking for the lyrics of {len(tracks)} track(s), {jobs} at the same time.")
    counts = {"word": 0, "line": 0, "plain": 0, "none": 0, "kept": 0}
    # Each task writes only its own file, so threads never touch the same tags.
    with thread_pool(jobs) as pool:
        futures = {
            pool.submit(upgrade_track_lyrics, path, index, len(tracks), force, dry_run): path
            for index, path in enumerate(tracks, start=1)
        }
        for number, future in enumerate(as_completed(futures), 1):
            status, log = future.result()
            counts[status] += 1
            records.progress("song", futures[future], number, len(tracks))
            records.data(**counts)
            if status not in ("kept", "none"):
                upgraded.append(futures[future])
            if log:
                print("\n".join(log), flush=True)

    print(f"Lyrics: {counts['word'] + counts['line'] + counts['plain']} new or better, {counts['kept']} kept as they are, "
          f"{counts['none']} songs without lyrics.{' Nothing was written.' if dry_run else ''}")


def lyrics_pass(config_path: Path, track_paths: list[Path], jobs: int, force: bool, *, sync_db: bool = True, dry_run: bool = False) -> bool:
    """Get the lyrics into the files, then copy them into the beets DB so a later
    `beet write` cannot restore the older ones. False if something failed."""
    print()
    interrupted, worked, upgraded = False, True, []
    try:
        lyrics_worker(track_paths, jobs, force, upgraded, dry_run)
    except KeyboardInterrupt:
        interrupted = True  # Still copy the lyrics written so far into the database.
    except Exception as exc:  # A lyrics provider bug must not stop the import's checks.
        print(f"The search for lyrics failed: {exc}. The files keep those they have.", file=sys.stderr)
        records.problem("step failed", None, f"the search for lyrics: {exc}")
        worked = False
    if sync_db and not dry_run:
        worked &= sync_lyrics_to_db(config_path, upgraded)
    if interrupted:
        raise KeyboardInterrupt
    return worked


def sync_lyrics_to_db(config_path: Path, changed: list[Path]) -> bool:
    # Only the changed files: `beet update` drops every item whose file is not there, and a drive may be unmounted.
    changed = [path for path in changed if path.is_file()]
    worked = True
    for start in range(0, len(changed), 100):
        query = [word for path in changed[start:start + 100] for word in (",", f"path:{path}")][1:]
        # stdout would print every changed lyric in full.
        worked &= run_beets([*BEET, "-c", str(config_path), "update", "-M", "-F", "lyrics", *query], stdout=subprocess.DEVNULL) == 0
    if not worked:
        print("Could not copy the new lyrics into the beets database.", file=sys.stderr)
        records.problem("step failed", None, "the new lyrics could not be copied into the beets database")
    return worked

