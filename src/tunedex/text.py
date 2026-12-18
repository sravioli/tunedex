"""Text normalization shared by lyrics matching, diff and the title_retry plugin."""

from __future__ import annotations

import re
import unicodedata


def norm_match(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").casefold()
    return "".join(ch for ch in value if ch.isalnum())


# "(Edited)", "[Clean Version]": the censored version; "(Radio Edit)": the radio version. Only as
# the whole bracket, or after " - ": "(Come Clean)" is part of a title.
CLEAN_MARK = r"[(\[]\s*(?:edited|clean|censored)(?:\s+version)?\s*[)\]]|\s-\s+(?:edited|clean)\b"
RADIO_MARK = r"[(\[]\s*radio\s+(?:edit|version|mix)\s*[)\]]|\s-\s+radio\s+(?:edit|version|mix)\b"
BRACKETED_MARK = r"[(\[]\s*(?:edited|clean|censored|radio\s+(?:edit|version|mix))(?:\s+version)?\s*[)\]]"
# A trailing (...) or [...] that names an edition, not the album itself.
EDITION_SUFFIX = re.compile(
    r"\s*(?:[(\[][^()\[\]]*\b(remaster(ed)?|deluxe|expanded|edition|explicit|"
    rf"anniversary|bonus|reissue|version)\b[^()\[\]]*[)\]]|{BRACKETED_MARK})\s*$",
    re.IGNORECASE,
)


VERSIONS = ("explicit", "clean", "radio")


def version_kind(title: str) -> str:
    """Which version of a song the title names: "radio" ("Song (Radio Edit)"), "clean"
    ("Sour (edited)", "Song - Album Version (Edited)") or else "explicit" (the album version)."""
    if re.search(RADIO_MARK, title, re.IGNORECASE):
        return "radio"
    return "clean" if re.search(CLEAN_MARK, title, re.IGNORECASE) else "explicit"


# "Song (Live)", "Song (Live at Wembley)", "Song - Live".
LIVE_TITLE = re.compile(r"[(\[][^()\[\]]*\blive\b[^()\[\]]*[)\]]|\s-\s+live\b", re.IGNORECASE)
LIVE_WORD = re.compile(r"\blive\b", re.IGNORECASE)


def is_live(title: str, disambiguation: str = "", release_types: str = "") -> bool:
    """A live recording, by its title, its MusicBrainz disambiguation ("live, 1993-11-18: ...")
    or its release types ("album; live")."""
    return bool(LIVE_TITLE.search(title) or LIVE_WORD.search(disambiguation) or LIVE_WORD.search(release_types))


def strip_edition(title: str) -> str:
    while (stripped := EDITION_SUFFIX.sub("", title)) != title:
        title = stripped
    return title.strip()
