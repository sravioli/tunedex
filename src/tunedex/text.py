"""Text normalization shared by lyrics matching, diff and the title_retry plugin."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache


@lru_cache(maxsize=65536)  # The page compares the same names every few seconds.
def norm_match(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").casefold()
    # The Japanese voicing marks make other letters, unlike accents. A name of symbols only ("÷") stays as it is.
    return "".join(ch for ch in value if ch.isalnum() or ch in "\u3099\u309a") or value.strip()


# "(Edited)", "[Clean Version]": the censored version; "(Radio Edit)", "(Edit)": the radio version. Only as
# the whole bracket, or after " - ": "(Come Clean)" is part of a title.
CLEAN_MARK = r"[(\[]\s*(?:edited|clean|censored)(?:\s+version)?\s*[)\]]|\s-\s+(?:edited|clean)\b"
RADIO_MARK = (r"[(\[]\s*(?:radio\s+(?:edit|version|mix)|(?:single\s+)?edit)\s*[)\]]"
              r"|\s-\s+radio\s+(?:edit|version|mix)\b")
BRACKETED_MARK = (r"[(\[]\s*(?:edited|clean|censored|radio\s+(?:edit|version|mix)|(?:single\s+)?edit)"
                  r"(?:\s+version)?\s*[)\]]")
# Another take of the song, not an edition of it: "(Acoustic Version)" is not "(2011 Version)".
OTHER_TAKE = r"(?![^()\[\]]*\b(?:acoustic|demo|instrumental|live|unplugged|remix|mix|stripped|orchestral|piano)\b)"
# A trailing (...) or [...] that names an edition, not the album itself.
EDITION_SUFFIX = re.compile(
    rf"\s*(?:[(\[]{OTHER_TAKE}[^()\[\]]*\b(remaster(ed)?|deluxe|expanded|edition|explicit|"
    # Not any version: "(Taylor's Version)" and "(Spanish Version)" are other recordings.
    rf"anniversary|bonus|reissue|(?:album|original|standard|single|main|lp|\d{{4}})\s+version)\b[^()\[\]]*[)\]]|{BRACKETED_MARK})\s*$",
    re.IGNORECASE,
)


VERSIONS = ("explicit", "clean", "radio")


# The same versions in a MusicBrainz disambiguation: "clean", "radio edit", "single edit";
# "explicit" and "album version – dirty" are the album version.
RADIO_WORDS = re.compile(r"\b(?:radio\s+(?:edit|version|mix)|single\s+edit)\b", re.IGNORECASE)
CLEAN_WORDS = re.compile(r"\b(?:clean|edited|censored)\b", re.IGNORECASE)


def version_kind(title: str, disambiguation: str = "") -> str:
    """Which version of a song a track is: "radio" ("Song (Radio Edit)", "Song (Edit)"), "clean" ("Sour
    (edited)", "Song - Album Version (Edited)") or else "explicit" (the album version). The
    title decides; an unmarked title, its MusicBrainz disambiguation ("clean")."""
    if re.search(RADIO_MARK, title, re.IGNORECASE):
        return "radio"
    if re.search(CLEAN_MARK, title, re.IGNORECASE):
        return "clean"
    if RADIO_WORDS.search(disambiguation):
        return "radio"
    return "clean" if CLEAN_WORDS.search(disambiguation) else "explicit"


# "Song (Live)", "Song (Live at Wembley)", "Song - Live".
# Not "Song (Where We Live)" or "Alive (Live Your Life)".
LIVE_TITLE = re.compile(r"[(\[](?:[^()\[\]]*[,;/-]\s*|(?:recorded|acoustic|\d{4})\s+)?live"
                        r"(?:\s*[)\]]|\s*[,;:/-]|\s+(?:at|in|from|on|version|session|acoustic|recording|take|mix|edit|bonus|\W?\d)[^()\[\]]*[)\]])"
                        r"|\s-\s+live\b", re.IGNORECASE)
LIVE_WORD = re.compile(r"\blive\b", re.IGNORECASE)


def is_live(title: str, disambiguation: str = "", release_types: str = "") -> bool:
    """A live recording, by its title, its MusicBrainz disambiguation ("live, 1993-11-18: ...")
    or its release types ("album; live")."""
    return bool(LIVE_TITLE.search(title) or LIVE_WORD.search(disambiguation) or LIVE_WORD.search(release_types))


def strip_edition(title: str) -> str:
    while (stripped := EDITION_SUFFIX.sub("", title)) != title:
        title = stripped
    return title.strip()
