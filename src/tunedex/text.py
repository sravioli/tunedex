"""Text normalization shared by lyrics matching, diff and the title_retry plugin."""

from __future__ import annotations

import re
import unicodedata


def norm_match(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").casefold()
    return "".join(ch for ch in value if ch.isalnum())


# "(Edited)", "[Clean Version]": the censored version. Only as the whole bracket: "(Come Clean)" is a title.
CLEAN_MARK = r"[(\[]\s*(?:edited|clean|censored)(?:\s+version)?\s*[)\]]"
# A trailing (...) or [...] that names an edition, not the album itself.
EDITION_SUFFIX = re.compile(
    r"\s*(?:[(\[][^()\[\]]*\b(remaster(ed)?|deluxe|expanded|edition|explicit|"
    rf"anniversary|bonus|reissue|version)\b[^()\[\]]*[)\]]|{CLEAN_MARK})\s*$",
    re.IGNORECASE,
)


def is_clean(title: str) -> bool:
    """Whether the title marks the censored version: "Sour (edited)", "Song - Album Version (Edited)"."""
    return re.search(CLEAN_MARK, title, re.IGNORECASE) is not None


def strip_edition(title: str) -> str:
    while (stripped := EDITION_SUFFIX.sub("", title)) != title:
        title = stripped
    return title.strip()
