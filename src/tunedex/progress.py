"""How far an import is, album by album, and what the check found, for the web page.

The page names a file in $TUNEDEX_PROGRESS; the import and its beets runs add a line to it at each
step. Without that variable nothing is written. Not on stdout: beets' threads would cut the lines.
"""

from __future__ import annotations

import json
import os
from contextlib import suppress
from pathlib import Path

VARIABLE = "TUNEDEX_PROGRESS"
# How an album can end; "found" is the "done" of a preview.
RESULTS = ("done", "found", "skip", "unchanged", "failed")


def report(folder: Path | str, step: str) -> None:
    """`folder`: the album folder in the source, or "" for a step of the whole import."""
    if path := os.environ.get(VARIABLE):
        # One write in append mode: the lines of two threads or programs never mix.
        with suppress(OSError), open(path, "ab", buffering=0) as file:  # The page may be gone: the import goes on.
            file.write(json.dumps([str(folder), step]).encode() + b"\n")


def problems(found: dict[str, list[str]]) -> None:
    """What the check found: the files (relative to the library), by problem."""
    for problem, names in found.items():
        for name in names:
            report(name, f"!{problem}")


def finish(folders: list[Path], failed: bool = False) -> None:
    """beets is through with these folders: those without a result had nothing to import."""
    for folder in folders:
        report(folder, "failed?" if failed else "unchanged?")


def read(path: Path) -> tuple[dict[str, str], dict[str, list[str]]]:
    """The last step of each folder, and the files by problem.
    A step with "?" only counts if the folder has no result yet."""
    steps: dict[str, str] = {}
    found: dict[str, list[str]] = {}
    try:
        lines = path.read_bytes().split(b"\n")[:-1]  # The last one is empty or not complete.
    except FileNotFoundError:
        return steps, found
    for line in lines:
        folder, step = json.loads(line)
        if step.startswith("!"):
            found.setdefault(step[1:], []).append(folder)
        elif not step.endswith("?") or steps.get(folder) not in RESULTS:
            steps[folder] = step.rstrip("?")
    return steps, found
