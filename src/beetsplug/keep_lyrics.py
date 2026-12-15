"""Keep lyrics that are stored in a tag beets does not read.

For FLAC and Ogg, beets reads lyrics only from LYRICS. Some taggers write
UNSYNCEDLYRICS instead: beets never sees it, and the scrub plugin then
deletes it as an unknown tag. After a match is applied (from_scratch clears
the item's fields) and before the files are copied and scrubbed, this plugin
copies such lyrics into the item, so beets keeps them and writes them as LYRICS.
"""

from __future__ import annotations

import os

from beets.plugins import BeetsPlugin
from mutagen import File as MutagenFile

# Vorbis comment names, as mutagen gives them (case does not matter).
OTHER_LYRICS_TAGS = ("UNSYNCEDLYRICS", "UNSYNCED LYRICS")


def other_lyrics(path: str) -> str:
    """Lyrics from a tag beets does not read, or ""."""
    try:
        audio = MutagenFile(path)
    except Exception:  # An unreadable file: beets reports it itself.
        return ""
    tags = getattr(audio, "tags", None)
    if not tags or not hasattr(tags, "keys"):
        return ""
    for key in tags.keys():
        if key.upper() in OTHER_LYRICS_TAGS:
            value = tags[key]
            text = str(value[0] if isinstance(value, list) else value).strip()
            if text:
                return text
    return ""


class KeepLyricsPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        self.register_listener("import_task_apply", self.import_task_apply)

    def import_task_apply(self, session, task) -> None:
        for item in getattr(task, "items", None) or []:  # Sentinel and archive tasks have no items.
            if not item.get("lyrics"):
                text = other_lyrics(os.fsdecode(item.path))
                if text:
                    item["lyrics"] = text
                    self._log.debug("kept lyrics from another tag in {}", item.path)
