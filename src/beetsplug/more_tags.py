"""Take the credits that MusicBrainz has for a song and beets leaves out, and write them and the IDs of other services to the files.

beets reads composers, lyricists, arrangers and remixers only. Many songs name a "writer" instead, for words
and music: that is the composer here, unless MusicBrainz also has one. Only what is said of the song itself counts:
a producer of the release may have made some of its songs only.
"""

from __future__ import annotations

from typing import ClassVar

from beets.plugins import BeetsPlugin
from mediafile import (
    ASFStorageStyle,
    ListMediaField,
    ListStorageStyle,
    MediaField,
    MP3DescStorageStyle,
    MP3ListDescStorageStyle,
    MP3ListPeopleStorageStyle,
    MP3ListStorageStyle,
    MP4ListStorageStyle,
    MP4StorageStyle,
    StorageStyle,
)

from groovedex.fields import ALBUM_TYPES, SERVICES, TYPES

# Field: the relations of MusicBrainz, the tag, and how MP3 files hold it. The names are those of Picard.
CREDITS = {
    "producers": (("producer",), "PRODUCER", MP3ListPeopleStorageStyle("TIPL", involvement="producer")),
    "engineers": (("engineer", "recording", "sound", "audio", "mastering"), "ENGINEER", MP3ListPeopleStorageStyle("TIPL", involvement="engineer")),
    "mixers": (("mix",), "MIXER", MP3ListPeopleStorageStyle("TIPL", involvement="mix")),
    "djmixers": (("mix-DJ",), "DJMIXER", MP3ListPeopleStorageStyle("TIPL", involvement="DJ-mix")),
    "conductors": (("conductor",), "CONDUCTOR", MP3ListStorageStyle("TPE3")),
    "performers": (("performer", "instrument", "vocal", "performing orchestra"), "PERFORMER", MP3ListDescStorageStyle("PERFORMER")),
}
# How a file holds each field that beets does not know. groovedex/facts.py reads them without the plugin.
MEDIA = {field: ListMediaField(mp3, MP4ListStorageStyle(f"----:com.apple.iTunes:{tag}"), ListStorageStyle(tag), ASFStorageStyle(f"WM/{tag.title()}"))
         for field, (_, tag, mp3) in CREDITS.items()} | {
    f"{service}_album_id": MediaField(MP3DescStorageStyle(tag), MP4StorageStyle(f"----:com.apple.iTunes:{tag}"), StorageStyle(tag), ASFStorageStyle(tag))
    for service in SERVICES for tag in [f"{service.upper()}_ALBUM_ID"]}


def performer(relation) -> str:
    """The name, with what the person played or sang: "Stephen Carpenter (guitar)"."""
    parts = ", ".join(relation.get("attributes") or ()) or {"vocal": "vocals", "performing orchestra": "orchestra"}.get(relation["type"], "")
    return relation["artist"]["name"] + (f" ({parts})" if parts else "")


def credits(recording) -> dict[str, list[str]]:
    relations = recording.get("artist_relations") or []
    found = {field: list(dict.fromkeys(performer(relation) if field == "performers" else relation["artist"]["name"]
                                       for relation in relations if relation["type"] in kinds))
             for field, (kinds, *_) in CREDITS.items()}
    return {field: names for field, names in found.items() if names}


def writers(recording) -> dict:
    """The writers of the song as its composers, if MusicBrainz names no composer."""
    people = [relation for work in recording.get("work_relations") or [] if work["type"] == "performance"
              for relation in work["work"].get("artist_relations") or []]
    if any(relation["type"] == "composer" for relation in people):
        return {}
    artists = list({relation["artist"]["id"]: relation["artist"] for relation in people if relation["type"] == "writer"}.values())
    return {"composers": [artist["name"] for artist in artists], "composers_ids": [artist["id"] for artist in artists],
            "composer_sort": ", ".join(artist["sort_name"] for artist in artists)} if artists else {}


def country(release) -> dict[str, str]:
    """The country of the first album artist. Not that of the release, which beets has."""
    code = next((credit["artist"].get("country") for credit in release.get("artist_credit") or []), None)
    return {"artist_country": code} if code else {}


class MoreTagsPlugin(BeetsPlugin):
    item_types: ClassVar = TYPES
    album_types: ClassVar = ALBUM_TYPES

    def __init__(self) -> None:
        super().__init__()
        for field, media in MEDIA.items():
            self.add_media_field(field, media)
        self.register_listener("mb_track_extract", lambda data: credits(data) | writers(data))
        self.register_listener("mb_album_extract", lambda data: country(data))
