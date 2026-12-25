"""Searches by field (007)."""

import ast
import re

import pytest
from test_groovedex import library_item

from groovedex import fields, query


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "lib"
    library = fields.open_library(root, tmp_path / "x.db")
    for album, year, bits, title in (("Drones", 2015, 24, "Psycho"), ("Showbiz", 1999, 16, "Sunburn"), ("For Emma", 2007, 16, "Re:Stacks")):
        item = library_item(root, title.replace(":", "-"), album=album, year=year, bitdepth=bits)
        item.title = title
        library.add_album([item])
    song = library.items("Psycho").get()
    song["producers"], song["plays"] = ["Robert John Lange"], 12
    song.store()
    return library


@pytest.mark.parametrize(("text", "titles"), [
    ("year:1990..1999", ["Sunburn"]), ("bitdepth:24", ["Psycho"]), ("-bitdepth:24 year+", ["Sunburn", "Re:Stacks"]), ("year-", ["Psycho", "Re:Stacks", "Sunburn"]),
    ("drones, album:showbiz year+", ["Sunburn", "Psycho"]), ("Re:Stacks", ["Re:Stacks"]), ("re:stacks year:2007", ["Re:Stacks"]), ("title::^S", ["Sunburn"]),
    ('producers:"john lange"', ["Psycho"]), ("plays:5..", ["Psycho"]), ("year:1800", []), ("muse year+", ["Sunburn", "Re:Stacks", "Psycho"])])
def test_searches(library, text, titles):
    assert [item.title for item in query.songs(library, text)] == titles


def test_the_examples_of_the_page(library):
    from groovedex import ui
    script = (ui.PAGE / "page.js").read_text()
    examples = [text for text, _ in ast.literal_eval(re.search(r"^const EXAMPLES = (\[\[.*\]\]);$", script, re.MULTILINE)[1])]
    assert len(examples) > 5 and [query.songs(library, text) for text in examples]


@pytest.mark.parametrize(("text", "said", "meant"), [
    ("yera:1995", "no field 'yera'", "year"), ("-bitdept:24", "no field 'bitdept'", "bitdepth"), ("Year:1995", "no field 'Year'", "year"),
    ("yaer+", "no field 'yaer'", "year"), ("zzqqxx+", "to sort by", None), ("producer:vig", "no field", "producers"),
    ('album:"Drones', "quotation mark", None), ("title::[", "not right", None), ("year:abc", "not right", None)])
def test_wrong_searches_say_why(library, text, said, meant):
    with pytest.raises(query.WrongQuery, match=said) as caught:
        query.songs(library, text)
    assert caught.value.meant == meant and (not meant or f"Did you mean '{meant}'?" in str(caught.value))


def test_our_own_fields_lead_to_albums(library):
    [song] = query.songs(library, "plays:1..")
    assert song.get_album().album == "Drones"


def test_the_year_is_the_one_that_groovedex_shows(library):
    for title, edition, first in (("Psycho", 2015, 1972), ("Sunburn", 1999, 0), ("Re:Stacks", 2007, 1999)):
        song = next(item for item in library.items() if item.title == title)
        song.year, song.original_year = edition, first
        song["plays"] = 1
        song.store()
    for more in ("", " plays:1"):  # beets compares in the database, and by itself as soon as one of our fields is in the search.
        def found(text, more=more):
            return [item.title for item in query.songs(library, text + more)]
        assert found("year:1970..1979") == ["Psycho"] and found("year:2015") == []
        assert sorted(found("year:1999")) == ["Re:Stacks", "Sunburn"] and found("-year:1999") == ["Psycho"]
        assert found("year+")[0] == "Psycho" and found("year-")[-1] == "Psycho"
    assert [item.title for item in query.songs(library, "year- plays+ title+")] == ["Re:Stacks", "Sunburn", "Psycho"]
