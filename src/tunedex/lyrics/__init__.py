"""Word-synced lyrics pass run after beets' own lyrics plugin."""

from __future__ import annotations

import re
import subprocess
import sys
import time
from concurrent.futures import as_completed
from pathlib import Path

from mutagen import File as MutagenFile

from ..config import BEET, run_beets
from ..pool import thread_pool
from ..text import norm_match
from .formats import is_word_synced, qrc_to_enhanced_lrc, ttml_to_enhanced_lrc
from .providers import (
    fetch_amll,
    fetch_better_lyrics,
    fetch_better_lyrics_qq,
    fetch_lyricsplus,
    fetch_paxsenix,
    fetch_zarz,
    lookup_apple_track_id,
)
from .tags import LYRICS_WRITABLE, get_easy_tag, read_embedded_lyrics, write_embedded_lyrics


def same_song(old: str, new: str) -> bool:
    """Whether two lyrics are of one song. By pieces of four letters: they split lines and words in their own ways."""
    def pieces(lyrics: str) -> set[str]:
        text = norm_match(re.sub(r"<[\d:.]+>|\[[^\]]*\]", "", lyrics))
        return {text[i:i + 4] for i in range(len(text) - 3)}
    a, b = pieces(old), pieces(new)
    return min(len(a), len(b)) < 20 or len(a & b) >= 0.4 * min(len(a), len(b))


def upgrade_track_lyrics(path: Path, index: int, total: int, force: bool) -> tuple[str, list[str]]:
    """Try to upgrade one track; return (upgraded|kept|miss, log lines)."""

    log: list[str] = []
    looked_up = False
    try:
        easy_audio = MutagenFile(path, easy=True)
        if easy_audio is None:
            return "miss", log
        tags = easy_audio.tags or {}
        title = get_easy_tag(tags, "title") or path.stem
        artist = get_easy_tag(tags, "artist", "albumartist", "album artist")
        album = get_easy_tag(tags, "album")
        isrc = get_easy_tag(tags, "isrc")
        duration = float(getattr(getattr(easy_audio, "info", None), "length", 0) or 0)
        raw_audio = MutagenFile(path, easy=False)
        current = read_embedded_lyrics(raw_audio, path) if raw_audio else ""
        if is_word_synced(current) and not force:
            return "kept", log
        looked_up = True

        log.append(f"  [{index}/{total}] {artist} — {title}")
        apple_id = lookup_apple_track_id(title, artist, album, duration)
        # Providers are lazy and queried in priority order; stop at the
        # first usable word/syllable-timed result instead of hammering every API.
        provider_calls = []
        # Prioritize the dedicated Apple Music TTML mirrors, then the
        # Better Lyrics cache (which checks lrc.red by ISRC), then QQ,
        # LyricsPlus and the smaller AMLL community catalogue.
        if apple_id:
            provider_calls.append(("Zarz-LRC / Apple Music", "ttml", lambda: fetch_zarz(apple_id)))
            provider_calls.append(("Paxsenix / Apple Music", "ttml", lambda: fetch_paxsenix(apple_id)))
        provider_calls.append(("Better Lyrics (lrc.red first)", "ttml", lambda: fetch_better_lyrics(title, artist, album, duration)))
        provider_calls.append(("Better Lyrics QQ (word-timed)", "qrc", lambda: fetch_better_lyrics_qq(title, artist, album, duration)))
        provider_calls.append(("LyricsPlus", "ttml", lambda: fetch_lyricsplus(title, artist, album, duration, isrc)))
        if apple_id:
            provider_calls.append(("AMLL", "ttml", lambda: fetch_amll(apple_id)))

        for provider, format_name, fetch in provider_calls:
            payload = fetch()
            if not payload:
                continue
            if format_name == "qrc":
                lrc = qrc_to_enhanced_lrc(payload, title, artist)
                word_timed = bool(lrc)
            else:
                converted = ttml_to_enhanced_lrc(payload)
                if not converted:
                    continue
                lrc, word_timed = converted
            if not word_timed or not lrc:
                continue
            if not force and not same_song(current, lrc):
                log.append(f"      {provider} has the lyrics of another song")
                continue
            if write_embedded_lyrics(path, lrc, provider):
                log.append(f"      upgraded with {provider} (word/syllable timing)")
                return "upgraded", log
        if current:
            log.append("      kept existing embedded lyrics (no higher-resolution match)")
        else:
            log.append("      no additional word-synced match; LRCLIB/LRCMUX results remain if found")
        return "miss", log
    except Exception as exc:
        log.append(f"      lyrics lookup failed for {path.name}: {exc}")
        return "miss", log
    finally:
        # Keep polite spacing between lookups made by the same worker.
        if looked_up:
            time.sleep(0.25)


def lyrics_worker(track_paths: list[Path], jobs: int, force: bool, upgraded: list[Path]) -> None:
    """Fill line-synced lyrics with word/syllable-timed TTML where available. Adds the changed files to `upgraded`."""
    tracks = sorted(
        path for path in track_paths
        if path.is_file() and path.suffix.lower() in LYRICS_WRITABLE
    )
    print(f"Checking {len(tracks)} newly imported track(s) for higher-resolution synced lyrics "
          f"({jobs} in parallel).")
    counts = {"upgraded": 0, "kept": 0, "miss": 0}
    # Each task writes only its own file, so threads never touch the same tags.
    with thread_pool(jobs) as pool:
        futures = {
            pool.submit(upgrade_track_lyrics, path, index, len(tracks), force): path
            for index, path in enumerate(tracks, start=1)
        }
        for future in as_completed(futures):
            status, log = future.result()
            counts[status] += 1
            if status == "upgraded":
                upgraded.append(futures[future])
            if log:
                print("\n".join(log), flush=True)

    print(f"Lyrics pass complete: upgraded {counts['upgraded']}; already word-synced {counts['kept']}; "
          f"no upgrade {counts['miss']}.")


def lyrics_pass(config_path: Path, track_paths: list[Path], jobs: int, force: bool, *, sync_db: bool = True) -> bool:
    """Upgrade lyrics in the files, then copy them into the beets DB so a later
    `beet write` cannot restore the older LRCLIB lyrics. False if something failed."""
    print("\nFetching higher-resolution synchronized lyrics from Zarz/Paxsenix Apple Music, Better Lyrics/lrc.red, QQ, LyricsPlus and AMLL...", flush=True)
    interrupted, worked, upgraded = False, True, []
    try:
        lyrics_worker(track_paths, jobs, force, upgraded)
    except KeyboardInterrupt:
        interrupted = True  # Still copy the lyrics written so far into the database.
    except Exception as exc:  # A lyrics provider bug must not stop the import's checks.
        print(f"Additional lyrics pass failed ({exc}); Beets' LRCLIB/LRCMUX lyrics are retained.", file=sys.stderr)
        worked = False
    if sync_db:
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
        print("Could not sync upgraded lyrics into the beets database.", file=sys.stderr)
    return worked

