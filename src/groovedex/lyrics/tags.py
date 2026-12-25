"""Read and write lyrics in each audio format's own tag."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from mutagen import File as MutagenFile
from mutagen.id3 import SYLT, TXXX, USLT

from .formats import LRC_LINE_RE, lrc_timestamp_to_ms

# Formats write_embedded_lyrics() can tag.
LYRICS_WRITABLE = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".wv", ".ape", ".m4a", ".m4b", ".mp4"}


def get_easy_tag(tags, *names: str) -> str:
    for name in names:
        value = tags.get(name)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ""
        if value:
            return str(value).strip()
    return ""


def read_embedded_lyrics(audio, path: Path) -> str:
    tags = getattr(audio, "tags", None)
    if not tags:
        return ""
    if path.suffix.lower() == ".mp3":
        try:
            synced_frames = tags.getall("SYLT")
            unsynced_frames = tags.getall("USLT")
            plain_text = str(unsynced_frames[0].text or "") if unsynced_frames else ""
            if synced_frames:
                if not plain_text:
                    # No plain-text companion, so the timing granularity is unknown:
                    # count it as line-synced, so the lyrics pass may still upgrade it.
                    return "[00:00.00]SYNCED-LYRICS-FRAME"
                segments = getattr(synced_frames[0], "text", []) or []
                segment_count = len(segments)
                lyric_word_count = len(re.findall(r"\S+", plain_text))
                # Beets writes one SYLT entry per timed lyric segment. A
                # line-synced file has roughly one segment per line; a
                # word-synced file has many more, usually near the word count.
                if segment_count >= 5 and lyric_word_count and lyric_word_count / segment_count <= 2.0:
                    return "[<00:00.00>WORD-SYNCED-SYLT]"
            if plain_text:
                return plain_text
        except AttributeError:
            pass
    for key in ("LYRICS", "lyrics", "UNSYNCEDLYRICS", "\xa9lyr"):
        try:
            value = tags.get(key)
        except (AttributeError, ValueError):  # ValueError: a key this format does not allow, e.g. ©lyr in Vorbis.
            value = None
        if value:
            if isinstance(value, (list, tuple)):
                return str(value[0])
            return str(value)
    return ""


def read_text(audio, path: Path) -> str:
    """The lyrics themselves. For an MP3, read_embedded_lyrics may give only a mark for how they are timed."""
    if path.suffix.lower() == ".mp3" and getattr(audio, "tags", None) and hasattr(audio.tags, "getall"):
        if plain := next((str(frame.text) for frame in audio.tags.getall("USLT") if frame.text), ""):
            return plain
        return "\n".join(text for frame in audio.tags.getall("SYLT") for text, _ in frame.text)
    return read_embedded_lyrics(audio, path)


def lyrics_source(audio) -> str:
    """Where groovedex got the lyrics of a file, or ""."""
    tags = getattr(audio, "tags", None) or {}
    for key in ("LYRICS_SOURCE", "TXXX:LYRICS_SOURCE", "----:com.apple.iTunes:LYRICS_SOURCE"):
        try:
            value = tags.get(key)
        except (AttributeError, ValueError):  # A key that this format does not allow.
            continue
        if value:
            first = value.text[0] if hasattr(value, "text") else value[0] if isinstance(value, list) else value
            return first.decode("utf-8", "replace") if isinstance(first, bytes) else str(first)
    return ""


def write_embedded_lyrics(path: Path, lyrics: str, provider: str) -> bool:
    """Write enhanced LRC into the file's native lyric tag/frame."""
    suffix = path.suffix.lower()
    try:
        audio = MutagenFile(path, easy=False)
        if audio is None:
            return False

        if suffix == ".mp3":
            if audio.tags is None:
                audio.add_tags()
            audio.tags.delall("USLT")
            audio.tags.delall("SYLT")
            audio.tags.delall("TXXX:LYRICS_SOURCE")
            audio.tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
            timed_lines = []
            word_tag = re.compile(r"<([0-9]{1,2}):([0-9]{2})(?:\.([0-9]{1,3}))?>")
            for line in lyrics.splitlines():
                body = LRC_LINE_RE.sub("", line, count=1).strip()
                matches = list(word_tag.finditer(body))
                if matches:
                    # ID3 SYLT supports a timestamp for each text segment;
                    # retain word-level timing instead of collapsing it to
                    # one timestamp for the complete lyric line.
                    for word_index, match in enumerate(matches):
                        end = matches[word_index + 1].start() if word_index + 1 < len(matches) else len(body)
                        text_segment = body[match.end():end]
                        if not text_segment:
                            continue
                        fraction = (match.group(3) or "0").ljust(3, "0")[:3]
                        timestamp = (int(match.group(1)) * 60 + int(match.group(2))) * 1000 + int(fraction)
                        timed_lines.append((text_segment, timestamp))
                else:
                    timestamp = lrc_timestamp_to_ms(line)
                    if timestamp is not None:
                        clean = body.strip()
                        if clean:
                            timed_lines.append((clean, timestamp))
            if timed_lines:
                audio.tags.add(SYLT(encoding=3, lang="eng", format=2, type=1, desc="", text=timed_lines))
            audio.tags.add(TXXX(encoding=3, desc="LYRICS_SOURCE", text=provider))
        elif suffix in {".flac", ".ogg", ".oga", ".opus", ".wv", ".ape"}:
            if audio.tags is None:
                audio.add_tags()
            audio["LYRICS"] = [lyrics]
            audio["LYRICS_SOURCE"] = [provider]
        elif suffix in {".m4a", ".m4b", ".mp4"}:
            audio["\xa9lyr"] = [lyrics]
            audio["----:com.apple.iTunes:LYRICS_SOURCE"] = [provider.encode("utf-8")]
        else:
            return False
        audio.save()
        return True
    except Exception as exc:
        print(f"  Could not write lyrics to {path.name}: {exc}", file=sys.stderr)
        return False

