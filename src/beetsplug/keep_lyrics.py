"""Keep the lyrics of a file that is imported.

from_scratch clears the item's fields when a match is applied, so the lyrics in the
file would be lost. And for FLAC and Ogg, beets reads only LYRICS: some taggers write
UNSYNCEDLYRICS instead, which the scrub plugin deletes. This plugin puts them back before
the files are copied and scrubbed. After the import groovedex looks for better ones
(groovedex/lyrics), and those of the file count as one source.
"""

from __future__ import annotations

import os

from beets.plugins import BeetsPlugin
from mediafile import MediaFile
from mutagen import File as MutagenFile

# Vorbis comment names, as mutagen gives them (case does not matter).
OTHER_LYRICS_TAGS = ("UNSYNCEDLYRICS", "UNSYNCED LYRICS")


def own_lyrics(path: str) -> str:
    try:
        return (MediaFile(path).lyrics or "").strip() or other_lyrics(path)
    except Exception:  # An unreadable file: beets reports it itself.
        return ""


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
        self.import_stages = [self.fill]

    def fill(self, session, task) -> None:
        for item in task.imported_items():
            if not item.get("lyrics"):
                text = own_lyrics(os.fsdecode(item.path))
                if text:
                    item["lyrics"] = text
                    item.store()
                    self._log.debug("kept the lyrics of {}", item.path)
