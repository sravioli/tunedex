"""Tracks that are probably less than they claim: hi-res made from CD audio, FLAC made from MP3."""

from __future__ import annotations

import fcntl
import json
import subprocess
from pathlib import Path

import numpy as np
from mutagen import File as MutagenFile

from .config import write_whole
from .diff import track_quality

# Of 70 songs, 66 made from MP3 320 drop by more, and no genuine one. Those made from MP3 V0 and AAC 256
# look like the original: neither the drop nor the gaps of the encoder tell them apart.
LIMIT = 25  # dB.
SECONDS = 60  # shortcut: only this part of a track is analyzed; read it all if fakes get through.


def cutoff_hz(samples: np.ndarray, rate: int) -> float | None:
    """Frequency of a cliff left by a lossy encoder or a resampler: a drop of more than 25 or 35 dB
    within about 1 kHz, with nothing above it. Real recordings roll off gradually."""
    n = 8192
    frames = len(samples) // n
    if frames < 4:
        return None
    window = np.hanning(n)
    power = np.zeros(n // 2 + 1)
    for i in range(frames):
        power += np.abs(np.fft.rfft(samples[i * n:(i + 1) * n] * window)) ** 2
    db = 10 * np.log10(np.convolve(power / frames, np.ones(9) / 9, mode="same") + 1e-30)
    freqs = np.fft.rfftfreq(n, 1 / rate)
    top = rate / 2 * 0.98
    limit = LIMIT if rate <= 48000 else 35  # Hi-res recordings can drop by 34 dB.
    for f in np.arange(10000, top - 1500, 100):
        before = np.median(db[(freqs >= f - 1200) & (freqs < f - 200)])
        after = np.percentile(db[(freqs > f + 300) & (freqs < top)], 90)
        if before - after > limit:
            edge = freqs[(freqs >= f - 200) & (freqs <= f + 1500) & (db > before - 20)]
            return float(edge.max()) if edge.size else float(f)
    return None


def judge(samples: np.ndarray, rate: int, bits: int) -> list[str]:
    """What is suspect about 32-bit `samples` (frames x channels) of a lossless file."""
    notes = []
    cut = cutoff_hz(samples.mean(axis=1, dtype=np.float64) / 2**31, rate) if samples.size else None
    if cut and rate <= 48000 and cut < 21000:
        notes.append(f"probably made from a lossy file: the sound stops at {cut / 1000:.1f} kHz")
    elif cut and rate > 48000 and cut < 25000:
        notes.append(f"probably upsampled: {rate / 1000:g} kHz, but the sound stops at {cut / 1000:.1f} kHz")
    if bits > 16 and samples.size:
        used = int(np.bitwise_or.reduce(samples, axis=None))
        if used and not used & 0xFFFF:
            notes.append(f"{bits}-bit file with only 16-bit audio in it")
    return notes


def start_of(info) -> float:
    """The second at which the part to look at begins: not in the quiet start of a song."""
    return min(30.0, info.length * 0.3)


def analyze(path: Path, info) -> list[str] | None:
    """The suspicions about one file, none if it is lossy; None if ffmpeg cannot read it."""
    if not track_quality(path, info)[0]:
        return []
    channels = getattr(info, "channels", 0) or 2
    try:
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start_of(info)), "-t", str(SECONDS), "-i", str(path),
             "-map", "0:a:0", "-ac", str(channels), "-f", "s32le", "-"], capture_output=True)
    except FileNotFoundError:
        return None
    if result.returncode:
        return None  # `groovedex check` decodes the file and reports the error.
    whole = len(result.stdout) // (4 * channels) * channels
    samples = np.frombuffer(result.stdout, dtype="<i4", count=whole).reshape(-1, channels)
    return judge(samples, info.sample_rate, getattr(info, "bits_per_sample", 0) or 0)


class Verdicts:
    """The suspicions about the tracks of a library, kept in a JSON file: {path: {"stamp", "notes", "ok"}}.

    A track is analyzed again only when other audio takes its path; new tags do not count.
    `ok` is the user's word that a suspect track is fine.
    """

    def __init__(self, record: Path) -> None:
        self.record = record
        self.entries = self._read()
        self.changed: set[str] = set()

    def _read(self) -> dict[str, dict]:
        try:
            return json.loads(self.record.read_text(encoding="utf-8"))
        except (FileNotFoundError, IsADirectoryError):  # A directory: no record is configured ("").
            return {}

    def notes(self, path: Path) -> list[str]:
        """The suspicions about `path`, from the record or by analyzing it now."""
        try:
            info = MutagenFile(path).info
            old_stamp = f"{info.sample_rate}/{getattr(info, 'bits_per_sample', 0)}/{info.length:.4f}"
            stamp = f"{old_stamp}/{getattr(info, 'md5_signature', 0) or 0:x}"  # Of the audio alone, in FLAC files.
        except Exception:  # mutagen raises many kinds; an unreadable file is not a suspect one.
            return []
        entry = self.entries.get(str(path))
        if entry and entry["stamp"] == old_stamp:  # From before the checksum was in it.
            entry["stamp"] = stamp
            self.changed.add(str(path))
        # Judged with the old limit of 35 dB, and maybe a fake: judge it again.
        old = entry and not entry["notes"] and info.sample_rate <= 48000 and entry.get("limit") != LIMIT
        if not entry or entry["stamp"] != stamp or old:
            if (notes := analyze(path, info)) is None:
                return []  # Not recorded: ffmpeg may work the next time.
            entry = {"stamp": stamp, "notes": notes, "ok": False, "limit": LIMIT}
            self.entries[str(path)] = entry
            self.changed.add(str(path))
        return [] if entry["ok"] else entry["notes"]

    def set_ok(self, path: Path, ok: bool) -> None:
        self.entries[str(path)]["ok"] = ok
        self.changed.add(str(path))

    def take(self, path: Path) -> dict | None:
        """Remove the entry of a file that leaves this path, and return it."""
        self.changed.add(str(path))
        return self.entries.pop(str(path), None)

    def put(self, path: Path, entry: dict | None) -> None:
        """Set the entry of a file that arrives at this path; None: it was never analyzed."""
        self.take(path)
        if entry:
            self.entries[str(path)] = entry

    def save(self) -> None:
        """Write the new verdicts, keeping those another run wrote meanwhile."""
        if not self.changed:
            return
        with self.record.with_suffix(".lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            merged = {path: entry for path, entry in self._read().items() if path not in self.changed}
            merged |= {path: self.entries[path] for path in self.changed if path in self.entries}
            write_whole(self.record, json.dumps(merged, indent=0))
        self.changed.clear()
