"""Text normalization shared by lyrics matching, diff and the title_retry plugin."""

from __future__ import annotations

import re
import unicodedata


def norm_match(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").casefold()
    return "".join(ch for ch in value if ch.isalnum())


# A trailing (...) or [...] that names an edition, not the album itself.
EDITION_SUFFIX = re.compile(
    r"\s*[(\[][^()\[\]]*\b(remaster(ed)?|deluxe|expanded|edition|explicit|"
    r"anniversary|bonus|reissue|version)\b[^()\[\]]*[)\]]\s*$",
    re.IGNORECASE,
)


def strip_edition(title: str) -> str:
    while (stripped := EDITION_SUFFIX.sub("", title)) != title:
        title = stripped
    return title.strip()
