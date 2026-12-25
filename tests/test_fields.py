"""The fields that groovedex adds to the beets database (007, foundation)."""

import sqlite3
import time

from beets.library import Album, Item, Library
from test_groovedex import library_item

from beetsplug.more_tags import CREDITS, MoreTagsPlugin
from groovedex import fields


def test_ranges_and_order_of_our_fields(tmp_path):
    db, root = tmp_path / "x.db", tmp_path / "lib"
    library = fields.open_library(root, db)
    now = time.time()
    for name, values in {"a": {"plays": 10, "rating": 5, "last_played": now}, "b": {"plays": 9, "rating": 1, "favorite": True, "last_played": now - 800 * 86400},
                         "c": {"plays": 0}, "d": {}}.items():
        item = library_item(root, name)
        item.update(values)
        library.add(item)
    library = fields.open_library(root, db)

    def found(*query):
        return [item.title for item in library.items(list(query))]
    assert found("plays:9..", "plays-") == ["a", "b"]  # As text, "9" is more than "10".
    assert found("plays:0") == ["c"] and found("rating:2..5") == ["a"] and found("favorite:yes") == ["b"]
    assert found("last_played:-1y..") == ["a"]
    a, d = library.items("title:a").get(), library.items("title:d").get()
    assert a.plays == 10 and d.get("plays") is None and d.get("favorite") is None


def test_several_names_in_one_field(tmp_path):
    db, root = tmp_path / "x.db", tmp_path / "lib"
    library = fields.open_library(root, db)
    item = library_item(root, "a")
    item["producers"] = ["Butch Vig", "Rich Costey"]
    library.add(item)
    with sqlite3.connect(db) as raw:
        assert raw.execute("SELECT value FROM item_attributes WHERE key = 'producers'").fetchone() == ("Butch Vig\\␀Rich Costey",)
    assert fields.open_library(root, db).items("producers:costey").get()["producers"] == ["Butch Vig", "Rich Costey"]


def test_a_database_from_before(tmp_path):
    db, root = tmp_path / "x.db", tmp_path / "lib"
    Library(str(db), directory=str(root)).add_album([library_item(root, "a", album="A")])
    library = fields.open_library(root, db)
    assert library.items().get().get("rating") is None and library.albums().get().get("extras") is None
    assert {"title", "rating", "producers"} <= fields.names(library) and "extras" not in fields.names(library)


def test_beets_still_keeps_types_in_that_place():
    """`_types` is internal to beets. If this fails after an update of beets, searches in our fields find nothing: see `open_library`."""
    assert isinstance(Item._types, dict) and isinstance(Album._types, dict)
    assert set(CREDITS) == set(fields.CREDITS) and MoreTagsPlugin.item_types is fields.TYPES
