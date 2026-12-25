"""What a command tells another program: with --json, one JSON object per line on standard output.

The contract is specs/001-cli-engine/contracts/records.md. Text for people then goes to the error output,
also that of beets and ffmpeg. beets gets the channel too (`for_beets`), and adds the steps of each album.
"""

from __future__ import annotations

import fcntl
import io
import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stdout, suppress
from copy import deepcopy
from pathlib import Path

from .pool import stops_outside_locks

VERSION = 1
NAMES = "GROOVEDEX_NAMES"  # For beets: `names`.
VARIABLE = "GROOVEDEX_RECORDS"  # For beets: the number of the open output, and the lock file.

ENDS = ("done", "found", "skip", "unchanged", "failed")  # "found" is the "done" of a preview.
STEPS = ("lookup", "matched", "gain", "cover", "files", *ENDS, "lyrics", "check", "song", "album", "artist")
PROBLEMS = (
    "no track gain", "no album gain", "no cover", "decode errors", "unreadable", "missing tags", "PMEDIA tags left",
    "a video, not a song", "not in the beets database", "in the beets database but the file is gone",
    "never copied to the library, import the album again",
    "not imported", "not removed", "not downloaded", "not on the phone", "service", "step failed",
)
NOTES = ("playlist", "rule", "server")

_IMPORTED = {"added": [], "skipped": [], "videos": []}
_DOWNLOADED = {"asked": [], "not_found": []}
_CHANGED = {"changed": []}  # The folders, IDs or files whose mark is different now.
# By form of a command: the keys of its `data`, with what they hold if there is nothing.
DATA = {
    "status": {"waiting": 0, "skipped": 0, "missing": None, "damaged": 0, "suspect": 0, "failed_downloads": 0, "new_releases": None, "auto": False},
    "import": _IMPORTED | {"dry_run": False},
    "auto": _IMPORTED,
    "check": {"checked": 0, "lyrics": {}, "warnings": []},
    "check --fine": _CHANGED,
    "check --not-fine": _CHANGED,
    "check --clean": {"removed": [], "dry_run": False},
    "download": _DOWNLOADED,
    "download --list": {"songs": []},
    "download --hide": _CHANGED,
    "download --show": _CHANGED,
    "discography": {"albums": [], "artists": []},
    "discography --all": {"albums": []},
    "discography --download": _DOWNLOADED,
    "album better": _DOWNLOADED,
    "album matches": {"matches": [], "unanswered": [], "song_list": ""},
    "album remove": {"removed": [], "dry_run": False},
    "album rematch": {"album": None, "dry_run": False},
    "album edit": {"changed": [], "folder": None, "dry_run": False},
    "album cover": {"covers": [], "cover": None},
    "covers": {"changed": [], "not_found": []},
    "mark": {"songs": []},
    "dedupe": {"albums": [], "removed": [], "dry_run": False},
    "inbox": {"folders": []},
    "inbox --hide": _CHANGED,
    "inbox --show": _CHANGED,
    "inbox --trash": {"removed": [], "dry_run": False},
    "inbox --clear": {"removed": [], "dry_run": False},
    "config": {"settings": {}},
    "replaced": {"files": [], "covers": [], "extras": []},
    "replaced --restore": {"restored": [], "dry_run": False},
    "replaced --delete": {"deleted": [], "dry_run": False},
    "hi-res": {"albums": []},
    "hi-res --hide": _CHANGED,
    "hi-res --show": _CHANGED,
    "new": {"releases": []},
    "new --hide": _CHANGED,
    "new --show": _CHANGED,
    "new --hidden": {"hidden": []},
    "discover": {"artists": []},
    "listens": {"read": 0, "matched": 0, "unknown": 0},
    "discover --hide": _CHANGED,
    "discover --show": _CHANGED,
    "discover --hidden": {"hidden": []},
    "discover --save": _CHANGED,
    "discover --unsave": _CHANGED,
    "discover --saved": {"saved": []},
    "playlist": {"file": None, "change": None, "missing": [], "found": [], "dry_run": False},
    "playlist --mix": {"file": None, "dry_run": False},
    "playlist --smart": {"files": [], "dry_run": False},
    "playlist --listenbrainz": {"playlists": [], "dry_run": False},
    "phone": {"made": [], "removed": [], "size": 0, "sent": 0, "deleted": 0, "dry_run": False},
    "backup": {"file": None, "dry_run": False},
    "diff": {"only_first": [], "only_second": [], "missing": [], "better": []},
    "lyrics": {"word": 0, "line": 0, "plain": 0, "none": 0, "kept": 0, "dry_run": False},
    "tags": {"songs": 0, "dry_run": False},
    "tags --from-files": {"changed": []},
    "search": {"songs": [], "file": None},
    "search --albums": {"albums": [], "file": None},
    "server": {"answered": False},
    "share": {"sent": 0},
    "stats": {"songs": 0, "seconds": 0, "bytes": 0, "by": {}},
    "album info": {"album": None, "songs": []},
}

names: dict[str, str] = {}  # Of a folder that is only there for this run: the file that the person knows, such as its zip.

secrets: set[str] = set()  # The keys that were read from the settings: never in a record.


class Lasting(io.FileIO):
    """An output that nobody may read to its end."""

    def write(self, data) -> int:
        try:
            return super().write(data)
        except OSError:  # The reader is gone, the terminal is closed or the disk is full.
            nothing = os.open(os.devnull, os.O_WRONLY)
            os.dup2(nothing, self.fileno())  # Also for the programs that start later.
            os.close(nothing)
            return len(data)


def outlast_the_reader() -> None:
    """Go on with the work when the reader of the text goes away (`groovedex import ... | head`). Stopping in the middle of it
    could lose something, and beets would end as if it had done everything. Here and in beets."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is not None and stream is getattr(sys, f"__{name}__"):
            stream.flush()
            setattr(sys, name, io.TextIOWrapper(
                io.BufferedWriter(Lasting(stream.fileno(), "wb", closefd=False)), encoding=stream.encoding,
                errors="backslashreplace",  # A file name may not be UTF-8.
                line_buffering=stream.line_buffering or stream.write_through))


class Channel:
    """The output for records. One thread writes: a stop comes to the main thread, and so never cuts a line."""

    def __init__(self, output: int, lock: str) -> None:
        self.output, self.lock = output, lock
        self.writer = ThreadPoolExecutor(1)

    def write(self, record: dict) -> None:
        line = json.dumps({"v": VERSION} | record).encode() + b"\n"
        with suppress(RuntimeError), stops_outside_locks():  # A thread that is still at work after a stop: the result is written.
            self.writer.submit(self._write, line).result()

    def _write(self, line: bytes) -> None:
        if self.output < 0:
            return
        try:
            with open(self.lock) as lock:  # Against beets, which writes at the same time.
                fcntl.flock(lock, fcntl.LOCK_EX)
                while line:
                    line = line[os.write(self.output, line):]
        except OSError:  # The reader is gone, or the disk is full: the work goes on.
            self.output = -1


class Run:
    """The command that runs: what its result will say."""

    def __init__(self, form: str) -> None:
        self.form, self.data, self.problems, self.ended = form, deepcopy(DATA.get(form, {})), 0, False
        self.notes: list[dict] = []


_channel: Channel | None = None
_run = Run("")


@contextmanager
def recording(form: str, wanted: bool):
    """Count the problems of a command, and with `wanted` give its records on standard output."""
    global _channel, _run
    before, _run = (_channel, _run), Run(form)
    try:
        if not wanted:
            _channel = None
            yield
            return
        sys.stdout.flush()
        output = os.dup(1)
        with tempfile.NamedTemporaryFile(prefix="groovedex-records-") as lock, redirect_stdout(sys.stderr):
            _channel = Channel(output, lock.name)
            os.dup2(2, 1)  # For the programs that this one starts.
            try:
                yield
            finally:
                _channel.writer.shutdown()
                os.dup2(output, 1)
                os.close(output)
    finally:
        _channel, _run = before


def active() -> bool:
    return _channel is not None


def for_beets() -> dict:
    """The options of subprocess.Popen that give beets the channel."""
    if _channel is None or _channel.output < 0:
        return {}
    return {"pass_fds": (_channel.output,), "env": os.environ | {VARIABLE: f"{_channel.output}:{_channel.lock}", NAMES: json.dumps(names)}}


def join() -> None:
    """In beets: use the channel of the groovedex that started it, if there is one."""
    global _channel
    if value := os.environ.pop(VARIABLE, ""):
        output, _, lock = value.partition(":")
        _channel = Channel(int(output), lock)
    names.update(json.loads(os.environ.pop(NAMES, "{}")))


def called(path: Path | str) -> str:
    """How the person knows this path: see `names`."""
    return next((names[str(one)] for one in (Path(path), *Path(path).parents) if str(one) in names), str(path)) if names else str(path)


def progress(step: str, path: Path | str | None = None, done: int | None = None, total: int | None = None) -> None:
    """`path`: the album folder or the song; None for a step of the whole task."""
    assert step in STEPS, step
    if _channel:
        _channel.write({"type": "progress", "step": step, "path": None if path is None else called(path), "done": done, "total": total})


def problem(name: str, path: Path | str | None = None, text: str = "") -> None:
    """Something that was asked for and did not work: the command then ends with code 1."""
    assert name in PROBLEMS, name
    _run.problems += 1
    if _channel:
        _channel.write({"type": "problem", "problem": name, "path": None if path is None else called(path), "text": clean(text)})


def note(kind: str, text: str) -> None:
    """Something beside the work went wrong, such as a playlist that cannot be written. The command has still worked."""
    assert kind in NOTES, kind
    print(clean(text), file=sys.stderr)
    _run.notes.append({"kind": kind, "text": clean(text)})


def data(**values) -> None:
    """What was changed or found, for the result. Lists grow. What is not part of this command's data is passed
    over: an import runs the check too, for example."""
    for name, value in values.items():
        if name in _run.data:
            _run.data[name] = _run.data[name] + value if isinstance(value, list) else value


def result(code: int, error: str | None = None, declined: bool = False) -> int:
    """Write the last record. Returns the exit code: a command with problems never ends with 0."""
    code = code or int(_run.problems > 0)
    outcome = ("ok" if code == 0 else "stopped" if code == 130 else "declined" if declined
               else "failed" if error or not _run.problems else "problems")
    if _channel and not _run.ended:  # A stop may come right after it.
        _run.ended = True
        _channel.write({"type": "result", "command": _run.form.partition(" --")[0], "outcome": outcome, "code": code,
                        "problems": _run.problems, "error": error and clean(error), "data": _run.data}
                       | ({"notes": _run.notes} if _run.notes else {}))
    return code


def clean(text: str) -> str:
    """The text without a key: a service may answer with the one that it got."""
    for secret in secrets:
        if len(secret) < 8:  # No key is that short, and it may be in any word.
            continue
        text = text.replace(secret, "***")
    return text


def read(line: str | bytes) -> dict | None:
    """The record in a line; None for what this version does not know."""
    try:
        record = json.loads(line)
    except ValueError:
        return None
    return record if isinstance(record, dict) and record.get("type") in ("progress", "problem", "result") else None


def later(before: str, step: str) -> str:
    """The step of an album that counts. `unchanged` and `failed` come at the end of a beets run, for all its folders."""
    return before if step in ("unchanged", "failed") and before in ENDS else step
