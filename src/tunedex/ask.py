"""The only place that asks the person something."""

from __future__ import annotations

import getpass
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
        agreed = yes(question, default)
    except EOFError:
        agreed = False
    if not agreed:
        raise Declined(declined)


def yes(question: str, default: bool = False) -> bool:
    answer = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return answer in ("y", "yes") or default and not answer


def text(question: str, now: str = "", secret: bool = False) -> str:
    """What the person types. Enter is `now`, and - is nothing. Of a secret, only that there is one is shown."""
    shown = f" [{'set' if secret else now}]" if now else ""
    answer = (getpass.getpass if secret else input)(f"{question}{shown}: ").strip()
    return "" if answer == "-" else answer or now
