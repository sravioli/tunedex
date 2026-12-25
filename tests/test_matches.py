"""`tunedex album matches`, each time as a process of its own: beets keeps its settings and plugins in globals."""

import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
from beets.autotag.distance import Distance
from beets.autotag.hooks import AlbumInfo, TrackInfo
from beets.library import Item
from test_tunedex import noise

from tunedex import config
from tunedex import matches as module

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
MUSICBRAINZ = """
import sys
from beets import metadata_plugins
from beets.autotag.hooks import AlbumInfo, TrackInfo
def candidates(items, artist, album, *_):
    print("asked for", artist, album)  # beets and its plugins print too: that is no record.
    if album != "Nothing":
        yield AlbumInfo([TrackInfo(title=t, index=n, length=1.0) for n, t in enumerate(("One", "Two"), 1)], album=album, album_id="R", artist=artist, year=2001)
metadata_plugins.candidates = candidates
"""
# The network is not there. beets tries six times: without its pauses of half a minute in all.
NO_NETWORK = "from urllib3.util.retry import Retry\nRetry.sleep = lambda *_: None\n"
MAIN = "import sys; from tunedex.cli import main; sys.exit(main())"


def matches(*arguments, script=MUSICBRAINZ):
    done = subprocess.run([sys.executable, "-c", script + MAIN, "album", "matches", *map(str, arguments), "--json"],
                          capture_output=True, text=True, timeout=60, check=False)
    records = [json.loads(line) for line in done.stdout.splitlines()]
    return done.returncode, records[-1] if records else None, done.stderr


def test_matches_of_a_folder(tmp_path):
    noise(tmp_path / "in/Alb/1.flac", title="One", track=1, album="Alb")
    noise(tmp_path / "in/More/2.flac", title="Other", track=5, album="Alb")
    library = f"--library={tmp_path / 'lib'}"
    code, result, err = matches(tmp_path / "in/Alb", library)
    [match] = result["data"]["matches"]
    assert code == 0 and result["command"] == "album matches", err
    assert (match["release"], match["album"], match["missing"], match["total"], match["year"]) == ("R", "Alb", ["2. Two"], 2, 2001)
    assert [track["file"] for track in match["tracks"]] == ["One"]
    names = [reason["name"] for reason in match["reasons"]]
    assert "missing_tracks" in names and match["hint"] == [] and result["data"]["song_list"].startswith("1. One - ")
    assert sum(reason["share"] for reason in match["reasons"]) == pytest.approx(100 - match["score"], abs=0.5)
    code, result, _ = matches(tmp_path / "in/Alb", tmp_path / "in/More", library, "--artist=-dash", "--album=Else")  # Together, and by other names.
    [match] = result["data"]["matches"]
    assert (match["artist"], match["album"], len(match["tracks"]) + len(match["extra"])) == ("-dash", "Else", 2)
    code, result, _ = matches(tmp_path / "in/Alb", library, "--album=Nothing")
    assert (code, result["outcome"], result["data"]) == (0, "ok", {"matches": [], "song_list": "1. One - Art (0:01)"})
    assert not (tmp_path / "lib").exists()  # It changes nothing.


def test_no_answer_is_not_an_empty_list(tmp_path):
    noise(tmp_path / "in/Alb/1.flac", title="One", track=1, album="Alb")
    code, result, err = matches(tmp_path / "in/Alb", f"--library={tmp_path / 'lib'}", script=NO_NETWORK)
    assert (code, result["outcome"]) == (1, "failed") and "did not answer" in result["error"], err


def test_wrong_folders(tmp_path):
    (tmp_path / "empty").mkdir()
    for folder in ("gone", "empty"):
        code, result, err = matches(tmp_path / folder, f"--library={tmp_path / 'lib'}")
        assert code == 2 and result is None and ("no such directory" if folder == "gone" else "no readable audio") in err


def test_the_song_list_needs_no_network(tmp_path):
    noise(tmp_path / "in/Alb/1.flac", title="One", artist="Muse", track=1, album="Alb")
    (tmp_path / "in/Alb/2.flac").write_bytes(b"no music")
    done = subprocess.run([sys.executable, "-c", NO_NETWORK + MAIN, "album", "matches", str(tmp_path / "in/Alb"), "--song-list", f"--library={tmp_path / 'lib'}"],
                          capture_output=True, text=True, timeout=60, check=False)
    assert (done.returncode, done.stdout) == (0, "1. One - Muse (0:01)\n") and "Cannot read" in done.stderr


def test_the_form_of_the_song_list():
    """What the track parser of MusicBrainz reads: root/static/scripts/release-editor/trackParser.js there."""
    songs = [Item(disc=2, track=1, title="Late", artist="B", length=3725, path=b"/x/c.flac"), Item(disc=1, track=2, title="Two\nlines", artist="A", length=225, path=b"/x/b.flac"),
             Item(disc=1, track=3, title="Three", artist="", length=60, path=b"/x/d.flac"), Item(disc=1, track=1, title="", artist="A - Z", length=0, path=b"/x/a.flac")]
    assert module.song_list(songs) == "1. a - A - Z (?:??)\n2. Two lines - A (3:45)\n3. Three (1:00)\n\n1. Late - B (62:05)"


def candidate(name, lost, songs=(), **info):
    """A release that lost these points."""
    distance = Distance()
    for key, value in lost.items():
        distance.add(key, value)
    distance.tracks = dict(songs)
    return SimpleNamespace(info=AlbumInfo([], album_id=name, album="Alb", artist="Art", **info), distance=distance, mapping={}, extra_tracks=[], extra_items=[])


def test_reasons_largest_first():
    song, other = TrackInfo(title="One", index=3), TrackInfo(title="Two", index=4)
    wrong = Distance()
    wrong.add("track_title", 0.0)
    wrong.add("track_index", 1.0)
    found = module.describe(candidate("R", {"artist": 0.0, "year": 0.5, "album": 0.5, "tracks": 0.0}, {song: wrong, other: Distance()}))
    assert [reason["name"] for reason in found["reasons"]] == ["album", "year"] and found["score"] == pytest.approx(77.8)
    assert [reason["share"] for reason in found["reasons"]] == [16.7, 5.6] and found["differs"] == ["year", "album"]
    assert found["song_reasons"] == [{"number": 3, "title": "One", "reasons": [{"name": "track_index", "share": 25.0}]}]


NOTHING = module.Facts()


def ordered(found, facts=NOTHING, **preferences):
    return [(match.info.album_id, hint) for match, hint in module.order(found, facts, **preferences)]


def test_order_changes_only_between_near_scores():
    # 100, 99, 98 and 95 points: `artist` alone counts, so its distance is that of the release.
    found = [candidate(str(100 - lost), {"artist": lost / 100}, country=country, year=year, original_year=1995)
             for lost, country, year in ((0, "US", 1995), (1, "GB", 2009), (2, "JP", 1995), (5, "GB", 2009))]
    before = [module.score(match) for match in found]
    assert ordered(found) == [("100", []), ("99", []), ("98", []), ("95", [])]
    assert ordered(found, countries=["GB"]) == [("99", ["prefer_country"]), ("100", []), ("98", []), ("95", [])]
    assert [name for name, _ in ordered(found, countries=["JP", "GB"])] == ["98", "99", "100", "95"]
    assert [name for name, _ in ordered(found, original=True)] == ["100", "98", "99", "95"]
    # What the folder says counts before what the person prefers.
    assert ordered(found, module.Facts("1995 Alb (2009)"), countries=["JP"], original=True)[0] == ("99", ["year"])
    assert [module.score(match) for match in found] == before


@pytest.mark.parametrize(("name", "release", "fact"), [
    ("Art - Alb [TOCP-50201]", {"catalognum": "TOCP 50201"}, "catalognum"), ("Art - Alb {tocp_50201}", {"catalognum": "TOCP-50201"}, "catalognum"),
    ("Alb TOCP-502011", {"catalognum": "TOCP-50201"}, None), ("Alb CD1 - 12345", {"catalognum": "CD1"}, None), ("Alb 12345", {"catalognum": "12345"}, None), ("Alb [none]", {"catalognum": "[none]"}, None),
    ("Alb 7 24385 52292 5", {"barcode": "0724385522925"}, "barcode"), ("Alb 0724385522925", {"barcode": "724385522925"}, "barcode"),
    ("Alb (1997)", {"year": 1997, "original_year": 1997}, "year"), ("Alb 19971", {"year": 1997}, None),
    ("Alb (Japan)", {"country": "JP"}, "country"), ("Alb [2003, UK edition, FLAC]", {"country": "GB"}, "country"), ("Alb [EU]", {"country": "XE"}, "country"),
    ("Live in Japan", {"country": "JP"}, None), ("Alb (Live in Japan)", {"country": "JP"}, None), ("US", {"country": "US"}, None)])
def test_facts_of_a_folder_name(name, release, fact):
    fits = module.fits(AlbumInfo([], **release), module.Facts(name))
    assert [key for key, value in fits.items() if value] == ([fact] if fact else [])


def test_facts_of_text_files(tmp_path):
    folder = tmp_path / "Alb"
    folder.mkdir()
    (folder / "info.nfo").write_text("\n\n  Year.....: 1997\n  Country: UK & Japan\n  Cat. no: TOCP-50201\n Rip date: 2011\n01. Released in the Year 2004\n", encoding="utf-8")
    (folder / "rip.log").write_text("Barcode 724385522925", encoding="utf-16")
    (folder / "disc.cue").write_bytes(b"REM DATE 1998\n\xff")
    facts = module.facts_of([folder])
    assert facts.years == {1997, 1998} and facts.countries == {"GB", "JP"}
    fits = module.fits(AlbumInfo([], year=1997, original_year=1990, country="JP", catalognum="TOCP-50201", barcode="0724385522925"), facts)
    assert list(fits) == list(module.FACTS) and [name for name, value in fits.items() if value] == ["barcode", "catalognum", "year", "country"]


def test_text_files_are_read_within_limits(tmp_path):
    folder, line = tmp_path / "Alb", "Year: 1997\n"
    folder.mkdir()
    (tmp_path / "away.txt").write_text(line)
    (folder / "link.txt").symlink_to(tmp_path / "away.txt")
    (folder / "huge.txt").write_text(line + " " * module.TEXT_SIZE)
    (folder / "binary.txt").write_bytes(line.encode() + b"\0")
    (folder / "odd.txt").write_bytes(b"\xff\xfe" + b"a")
    (folder / "music.flac").write_text(line)
    (folder / "folder.txt").mkdir()
    os.mkfifo(folder / "pipe.txt")  # Nobody writes to it: reading would wait forever.
    assert module.facts_of([folder, tmp_path / "gone"]).years == set()
    for number in range(module.TEXT_FILES):
        (folder / f"a{number:02}.txt").write_text("nothing")
    (folder / "z.txt").write_text(line)
    assert module.facts_of([folder]).years == set()  # The one after the last that is read.
    (folder / "a00.txt").write_text(line + "\n" * (module.TEXT_SIZE - len(line)))
    assert module.facts_of([folder]).years == {1997}


def test_an_import_does_not_know_the_preferences(tmp_path):
    """FR-005: nothing of this may help an automatic import."""
    forms = ({"auto": True}, {"preview": True, "auto": True}, {}, {"chosen": True})
    before = [config.make_config(tmp_path / "lib", tmp_path / "x.db", **form) for form in forms]
    config.change_settings({"prefer_country": "GB", "prefer_original": "yes"})
    assert before == [config.make_config(tmp_path / "lib", tmp_path / "x.db", **form) for form in forms]


def test_a_preference_orders_the_list(tmp_path):
    two = MUSICBRAINZ.replace("yield AlbumInfo", "for name, country in (('A', 'US'), ('B', 'GB')): yield AlbumInfo").replace('album_id="R"', "album_id=name, country=country")
    noise(tmp_path / "in/Alb/1.flac", title="One", track=1, album="Alb")
    library = f"--library={tmp_path / 'lib'}"
    plain = matches(tmp_path / "in/Alb", library, script=two)[1]["data"]["matches"]
    config.change_settings({"prefer_country": "UK"})
    by_country = matches(tmp_path / "in/Alb", library, script=two)[1]["data"]["matches"]
    assert [match["release"] for match in plain] == ["A", "B"] and [match["release"] for match in by_country] == ["B", "A"]
    assert by_country[0]["hint"] == ["prefer_country"] and {match["score"] for match in plain} == {match["score"] for match in by_country}
