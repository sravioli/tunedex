"""The only place that asks the person something."""

from __future__ import annotations

import sys

from . import records


class NoAnswer(ValueError):
    """A question that nobody can answer: wrong use, as an option answers it."""


class Declined(Exception):
    """The person said no. The text says what that means."""


def possible() -> bool:
    """Whether a person can answer: not with --json, nor from a script."""
    return sys.stdin is not None and sys.stdin.isatty() and not records.active()


def need(instead: str) -> None:
    """Call this before the work, also before a long search, if a question will come. `instead`: how to do without it."""
    if not possible():
        raise NoAnswer(f"this asks a question, and nobody can answer it here: {instead}")


def confirm(question: str, instead: str, declined: str, default: bool = False) -> None:
    """Go on only with a yes. Enter is the `default`."""
    need(instead)
    try:
        answer = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    except EOFError:
        answer = "no"
    if not (answer in ("y", "yes") or default and not answer):
        raise Declined(declined)
