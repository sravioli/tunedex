"""Searches in the language of beets: `year:1990..1999 bitdepth:24`. beets finds nothing for a field that does not
exist, without a word. Here that is an error."""

from __future__ import annotations

import difflib
import re
import shlex

from beets.dbcore.query import ParsingError
from beets.library import Item, Library
from beets.library.queries import parse_query_parts

from .fields import names

FIELD = re.compile(r"[-^]?([^\s:\\/]+):")


class WrongQuery(ValueError):
    """A search that cannot be. `meant`: the name of a field that is nearly the one in it."""

    def __init__(self, text: str, meant: str | None = None) -> None:
        super().__init__(text + (f" Did you mean {meant!r}?" if meant else ""))
        self.meant = meant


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
                raise WrongQuery(f"There is no field {field!r}.", field.lower())
            if near := difflib.get_close_matches(field.lower(), sorted(known), 1, 0.7):
                raise WrongQuery(f"There is no field {field!r}.", near[0])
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
