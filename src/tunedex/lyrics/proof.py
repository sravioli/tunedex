"""Which of the lyrics that were found are sure to be those of a song. Accuracy first, then the timing.

A text is sure when two sources that do not copy each other have it, and one of them names this very
recording. If only one source has the song at all, it must name the recording. Times are sure when they
come from the recording itself, or when a second source has the same ones. Otherwise only the text is taken.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from statistics import median

from ..playlist import title_key
from ..text import is_live, norm_match, version_kind
from .formats import LRC_LINE_RE, is_word_synced, lrc_timestamp_to_ms

INSTRUMENTAL = "[Instrumental]"  # As beets writes it.
SAME_TEXT = 0.7  # Of the pieces of the longer text. Two sources of one song share more, two songs far less.
SAME_LENGTH = 3.0  # Seconds. An edit or a live version differs by more.
SAME_TIMES = 1.5  # Seconds, for the lines that two sources share.
MASKED = re.compile(r"\w?\*{2,}")  # "f***": the source censors.
GUESTS = re.compile(r"\s*[(\[]?\b(?:feat|ft|featuring)\b\.?\s.*$", re.IGNORECASE)
ARTISTS = re.compile(r"\s*(?:,|;|/|&|\+|\band\b|\bwith\b|\bfeat\b\.?|\bft\b\.?|\bfeaturing\b)\s*", re.IGNORECASE)


@dataclass(frozen=True)
class Song:
    title: str
    artist: str
    album: str = ""
    duration: float = 0


@dataclass(frozen=True)
class Found:
    source: str  # Shown, and written to the file.
    origin: str  # Who wrote it down: two servers with the lyrics of Apple Music are one origin.
    lyrics: str  # LRC, with the times of words or lines, or plain text.
    exact: bool = False  # It says that it is for this recording: title, artist, version and length.


def level(lyrics: str) -> int:
    """3: a time for each word, 2: for each line, 1: plain text, 0: nothing."""
    if is_word_synced(lyrics):
        return 3
    if any(LRC_LINE_RE.match(line) for line in lyrics.splitlines()):
        return 2
    return int(bool(lyrics.strip()))


def without_times(lyrics: str) -> str:
    """The plain text of LRC lyrics."""
    lines = (re.sub(r"<[\d:.]+>|\[\d+:[\d:.]+\]", "", line).strip() for line in lyrics.splitlines())
    return "\n".join(line for line in lines if not re.match(r"\[[A-Za-z]+:", line)).strip()


def _artists(name: str) -> set:
    parts = frozenset(key for part in ARTISTS.split(name) if (key := norm_match(part)))
    return {norm_match(name), norm_match(GUESTS.sub("", name)), parts}


def names_song(song: Song, title: str, artist: str, *, clean: bool = False) -> bool:
    """Whether a source's title and artist are those of `song`, in the same version. `clean`: it says so besides the title."""
    kinds = version_kind(song.title), "clean" if clean else version_kind(title)
    return (title_key(song.title) == title_key(title) and kinds[0] == kinds[1] and is_live(song.title) == is_live(title)
            and bool(_artists(song.artist) & _artists(artist)))


def same_length(song: Song, seconds: float) -> bool:
    return bool(song.duration and seconds) and abs(song.duration - seconds) <= SAME_LENGTH


def is_other_version(title: str) -> bool:
    """A version of which a source easily gives the words or times of the usual one."""
    return version_kind(title) != "explicit" or is_live(title)


def same_text(first: str, second: str) -> bool:
    """By pieces of four letters: sources split lines and words in their own ways, and leave out some repeats."""
    def pieces(lyrics: str) -> tuple[str, set[str]]:
        text = norm_match(re.sub(r"\[[^\]]*\]", "", without_times(lyrics)))
        return text, {text[i:i + 4] for i in range(len(text) - 3)}
    (a_text, a), (b_text, b) = pieces(first), pieces(second)
    if min(len(a), len(b)) < 20:  # Too short to compare by pieces.
        return a_text == b_text if a_text or b_text else first.strip() == second.strip()
    return len(a & b) >= SAME_TEXT * max(len(a), len(b))


def _line_times(lyrics: str) -> dict[str, int]:
    times: dict[str, int] = {}
    for line in lyrics.splitlines():
        if (start := lrc_timestamp_to_ms(line)) is not None and (text := norm_match(without_times(line))):
            times.setdefault(text, start)
    return times


def same_times(first: str, second: str) -> bool:
    a, b = _line_times(first), _line_times(second)
    shared = a.keys() & b.keys()
    return len(shared) >= 3 and median(abs(a[text] - b[text]) for text in shared) <= SAME_TIMES * 1000


def _origins(found: Iterable[Found]) -> int:
    return len({one.origin for one in found})


def _with_sure_times(song: Song, one: Found, others: list[Found]) -> Found:
    """`one`, or only its text if its times may be those of another recording."""
    if level(one.lyrics) < 2:
        return one
    ends = [start for line in one.lyrics.splitlines() if (start := lrc_timestamp_to_ms(line)) is not None]
    fits = not song.duration or max(ends) <= (song.duration + 1) * 1000
    if fits and (one.exact or any(same_times(one.lyrics, other.lyrics) for other in others)):
        return one
    return replace(one, lyrics=without_times(one.lyrics), exact=False)


def is_sure(song: Song, one: Found, everything: list[Found], in_file: Found | None = None, alone: bool = True) -> bool:
    if MASKED.search(one.lyrics) or is_other_version(song.title) and not one.exact:
        return False
    others = [other for other in everything if other.origin != one.origin]
    agree = [other for other in others if same_text(one.lyrics, other.lyrics)]
    against = [other for other in others if other not in agree]
    if not agree:
        return alone and one.exact and not against
    if any(1 + _origins(agree) <= _origins(same for same in against if same_text(same.lyrics, other.lyrics)) for other in against):
        return False  # As many have another text.
    return one.exact or any(other.exact or other is in_file for other in agree)


def best(song: Song, found: list[Found], in_file: Found | None = None, *, alone: bool = True) -> Found | None:
    """The sure lyrics with the best timing, the first one if there are several. `in_file` counts as a source.
    `alone`: all sources were asked, so one may be the only one that has the song."""
    everything = [*found, *([in_file] if in_file else [])]
    choices = []
    for one in found:
        others = [other for other in everything if other.origin != one.origin and same_text(one.lyrics, other.lyrics)]
        if is_sure(song, one, everything, in_file, alone):
            choices.append(_with_sure_times(song, one, others))
    return max(choices, key=lambda one: level(one.lyrics), default=None)
