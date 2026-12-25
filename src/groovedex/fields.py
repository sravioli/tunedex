"""The fields that groovedex adds to the songs and albums in the beets database: one name and one type for each
(specs/007-beets/data-model.md). beets finds nothing, and says nothing, in a range of a field without a type."""

from __future__ import annotations

import json
from pathlib import Path

from beets.dbcore import types
from beets.dbcore.query import NumericQuery
from beets.dbcore.sort import FixedFieldSort
from beets.library import Album, Item, Library

CREDITS = ("producers", "engineers", "mixers", "djmixers", "conductors", "performers")
SERVICES = ("discogs", "bandcamp", "spotify", "deezer", "tidal")  # Those of `external_ids` in the beets configuration.

TYPES = {
    **dict.fromkeys(CREDITS, types.MULTI_VALUE_DSV),
    **{f"{service}_album_id": types.STRING for service in SERVICES},
    "vinyl": types.STRING,
    "rating": types.INTEGER,  # 1 to 5.
    "favorite": types.BOOLEAN,  # Yes, or absent.
    "edited": types.STRING,  # JSON: {field: {"to", "was"}}.
    "plays": types.INTEGER,  # Absent: not known. 0: never played.
    "last_played": types.DATE,
    "artist_country": types.STRING,
    "source_path": types.PathType(),
}
ALBUM_TYPES = {
    "art_source": types.STRING,
    "extras": types.STRING,  # JSON: the names of the files in its folder that came along.
}

MARKS = ("rating", "favorite", "edited")  # What a person gave a song. It lasts as long as the song is here, in whatever file.


def edits(item: Item) -> dict[str, dict]:
    """The fields that a person changed by hand: {field: {"to", "was"}}."""
    return json.loads(item.get("edited") or "{}")


def original(item: Item, field: str):
    """The value of a field without the change by hand: other copies of the song have that one."""
    return edits(item).get(field, {}).get("was", item.get(field))


def marks(item: Item) -> dict:
    return {name: item[name] for name in MARKS if item.get(name)}


def extras(album: Album) -> list[str]:
    """The files that came along with an album: their names in its folder, such as "Scans/back.jpg"."""
    return json.loads(album.get("extras") or "[]")


class _FirstYear:
    """In a search, `year` is the year that groovedex shows and names folders by: that in which the album first came out.
    The `year` of beets is that of the edition: 2013 for a new edition of an album of 1972."""

    @property
    def field(self) -> str:
        table = f"{self.table}." if self.table else ""
        return f"COALESCE(NULLIF({table}original_year, 0), {table}year)"


class _YearQuery(_FirstYear, NumericQuery):
    def match(self, obj) -> bool:
        return super().match({self.field_name: obj.get("original_year") or obj.get("year") or 0})


class _YearSort(_FirstYear, FixedFieldSort):
    def sort(self, objs):
        return sorted(objs, key=lambda obj: obj.get("original_year") or obj.get("year") or 0, reverse=not self.ascending)


class _Year(types.Integer):
    query = _YearQuery


def open_library(library: Path, library_db: Path) -> Library:
    """The library with the types of our fields. beets has them from its plugins, which are not loaded here."""
    if not TYPES.items() <= Item._types.items():
        Item._types = {**Item._types, **TYPES, "year": _Year()}
        Item._sorts = {**Item._sorts, "year": _YearSort}
        Album._types = {**Album._types, **ALBUM_TYPES}
    return Library(str(library_db), directory=str(library))


def names(library: Library) -> set[str]:
    """Every field that a search for songs can use."""
    with library.transaction() as tx:
        found = {row[0] for row in tx.query("SELECT DISTINCT key FROM item_attributes")}
    return found | set(Item.all_keys()) | set(TYPES)
