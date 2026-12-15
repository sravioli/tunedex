"""`tunedex diff`: compare two libraries by their tags."""

from __future__ import annotations

import sys
from pathlib import Path

from mutagen import File as MutagenFile

from .lyrics.tags import get_easy_tag
from .scan import audio_files
from .text import norm_match, strip_edition


LOSSLESS_EXTENSIONS = {".flac", ".wav", ".aif", ".aiff", ".ape", ".wv"}


def track_quality(path: Path, info) -> tuple[int, int, int, int]:
    """Same ranking as beetsplug/quality_upgrade.py: lossless, bit depth, sample rate; bitrate only if lossy."""
    if path.suffix.lower() in LOSSLESS_EXTENSIONS or str(getattr(info, "codec", "")).startswith("alac"):
        return (1, getattr(info, "bits_per_sample", 0) or 0, getattr(info, "sample_rate", 0) or 0, 0)
    return (0, 0, 0, getattr(info, "bitrate", 0) or 0)


def describe_quality(quality: tuple[int, int, int, int]) -> str:
    lossless, bits, rate, bitrate = quality
    return f"{bits}-bit/{rate / 1000:g} kHz" if lossless else f"lossy {bitrate // 1000} kbps"


def diff_libraries(a: dict, b: dict, a_name: str, b_name: str) -> list[str]:
    """Compare two library indexes: {album key: {"name", "tracks": {key: title}, "quality"}}."""
    def album_line(album: dict) -> str:
        return f"  {album['name']} ({len(album['tracks'])} tracks, {describe_quality(album['quality'])})"

    sections: list[tuple[str, list[str]]] = [
        (f"Only in {a_name}", [album_line(a[k]) for k in sorted(a.keys() - b.keys())]),
        (f"Only in {b_name}", [album_line(b[k]) for k in sorted(b.keys() - a.keys())]),
    ]
    differ, better_a, better_b = [], [], []
    for key in sorted(a.keys() & b.keys()):
        album_a, album_b = a[key], b[key]
        missing = []
        for side, own, other in ((a_name, album_a, album_b), (b_name, album_b, album_a)):
            titles = [other["tracks"][t] for t in sorted(other["tracks"].keys() - own["tracks"].keys())]
            if titles:
                missing.append(f"missing in {side}: {', '.join(titles)}")
        if missing:
            differ.append(f"  {album_a['name']}: {'; '.join(missing)}")
        qualities = f"{describe_quality(album_a['quality'])} vs {describe_quality(album_b['quality'])}"
        if album_a["quality"] > album_b["quality"]:
            better_a.append(f"  {album_a['name']}: {qualities}")
        elif album_b["quality"] > album_a["quality"]:
            better_b.append(f"  {album_a['name']}: {qualities}")
    sections += [("In both, but tracks differ", differ),
                 (f"Better quality in {a_name}", better_a), (f"Better quality in {b_name}", better_b)]
    lines = []
    for title, entries in sections:
        if entries:
            lines += [f"\n{title} ({len(entries)}):", *entries]
    lines.append(f"\n{len(a)} album(s) in {a_name}, {len(b)} in {b_name}, {len(a.keys() & b.keys())} in both.")
    return lines


def library_index(root: Path) -> dict:
    """Index a folder by its tags, so it needs no beets database."""

    index: dict = {}
    for path in sorted(audio_files(root)):
        try:
            audio = MutagenFile(path, easy=True)
        except Exception:
            audio = None
        if audio is None:
            print(f"Unreadable, skipped: {path}", file=sys.stderr)
            continue
        tags = audio.tags or {}
        artist = get_easy_tag(tags, "albumartist", "artist") or path.parent.parent.name
        album = get_easy_tag(tags, "album") or path.parent.name
        title = get_easy_tag(tags, "title") or path.stem
        # Edition suffixes differ between sources ("(Remastered 2021)"), so names match without them.
        key = (norm_match(artist), norm_match(strip_edition(album) or album))
        entry = index.setdefault(key, {"name": f"{artist} - {album}", "tracks": {}, "quality": (0, 0, 0, 0)})
        entry["tracks"][norm_match(strip_edition(title) or title)] = title
        entry["quality"] = max(entry["quality"], track_quality(path, audio.info))
    return index


def run(a: Path, b: Path) -> int:
    print(f"Reading tags in {a} and {b}...", flush=True)
    print("\n".join(diff_libraries(library_index(a), library_index(b), str(a), str(b))))
    return 0

