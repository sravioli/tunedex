"""Drop the title header that Genius puts above lyrics in other languages.

Genius pages in Italian start with `[Testo di "Song"]` (French `[Paroles de
"Song"]`, and so on), and beets keeps that line as the first line of the
lyrics. Section tags such as `[Strofa 1]` have no quoted title and stay.

A page that holds only one tag, such as `[Strumentale]` (Italian for
instrumental), becomes beets' `[Instrumental]` marker: beets knows only the
English word and would store the tag as lyrics.
"""

from __future__ import annotations

import re

from beets.plugins import BeetsPlugin
from beets.util.lyrics import INSTRUMENTAL_LYRICS

from beetsplug import lyrics

TITLE_HEADER = re.compile(r'\A\[[^\]\n]*"[^"\n]*"[^\]\n]*\]\s*')
ONLY_A_TAG = re.compile(r"\A\[[^\]\n]+\]\Z")


def clean(text: str) -> str:
    text = TITLE_HEADER.sub("", text)
    return INSTRUMENTAL_LYRICS if ONLY_A_TAG.match(text.strip()) else text


def without_title_header(scrape):
    def scrape_clean(cls, html):
        text = scrape.__func__(cls, html)
        return clean(text) if text else text
    scrape_clean.genius_clean = True
    return classmethod(scrape_clean)


class GeniusCleanPlugin(BeetsPlugin):
    def __init__(self):
        super().__init__()
        # Internal beets API (2.15): fail loudly rather than keep the header.
        if not hasattr(lyrics, "Genius") or not isinstance(lyrics.Genius.__dict__.get("scrape"), classmethod):
            raise RuntimeError("this beets version changed the Genius lyrics source; update genius_clean")
        if not getattr(lyrics.Genius.scrape, "genius_clean", False):
            lyrics.Genius.scrape = without_title_header(lyrics.Genius.__dict__["scrape"])
