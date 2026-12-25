"""Audio fingerprints (Chromaprint, with the fpcalc that beets' chroma plugin uses).

Two files are compared here, locally. A file can also be looked up on AcoustID, which
lists the MusicBrainz recordings that share its audio: it links recordings that
MusicBrainz has not merged (a deluxe edition's copy of a standard track).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import acoustid
import chromaprint
from beetsplug.chroma import API_KEY

# Bits that agree between two fingerprints, at their best alignment. Measured on this
# library: the same audio 0.99; an explicit track and its edited version 0.83-0.97;
# different songs about 0.5. Above this, two files are the same song.
SAME_SONG = 0.75
MAX_OFFSET = 80  # Fingerprint items (~0.12 s each): ~10 s of silence or intro before one copy.

_warned = False


def _warn(message: str) -> None:
    global _warned
    if not _warned:
        print(f"Fingerprints: {message}", file=sys.stderr)
        _warned = True


def fingerprint(path: Path) -> tuple[float, str] | None:
    """(duration, compressed fingerprint) of an audio file; None if fpcalc fails or is missing."""
    try:
        return acoustid.fingerprint_file(os.fsdecode(path))
    except acoustid.NoBackendError:
        _warn("fpcalc (chromaprint) is not installed; fingerprint checks are skipped")
    except acoustid.FingerprintGenerationError as exc:
        print(f"Cannot fingerprint {path}: {exc}", file=sys.stderr)
    return None


def similarity(first: Path, second: Path) -> float | None:
    """How alike two audio files sound, from 0.5 (unrelated) to 1 (the same audio); None if unknown."""
    prints = [fingerprint(path) for path in (first, second)]
    if None in prints:
        return None
    a, b = (chromaprint.decode_fingerprint(compressed)[0] for _, compressed in prints)
    best = 0.0
    for offset in range(-MAX_OFFSET, MAX_OFFSET + 1):
        x, y = (a[offset:], b) if offset >= 0 else (a, b[-offset:])
        count = min(len(x), len(y))
        if count >= 50:  # ~6 s: shorter overlaps match by chance.
            agree = sum(32 - ((p ^ q) & 0xFFFFFFFF).bit_count() for p, q in zip(x[:count], y[:count], strict=True))
            best = max(best, agree / (32 * count))
    return best


def recordings(path: Path) -> set[str] | None:
    """The MusicBrainz recording IDs AcoustID links to the file's audio; None if it does not know it."""
    print_ = fingerprint(path)
    if print_ is None:
        return None
    duration, compressed = print_
    try:  # pyacoustid keeps to AcoustID's 3 requests per second.
        response = acoustid.lookup(API_KEY, compressed, duration, meta="recordingids", timeout=15)
    except acoustid.AcoustidError as exc:
        _warn(f"AcoustID lookup failed ({exc}); matching by title and length only")
        return None
    found = {recording["id"] for result in response.get("results", []) for recording in result.get("recordings", [])}
    return found or None
