"""Searches in the language of beets: `year:1990..1999 bitdepth:24`. beets finds nothing for a field that does not
exist, without a word. Here that is an error."""

from __future__ import annotations

import difflib
import functools
import re
import shlex
from importlib.util import find_spec
from pathlib import Path

import yaml
from beets.dbcore.query import ParsingError
from beets.library import Item, Library
from beets.library.queries import parse_query_parts

from .fields import names

FIELD = re.compile(r"[-^]?([^\s:\\/]+):")


class WrongQuery(ValueError):
    """A search that cannot be. `wrong`: the name in it that is no field. `meant`: a field that is nearly that one."""

    def __init__(self, text: str, meant: str | None = None, wrong: str | None = None) -> None:
        super().__init__(text + (f" Did you mean {meant!r}?" if meant else ""))
        self.meant, self.wrong = meant, wrong


def check(library: Library, text: str) -> list[str]:
    """The parts of a search, for beets. Raises WrongQuery."""
    try:
        parts = shlex.split(text)
    except ValueError as exc:
        raise WrongQuery(f"The search has a quotation mark that does not end: {text}") from exc
    known, checked = names(library), []
    for part in parts:
        word = part.rstrip(",")
        sorts = len(word) > 1 and word[-1] in "+-" and ":" not in word
        found = None if sorts else FIELD.match(word)
        field = word[:-1] if sorts else found[1] if found else None
        if field and field not in known:
            if field.lower() in known:
                raise WrongQuery(f"There is no field {field!r}.", field.lower(), field)
            if near := difflib.get_close_matches(field.lower(), sorted(known), 1, 0.7):
                raise WrongQuery(f"There is no field {field!r}.", near[0], field)
            if sorts:
                raise WrongQuery(f"There is no field {field!r} to sort by.")
            part = part.replace(":", "\\:")  # Plain words, such as the title "Re:Stacks".
        checked.append(part)
    try:
        parse_query_parts(checked, Item)
    except ParsingError as exc:
        raise WrongQuery(f"The search is not right: {exc}") from exc
    return checked


def songs(library: Library, text: str) -> list[Item]:
    """The songs that fit, in the order that the search asks for. Always songs, never albums: beets does not see our
    fields in a search for albums."""
    return list(library.items(check(library, text)))


@functools.cache
def _families() -> dict[str, str]:
    """The broad genre of each genre, from the tree of the plugin `lastgenre` of beets: a file, so nobody is asked."""
    found: dict[str, str] = {}

    def add(branch, broad: str) -> None:
        for one in branch:
            name, below = next(iter(one.items())) if isinstance(one, dict) else (one, [])
            # There it is below "rock", some of it below "alternative rock". People look for metal under Metal.
            here = "metal" if name.split()[-1] == "metal" else broad or name
            found.setdefault(name, here)
            add(below or [], here)
    # Not imported: the plugin itself is of no use here, and slow to load.
    add(yaml.safe_load(Path(find_spec("beetsplug.lastgenre").origin).with_name("genres-tree.yaml").read_text(encoding="utf-8")), "")
    return found | {"metal": "metal"}


def broad(genre: str) -> str:
    """The broad genre: Metal for Nu Metal. One that the tree lacks is its own."""
    name = _families().get(genre.strip().casefold())
    return re.sub(r"(?<![^\W_])[^\W_]", lambda letter: letter[0].upper(), name) if name else genre.strip()


def mix(items: list[Item], minutes: float) -> list[Item]:
    """Songs in random order that last no longer than that, with the same chance for each artist."""
    from beetsplug.random import random_objs
    return list(random_objs(items, "albumartist", time_minutes=minutes, equal_chance=True))
