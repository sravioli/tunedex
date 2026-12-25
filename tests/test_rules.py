"""Smart playlists of a search, mixes, and broad genres (007, story 4)."""

import json
from types import SimpleNamespace

import pytest
from beets.library import Library
from test_groovedex import library_item

from groovedex import cli, config, facts, phone, playlist, query, records


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)

    def add(title, year=1995, genres=("Rock",), artist="Muse", length=60.0):
        item = library_item(root, f"{artist}/{title}.flac", album=f"On {title}", albumartist=artist, year=year, length=length, genres=list(genres), added=1.0)
        item.title, item.artist = title, artist
        Library(str(db), directory=str(root)).add_album([item])
        return item

    def songs(name):
        return [line for line in (root / f"{name}.m3u8").read_text().splitlines() if not line.startswith("#")]
    return SimpleNamespace(root=root, db=db, add=add, songs=songs, names=lambda: {path.stem for path in root.glob("*.m3u8")})


@pytest.fixture
def notes(monkeypatch):
    said = []
    monkeypatch.setattr(records, "note", lambda kind, text: said.append((kind, text)))
    return said


def test_a_search_becomes_a_playlist_that_follows(world, notes):
    world.add("Old", 1999)
    world.add("New", 2010)
    first = world.add("First", 1991)
    path = playlist.save_rule(world.root, world.db, "The  Nineties: all", "year:1990..1999 year+")
    assert path.name == "The Nineties- all.m3u8" and playlist.rule_of(path) == "year:1990..1999 year+"
    assert world.songs(path.stem) == ["Muse/First.flac", "Muse/Old.flac"]
    world.add("Middle", 1995)
    playlist.refresh(world.root, world.db)
    assert world.songs(path.stem) == ["Muse/First.flac", "Muse/Middle.flac", "Muse/Old.flac"]
    assert world.names() == {path.stem}  # No fixed kinds: nobody asked for them.
    playlist.smart(world.root, world.db)
    assert path.stem in world.names() and "Genre - Rock" in world.names() and playlist.rule_of(world.root / "Genre - Rock.m3u8") is None
    (world.root / f"{playlist.LATEST}.m3u8").unlink()
    first.filepath.unlink()
    playlist.refresh(world.root, world.db)
    assert world.songs(path.stem) == ["Muse/Middle.flac", "Muse/Old.flac"]
    Library(str(world.db), directory=str(world.root)).items("year:1990..1999").get().remove()
    for item in Library(str(world.db), directory=str(world.root)).items("year:1990..1999"):
        item.remove()
    playlist.refresh(world.root, world.db)
    assert path.exists() and world.songs(path.stem) == [] and not notes  # Empty, but there.
    path.unlink()
    playlist.refresh(world.root, world.db)
    assert not path.exists()


def test_a_rule_that_is_no_longer_right(world, notes):
    world.add("One")
    path = playlist.save_rule(world.root, world.db, "Mine", "year:1995")
    path.write_text(broken := path.read_text().replace("year:1995", "yera:1995"))
    world.add("Two")
    good = playlist.save_rule(world.root, world.db, "Good", "Two")
    playlist.refresh(world.root, world.db)
    assert path.read_text() == broken and world.songs("Good") == ["Muse/Two.flac"] and good.exists()
    [(kind, text)] = notes
    assert kind == "rule" and "Mine" in text and "Did you mean 'year'?" in text


def test_names_that_are_taken(world, capsys):
    world.add("One")
    (world.root / "Mine.m3u8").write_text("#EXTM3U\nmine\n")
    for name in ("Mine", "mine", " ", "..."):
        with pytest.raises(ValueError, match="already|needs a name"):
            playlist.save_rule(world.root, world.db, name, "One")
    with pytest.raises(query.WrongQuery):
        playlist.save_rule(world.root, world.db, "Other", "yera:1")
    with pytest.raises(ValueError, match="one line"):
        playlist.save_rule(world.root, world.db, "Other", "One\n#EXTM3U")
    assert world.names() == {"Mine"} and world.songs("Mine") == ["mine"]
    playlist.save_rule(world.root, world.db, "Genre - Rock", "One")  # The person's word goes before the fixed kind.
    world.add("Two")
    playlist.smart(world.root, world.db)
    assert world.songs("Genre - Rock") == ["Muse/One.flac"] and playlist.rule_of(world.root / "Genre - Rock.m3u8") == "One"


def test_broad_genres(world):
    assert [query.broad(genre) for genre in ("Nu Metal", "black metal", "Trip Hop", "Soul", "Odd Thing", " Rock ", "")] == ["Metal", "Metal", "Electronic", "R&B", "Odd Thing", "Rock", ""]
    world.add("Both", genres=("Nu Metal", "Black Metal"))
    world.add("Nu", genres=("Nu Metal",))
    world.add("House", genres=("House",), artist="Air")
    playlist.smart(world.root, world.db)
    assert world.songs("All Metal") == ["Muse/Both.flac", "Muse/Nu.flac"] and "All Electronic" not in world.names()
    assert world.songs("Genre - Black Metal") == ["Muse/Both.flac"]
    counts = facts.stats(list(Library(str(world.db), directory=str(world.root)).items()))["by"]
    assert counts["broad genre"] == {"Metal": 2, "Electronic": 1}


def test_a_mix(world, monkeypatch):
    for number in range(20):
        world.add(f"M{number}", length=60)
    world.add("Alone", artist="Air", length=60)
    items = list(Library(str(world.db), directory=str(world.root)).items())
    mixes = [query.mix(items, 10) for _ in range(40)]
    assert all(len(found) == len({item.id for item in found}) and sum(item.length for item in found) <= 600 for found in mixes)
    assert sum(any(item.title == "Alone" for item in found) for found in mixes) > 30  # By songs it would be about half of them.
    assert playlist.mix(world.root, world.db, 5, "artist:Muse", None, False, False) == 0
    before = world.songs("Mix of 5 minutes")
    assert len(before) == 5 and not playlist.is_smart(world.root / "Mix of 5 minutes.m3u8")
    assert playlist.mix(world.root, world.db, 5, "artist:Air", None, False, False) == 0 and world.songs("Mix of 5 minutes") == ["Air/Alone.flac"]
    assert playlist.mix(world.root, world.db, 5, "", "Other", False, True) == 0 and "Other" not in world.names()
    with pytest.raises(config.Failed, match="no song fits"):
        playlist.mix(world.root, world.db, 5, "year:1800", "Other", False, False)
    playlist.save_rule(world.root, world.db, "Rule", "Alone")
    with pytest.raises(ValueError, match="smart playlist"):
        playlist.mix(world.root, world.db, 5, "", "Rule", True, False)


def test_a_mix_asks_before_it_replaces_a_playlist_of_the_person(world):
    world.add("One")
    (world.root / "Mine.m3u8").write_text("#EXTM3U\nmine\n")
    with pytest.raises((ValueError, SystemExit, cli.WrongUse)):
        playlist.mix(world.root, world.db, 5, "", "Mine", False, False)
    assert world.songs("Mine") == ["mine"]


def test_a_playlist_for_the_phone_has_none_of_our_lines(world):
    world.add("One")
    text = playlist.save_rule(world.root, world.db, "Rule", "One").read_text()
    copied = phone.for_copy(text, world.root, {"songs": {"Muse/One.flac": {"stamp": "s", "file": "Muse/One.opus"}}})
    assert copied == "#EXTM3U\n#PLAYLIST:Rule\n#EXTINF:60,Muse - One\nMuse/One.opus\n"


def test_the_rule_for_the_phone_is_checked_when_it_is_set(world):
    world.add("One")
    config.save_user_settings({"library": str(world.root)})
    with pytest.raises(ValueError, match="phone_rule.*Did you mean 'year'"):
        config.change_settings({"phone_rule": "yera:1"})
    config.change_settings({"phone_rule": "year:1990.."})
    assert config.user_setting("phone_rule") == "year:1990.."
    assert json.dumps(config.read_settings())
