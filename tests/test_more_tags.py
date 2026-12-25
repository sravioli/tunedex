"""The credits that beets leaves out (beetsplug/more_tags.py)."""

import shutil
import subprocess
from pathlib import Path

import pytest
from beets import plugins
from beets.library import Item, Library
from mediafile import MediaFile

from beetsplug import more_tags
from groovedex import albums, config


def said(kind: str, name: str, *attributes: str) -> dict:
    return {"type": kind, "attributes": list(attributes), "artist": {"id": f"id of {name}", "name": name, "sort_name": f"{name}, sorted"}}


def song(*artists: dict, work: tuple = ()) -> dict:
    return {"artist_relations": list(artists), "work_relations": [{"type": "performance", "work": {"artist_relations": list(work)}}]}


def test_credits_of_a_song():
    found = more_tags.credits(song(
        said("producer", "Terry"), said("producer", "Terry", "co"), said("recording", "Ulrich"), said("mix", "Ulrich"),
        said("instrument", "Stephen", "guitar"), said("vocal", "Chino", "lead vocals"), said("vocal", "Max"), said("arranger", "Not ours")))
    assert found == {"producers": ["Terry"], "engineers": ["Ulrich"], "mixers": ["Ulrich"],
                     "performers": ["Stephen (guitar)", "Chino (lead vocals)", "Max (vocals)"]}
    assert more_tags.credits({}) == {}


def test_writer_is_the_composer_only_if_there_is_none():
    assert more_tags.writers(song(work=(said("writer", "Deftones"), said("lyricist", "Chino")))) == {
        "composers": ["Deftones"], "composers_ids": ["id of Deftones"], "composer_sort": "Deftones, sorted"}
    assert more_tags.writers(song(work=(said("writer", "Deftones"), said("composer", "Stephen")))) == {}
    assert more_tags.writers(song()) == more_tags.writers({}) == {}


def test_the_country_of_the_first_artist():
    def release(*artists):
        return {"artist_credit": [{"artist": {"name": "x"} | artist} for artist in artists]}
    assert more_tags.country(release({"country": "GB"}, {"country": "US"})) == {"artist_country": "GB"}
    assert more_tags.country(release({"country": None}, {"country": "US"})) == more_tags.country(release({})) == more_tags.country({}) == {}


@pytest.fixture(scope="module")
def plugin():
    before = Item._types
    Item._types = before | more_tags.MoreTagsPlugin.item_types  # As beets does when it loads plugins.
    yield more_tags.MoreTagsPlugin()  # Once: it adds its fields to MediaFile.
    Item._types = before


def test_beets_gets_them_with_the_match(plugin):
    extra = plugins.send("mb_track_extract", data=song(said("producer", "Terry"), work=(said("writer", "Deftones"),)))
    assert {"producers": ["Terry"], "composers": ["Deftones"], "composers_ids": ["id of Deftones"], "composer_sort": "Deftones, sorted"} in extra


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
@pytest.mark.parametrize("kind", ["flac", "mp3", "m4a", "opus"])
def test_they_are_written_to_the_file(tmp_path, plugin, kind):
    path = tmp_path / f"song.{kind}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=0.2", str(path)], check=True)
    values = {field: [f"{field} 1", f"{field} 2"] for field in more_tags.CREDITS} | {"spotify_album_id": "6rqhFgbbKwnb9MLmUQDhG6"}
    item = Item.from_path(str(path))
    item.update(values)
    item.write()
    file = MediaFile(path)
    assert {field: getattr(file, field) for field in values} == values
    assert {field: Item.from_path(str(path))[field] for field in values} == values


def test_the_country_reaches_the_songs(tmp_path, plugin):
    from beets.autotag.hooks import AlbumInfo
    assert {"artist_country": "GB"} in plugins.send("mb_album_extract", data={"artist_credit": [{"artist": {"country": "GB"}}]})
    assert AlbumInfo(tracks=[], artist_country="GB").item_data["artist_country"] == "GB"  # What beets gives each song.


def test_the_import_uses_the_plugin(tmp_path):
    text = config.make_config(tmp_path / "library", tmp_path / "library.db")
    assert "  - more_tags\n" in text and "external_ids: {discogs: yes" in text


@pytest.mark.parametrize(("dry_run", "answers"), [(False, True), (True, True), (False, False)])
def test_the_tags_command(tmp_path, monkeypatch, capsys, dry_run, answers):
    root = tmp_path / "lib"
    folders = [root / name for name in ("One", "Two")]
    db = config.organizer_library_db(root)
    for folder in folders:
        folder.mkdir(parents=True)
        (folder / "1.flac").touch()
        Library(str(db), directory=str(root)).add_album([Item(title="Old", album=folder.name, albumartist="Art", mb_albumid=folder.name, path=str(folder / "1.flac"))])

    def beets(command, stderr, **_):
        assert ("-W" in command) == dry_run and "-M" in command and command[-1] == "id:2"
        written = Path(command[command.index("-c") + 1]).with_suffix(".db")
        assert (written == db) != dry_run
        if not answers:
            stderr.write("mbsync: Release ID Two not found for album Art - Two\n")
            return 0
        [song] = Library(str(written), directory=str(root)).items("album:Two")
        song.title = "New"
        song.store()
        return 0
    monkeypatch.setattr(albums, "run_beets", beets)
    assert albums.update_tags(root, db, config.organizer_data_dir(), folders[1], dry_run) == int(not answers)
    said = capsys.readouterr().out
    assert f"tags of {int(answers)} song(s)" in said and ("Art - Two" in said) != answers
    assert [item.title for item in Library(str(db), directory=str(root)).items()] == ["Old", "New" if answers and not dry_run else "Old"]
