"""What groovedex knows about albums and songs (007, story 2)."""

import os
import shutil

import pytest
from beets.library import Item
from test_groovedex import library_item, noise

from groovedex import facts, fields

RELEASE = "1c9f1380-2516-4fc9-a3e6-f9f61941d090"


@pytest.fixture
def library(tmp_path):
    return fields.open_library(tmp_path / "lib", tmp_path / "x.db")


def add(library, tmp_path, album, *songs, **more):
    items = []
    for number, values in enumerate(songs, 1):
        item = library_item(tmp_path / "lib", f"{album} {number}", album=album, albumartist="Muse", track=number)
        item.update(more | values)
        items.append(item)
    return library.add_album(items)


def test_credits_of_all_songs_and_of_some(library, tmp_path):
    album = add(library, tmp_path, "Alb", {"title": "One", "composers": ["Matt"], "performers": ["Dom (drums (drum set))", "Choir"]}, {"title": "Two", "composers": ["Matt", "Chris"], "producers": ["Rich"]})
    assert facts.credits(list(album.items())) == [
        {"field": "composers", "people": [{"name": "Matt", "what": "", "songs": []}, {"name": "Chris", "what": "", "songs": ["Two"]}]},
        {"field": "performers", "people": [{"name": "Dom", "what": "drums (drum set)", "songs": ["One"]}, {"name": "Choir", "what": "", "songs": ["One"]}]},
        {"field": "producers", "people": [{"name": "Rich", "what": "", "songs": ["Two"]}]}]


@pytest.mark.parametrize(("field", "value", "url"), [
    ("mb_albumid", RELEASE, f"https://musicbrainz.org/release/{RELEASE}"), ("mb_albumid", "../evil", None),
    ("discogs_album_id", "249504", "https://www.discogs.com/release/249504"), ("discogs_album_id", "1?x=2", None),
    ("bandcamp_album_id", "http://a-b.bandcamp.com/album/some-thing", "https://a-b.bandcamp.com/album/some-thing"),
    ("bandcamp_album_id", "https://evil.example/album/a.bandcamp.com/album/x", None), ("bandcamp_album_id", "javascript:alert(1)", None),
    ("spotify_album_id", "0eFHYz8NmK75zSplL5qlfM", "https://open.spotify.com/album/0eFHYz8NmK75zSplL5qlfM"), ("spotify_album_id", "0eFHYz8NmK75zSplL5qlf/", None),
    ("deezer_album_id", "302127", "https://www.deezer.com/album/302127"), ("deezer_album_id", "٣", None), ("tidal_album_id", "17927863", "https://tidal.com/album/17927863"), ("tidal_album_id", "1\n", None)])
def test_links_only_for_ids_that_are_right(library, tmp_path, field, value, url):
    album = add(library, tmp_path, "Alb", {}, {field: value})
    assert [link["url"] for link in facts.links(list(album.items()))] == ([url] if url else [])


def test_an_album_with_all_facts(library, tmp_path):
    source = os.fsencode(tmp_path / "in/Alb/1.flac")
    album = add(library, tmp_path, "Alb", {"disctitle": "Day", "source_path": source}, {"disc": 2, "disctitle": "Night"}, original_year=1999, original_month=10, original_day=4, barcode="123", artist_country="GB")
    album.art_source = "iTunes"
    album.store()
    found = facts.info(library, library.get_album(album.id))["album"]
    assert {name: found[name] for name in ("original", "barcode", "discs", "artist_country", "sources", "art_source")} == {
        "original": "1999-10-04", "barcode": "123", "discs": [{"disc": 1, "title": "Day"}, {"disc": 2, "title": "Night"}], "artist_country": "GB",
        "sources": [str(tmp_path / "in/Alb")], "art_source": "iTunes"}


def test_an_album_without_any_fact(library, tmp_path):
    album = add(library, tmp_path, "Alb", {})
    found = facts.info(library, album)
    assert found["album"] == {"id": album.id, "artist": "Muse", "album": "Alb", "folder": str(tmp_path / "lib"), "credits": [], "links": []}
    [song] = found["songs"]
    assert song["versions"] == [] and {tag["name"] for tag in song["tags"]} == {"title", "artist", "album", "albumartist", "track"}
    assert all(tag["file"] is None and not tag["differs"] for tag in song["tags"])  # It is no music file.


def test_other_versions_of_a_work(library, tmp_path):
    studio = add(library, tmp_path, "Studio", {"title": "Song", "mb_workid": "w", "mb_trackid": "a"}, {"title": "Else", "mb_trackid": "b"})
    add(library, tmp_path, "Hits", {"title": "Song", "mb_workid": "w", "mb_trackid": "a"})  # The same recording.
    live = add(library, tmp_path, "Live", {"title": "Song (live)", "mb_workid": "w", "mb_trackid": "c"})
    song, other = facts.info(library, studio)["songs"]
    assert [(one["title"], one["album"], one["album_id"]) for one in song["versions"]] == [("Song (live)", "Live", live.id)] and other["versions"] == []


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_tags_of_the_file_beside_the_database(library, tmp_path):
    path = tmp_path / "lib/1.flac"
    noise(path, title="One", genres=["Rock", "Pop"], rg_track_gain=-7.123456, rg_track_peak=0.98765432)
    item = Item.from_path(os.fsencode(path))
    item.producers = ["Rich"]
    library.add_album([item])
    tags = {tag.pop("name"): tag for tag in facts.tags(item)}
    assert tags.pop("producers") == {"file": "", "database": "Rich", "differs": True}
    assert tags["genres"] == {"file": "Rock; Pop", "database": "Rock; Pop", "differs": False} and "rg_track_gain" in tags
    assert not [name for name, tag in tags.items() if tag["differs"]]
    facts.MEDIA["producers"].__set__(file := facts.MediaFile(path), ["Rich"])
    file.title = "Other"
    file.save()
    assert [(tag["name"], tag["file"]) for tag in facts.tags(item) if tag["differs"]] == [("title", "Other")]


def test_numbers(library, tmp_path):
    add(library, tmp_path, "A", {"length": 100}, {"length": 50.4}, original_year=1994, year=2010, format="FLAC", genres=["Rock", "Pop"], artist_country="GB")
    add(library, tmp_path, "B", {"length": 1, "format": "MP3"}, year=2001)
    found = facts.stats(list(library.items()))
    assert found == {"songs": 3, "seconds": 151, "bytes": 9, "by": {
        "decade": {"1990s": 1, "2000s": 1}, "format": {"FLAC": 1, "MP3": 1}, "genre": {"": 1, "Rock": 1}, "broad genre": {"": 1, "Rock": 1}, "country": {"": 1, "GB": 1}}}
    assert facts.stats(list(library.items("album:A")))["songs"] == 2
    assert facts.stats([]) == {"songs": 0, "seconds": 0, "bytes": 0, "by": {"decade": {}, "format": {}, "genre": {}, "broad genre": {}, "country": {}}}
