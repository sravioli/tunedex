"""Convert TTML and QRC lyrics to enhanced (word-timed) LRC."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

from ..text import norm_match

WORD_TIMESTAMP_RE = re.compile(r"<\d{1,2}:\d{2}(?:[.:]\d{1,3})?>")


LRC_LINE_RE = re.compile(r"^\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]")


# What QQ puts above the lyrics: "Lyrics by：Someone", "Artist：someone", "作词：…".
CREDIT = re.compile(r"\s*(?:(?:lyrics|words|music|composed|arranged|produced|written|mixed|mastered|recorded)(?: and \w+)? by\b"
                    r"|(?:artist|songs? title|title|album|lyrics?|music|composer|lyricist|producers?|arranger)\s*[:：]"
                    r"|(?:作词|作曲|编曲|制作人|词|曲)\s*[:：])", re.IGNORECASE)


def parse_ttml_time(value: str | None) -> int | None:
    if not value:
        return None
    value = value.strip()
    try:
        if value.endswith("ms"):
            return int(float(value[:-2]))
        if value.endswith("s"):
            return int(float(value[:-1]) * 1000)
        parts = value.split(":")
        if len(parts) == 3:
            hours, minutes, seconds = parts
            return int((float(hours) * 3600 + float(minutes) * 60 + float(seconds)) * 1000)
        if len(parts) == 2:
            minutes, seconds = parts
            return int((float(minutes) * 60 + float(seconds)) * 1000)
        return round(float(value) * 1000)  # Apple writes the first minute as plain seconds: "9.731".
    except ValueError:
        return None


def format_lrc_time(milliseconds: int) -> str:
    milliseconds = max(0, milliseconds)
    minutes, remainder = divmod(milliseconds, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{minutes:02d}:{seconds:02d}.{millis // 10:02d}"


def ttml_to_enhanced_lrc(ttml: str) -> tuple[str, bool] | None:
    """Convert TTML spans into Enhanced LRC word timestamps."""
    try:
        root = ET.fromstring(ttml)
    except ET.ParseError:
        return None

    def local(node) -> str:
        return node.tag.rsplit("}", 1)[-1].lower()

    def timed_spans(node) -> list:
        return [n for n in node.iter() if n is not node and local(n) == "span" and n.attrib.get("begin")]

    def render(node, pieces: list[str], starts: list[int]) -> None:
        # Background vocals nest timed spans inside a timed span: time only the
        # innermost ones, or the words are emitted twice.
        for child in node:
            role = next((value for name, value in child.attrib.items() if name.rsplit("}", 1)[-1] == "role"), "")
            if role in ("x-translation", "x-roman"):
                pass  # Not sung.
            elif local(child) == "span" and child.attrib.get("begin") and not timed_spans(child):
                start = parse_ttml_time(child.attrib.get("begin"))
                content = "".join(child.itertext())
                if start is not None:
                    starts.append(start)
                    pieces.append(f"<{format_lrc_time(start)}>{content}")
                else:
                    pieces.append(content)
            else:
                if child.text:
                    pieces.append(child.text)
                render(child, pieces, starts)
            if child.tail:
                pieces.append(child.tail)

    lines: list[str] = []
    has_word_timing = False
    for paragraph in (node for node in root.iter() if local(node) == "p"):
        line_start = parse_ttml_time(paragraph.attrib.get("begin"))
        pieces: list[str] = [paragraph.text or ""]
        starts: list[int] = []
        render(paragraph, pieces, starts)
        # One timed span can be a whole line; two or more means word/syllable timing.
        if len(starts) > 1:
            has_word_timing = True
        content = re.sub(r"\s+", " ", "".join(pieces)).strip()  # An indented document has line breaks between words.
        if not content:
            continue
        if line_start is None and starts:
            # Some TTML documents omit paragraph timing but time every span.
            line_start = starts[0]
        lines.append(f"[{format_lrc_time(line_start)}]{content}" if line_start is not None else content)

    if not lines:
        return None
    result = "\n".join(lines).strip()
    if not re.search(r"\[\d{2}:\d{2}\.\d{2}\]", result):
        return None
    return result, has_word_timing


def qrc_to_enhanced_lrc(qrc: str, title: str, artist: str) -> str | None:
    """Convert QQ QRC's absolute millisecond word cues into Enhanced LRC."""
    # QQ wraps the actual QRC text in a LyricContent XML attribute. XML
    # normalizes literal newlines inside attributes to spaces, so extract the
    # raw attribute first and then decode XML entities to retain line breaks.
    raw_body = re.search(r'LyricContent="([\s\S]*?)"\s*/?>', qrc)
    if raw_body:
        body = html.unescape(raw_body.group(1))
    elif "QrcInfos" not in qrc:
        body = qrc
    else:
        return None

    lines: list[str] = []
    normalized_title = norm_match(title)
    normalized_artist = norm_match(artist)
    line_header = re.compile(r"^\[(\d+),(\d+)\](.*)$")
    word_token = re.compile(r"\((\d+),(\d+)\)")

    for raw_line in body.splitlines():
        raw_line = raw_line.strip()
        match = line_header.match(raw_line)
        if not match:
            continue
        line_start = int(match.group(1))
        rest = match.group(3)
        parts: list[str] = []
        cursor = 0
        word_count = 0
        for token in word_token.finditer(rest):
            word = rest[cursor:token.start()]
            word_start = int(token.group(1))
            if word:
                parts.append(f"<{format_lrc_time(word_start)}>{word}")
                word_count += 1
            cursor = token.end()
        tail = rest[cursor:]
        if tail:
            parts.append(tail)
        text_only = "".join(re.sub(r"<\d{2}:\d{2}\.\d{2}>", "", part) for part in parts).strip()
        normalized_line = norm_match(text_only)
        if not text_only or not parts:
            continue
        # Only before the first sung line: choruses often repeat the title.
        if not lines:
            if line_start == 0 and normalized_line in {normalized_title, normalized_artist}:
                continue
            # "Song - Artist", also "Song (Explicit) - Artist".
            if normalized_title and normalized_artist and normalized_line.startswith(normalized_title) and normalized_artist in normalized_line:
                continue
            if CREDIT.match(text_only):
                continue
        if word_count == 0:
            continue
        line = f"[{format_lrc_time(line_start)}]{''.join(parts)}"
        lines.append(line)

    return "\n".join(lines) if lines else None


def is_word_synced(lyrics: str) -> bool:
    if not WORD_TIMESTAMP_RE.search(lyrics or ""):
        return False
    # Older versions of groovedex lost the times of the first minute: those files need the lyrics again.
    first = next((line for line in lyrics.splitlines() if line.strip() and not re.match(r"\[[A-Za-z]+:", line)), "")
    return first.startswith("[")


def lrc_timestamp_to_ms(line: str) -> int | None:
    match = LRC_LINE_RE.match(line)
    if not match:
        return None
    minutes, seconds, fraction = match.groups()
    millis = int((fraction or "0").ljust(3, "0")[:3])
    return (int(minutes) * 60 + int(seconds)) * 1000 + millis


def timed_lines(lyrics: str) -> list[dict]:
    """For the page: each line with `at`, its start in seconds, and `parts`, pairs of a start and a text. None: there is no time."""
    lines: list[dict] = []
    for line in map(str.strip, lyrics.splitlines()):
        if re.match(r"\[[A-Za-z]+:", line):  # "[ar:Someone]" is not sung.
            continue
        times = []
        while (start := lrc_timestamp_to_ms(line)) is not None:  # A line that is sung twice may have two.
            times.append(start / 1000)
            line = LRC_LINE_RE.sub("", line, count=1).strip()
        parts, at = [], None
        for piece in re.split(f"({WORD_TIMESTAMP_RE.pattern})", line):
            if WORD_TIMESTAMP_RE.fullmatch(piece):
                at = lrc_timestamp_to_ms(f"[{piece[1:-1]}]") / 1000
            elif piece.strip():
                parts.append([at, piece])
        lines += [{"at": start, "parts": parts} for start in times or [None]]
    while lines and lines[0] == {"at": None, "parts": []}:
        lines.pop(0)
    while lines and lines[-1] == {"at": None, "parts": []}:
        lines.pop()
    return sorted(lines, key=lambda line: line["at"]) if all(line["at"] is not None for line in lines) else lines
