"""New releases of the artists of the library, artists that fit them, and previews. All answers are made up."""

import json
import os
import socket
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from beets.library import Item, Library
from requests.exceptions import ConnectionError as Offline
from requests.exceptions import HTTPError, JSONDecodeError, RetryError, Timeout

from groovedex import ask, auto, backup, cli, config, discography, discover, notify, playlist, strays
from groovedex.fields import open_library


def mbid(number: int) -> str:
    return f"{number:08x}-0000-4000-8000-000000000000"


MUSE, TOOL, LOW, DOOM = map(mbid, range(1, 5))


def ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


@pytest.fixture
def library(tmp_path):
    """`add(artist, album, ...)` puts an album into the library. The rest are its folders."""
    root, source = tmp_path / "lib", tmp_path / "in"
    root.mkdir()
    source.mkdir()
    db = config.organizer_library_db(root)

    def add(artist, album, ids, tracks=(1,), total=1, **fields):
        ids = [ids] if isinstance(ids, str) else ids
        items = [Item(title=f"{album} {number}", artist=artist, albumartist=artist, album=album, track=number, tracktotal=total, disc=1, length=200.0,
                      mb_albumartistid=ids[0] if ids else "", mb_albumartistids=ids, format="FLAC", bitdepth=16, samplerate=44100,
                      path=os.fsencode(root / artist / album / f"{number}.flac"), **fields) for number in tracks]
        return Library(str(db), directory=str(root)).add_album(items)
    return SimpleNamespace(root=root, db=db, source=source, sources=[source], add=add)


def group(number, title, artists, day, primary="Album", secondary=()):
    """A release group as MusicBrainz' search gives it."""
    return {"id": mbid(1000 + number), "title": title, "first_release_date": day, "primary_type": primary, "secondary_types": list(secondary),
            "artist_credit": [{"name": name, "joinphrase": " & " if at < len(artists) else "", "artist": {"id": one, "name": name}}
                              for at, (one, name) in enumerate(artists, 1)]}


@pytest.fixture
def musicbrainz(monkeypatch):
    """Answers a search with the groups of the artists it names. An artist in `down` raises what is there."""
    service = SimpleNamespace(groups=[], down={}, asked=[], page=100)

    def ask(path, real=discography.ask_now, **params):
        if "query" not in params:
            return real(path, **params)
        service.asked.append(params["query"])
        for one, error in service.down.items():
            if one in params["query"]:
                raise error
        found = [one for one in service.groups if any(credit["artist"]["id"] in params["query"] for credit in one["artist_credit"])]
        return {"count": len(found), "release_groups": found[params["offset"]:][:service.page]}
    monkeypatch.setattr(discography, "ask_now", ask)
    return service


# ---- The artists of the library, and the file

def test_the_artists_of_the_library(library, tmp_path):
    library.add("Muse", "Showbiz", MUSE)
    library.add("Muse", "Drones", MUSE)
    library.add("Muse & Tool", "Both", [MUSE, TOOL], albumartists=["Muse", "Tool"])
    library.add("Various Artists", "Hits", discover.VARIOUS)
    library.add("Unknown", "Demo", [])
    album = library.add("Low", "Hey What", LOW)
    album.mb_albumartistids = []  # As beets wrote it before it knew several.
    album.store(inherit=False)
    assert discover.artists(library.root, library.db) == {MUSE: ("Muse", 3, 0), TOOL: ("Tool", 1, 0), LOW: ("Low", 1, 0)}
    assert discover.artists(library.root, tmp_path / "none.db") == {}


def test_the_file_survives_two_writers(library):
    assert discover.read(library.db) == {"releases": {}, "hidden": {}}

    def add(name):
        for number in range(20):
            with discover.changing(library.db) as known:
                known["hidden"][f"{name}{number}"] = {"kind": "artist", "name": name}
    threads = [threading.Thread(target=add, args=(name,)) for name in "ab"]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(discover.read(library.db)["hidden"]) == 40


def test_the_hidden_ones_are_in_the_backup(library, tmp_path):
    library.add("Muse", "Showbiz", MUSE)
    discover.hide(library.db, "artist", [TOOL], True, {TOOL: "Tool"})
    backup.create(library.root, library.db, tmp_path / "b.zip")
    discover.hide(library.db, "artist", [TOOL], False)
    backup.restore(library.root, library.db, tmp_path / "b.zip")
    assert discover.hidden(library.db, "artist") == [{"id": TOOL, "kind": "artist", "name": "Tool"}]


def test_hiding(library):
    names = {mbid(9): "Drones by Muse"}
    assert discover.hide(library.db, "release", [mbid(9)], True, names) == [mbid(9)]
    assert discover.hide(library.db, "release", [mbid(9)], True, names) == []  # It was already.
    assert discover.hide(library.db, "release", [mbid(9)], True, {}) == []  # Its release has left the list since.
    assert discover.hidden(library.db, "release") == [{"id": mbid(9), "kind": "release", "name": "Drones by Muse"}]
    assert discover.hidden(library.db, "artist") == []
    for kind, one, hide in (("release", mbid(8), True), ("release", mbid(8), False), ("artist", mbid(9), False)):
        with pytest.raises(ValueError, match=one):
            discover.hide(library.db, kind, [one], hide, names)
    assert discover.hide(library.db, "release", [mbid(9)], False) == [mbid(9)] and discover.hidden(library.db, "release") == []


def test_what_the_library_has_is_read_once(library, monkeypatch):
    library.add("Muse", "Showbiz", MUSE, mb_releasegroupid=mbid(1001))
    library.add("Muse", "Drones", MUSE, tracks=(1, 3), total=3, mb_releasegroupid=mbid(1002))
    folder = library.source / "Tool" / "Lateralus"
    folder.mkdir(parents=True)
    (folder / "1.flac").touch()
    read = []
    monkeypatch.setattr(strays, "read_folder", lambda path: read.append(path) or strays.Album("Tool", "Lateralus", [strays.Track(1, 1, 1, "x")], path))
    have = discography.owned(library.root, library.db, library.sources)
    assert discography.marks([{"id": mbid(1001), "title": "Showbiz"}, {"id": mbid(1002), "title": "Drones"}, {"id": mbid(1003), "title": "Absolution"}],
                             "Muse", have) == {mbid(1001): "have", mbid(1002): "incomplete"}
    assert discography.marks([{"id": mbid(1004), "title": "Lateralus"}], "Tool", have)[mbid(1004)] == "waiting"
    discography.owned(library.root, library.db, library.sources)
    assert read == [folder]


# ---- New releases

def test_the_look(library, musicbrainz):
    library.add("Muse", "Showbiz", MUSE)
    library.add("Tool", "Lateralus", TOOL)
    month = (date.today().replace(day=1) - timedelta(days=1)).isoformat()[:7]
    old_month = ago(89)[:7] if ago(89)[8:] != "01" else ago(100)[:7]  # Its first day is more than 90 days ago.
    musicbrainz.groups = [
        group(1, "New", [(MUSE, "Muse")], ago(10)), group(2, "Both", [(mbid(77), "Guest"), (TOOL, "Tool"), (MUSE, "Muse")], ago(90), "EP"),
        group(3, "Coming", [(TOOL, "Tool")], ago(-20)), group(4, "Month", [(TOOL, "Tool")], month),
        group(5, "Single", [(MUSE, "Muse")], ago(1), "Single"), group(6, "Live", [(MUSE, "Muse")], ago(1), secondary=["Live"]),
        group(7, "Best", [(MUSE, "Muse")], ago(1), secondary=["Compilation"]), group(8, "Year", [(MUSE, "Muse")], str(date.today().year)),
        group(9, "Old", [(MUSE, "Muse")], ago(91)), group(10, "Old month", [(MUSE, "Muse")], old_month), group(11, "No date", [(MUSE, "Muse")], "")]
    assert discover.look(library.root, library.db, []) == ([], [])
    found = discover.read(library.db)["releases"]
    assert {one["title"] for one in found.values()} == {"New", "Both", "Coming", "Month", "Single"}
    assert found[mbid(1002)] == {"title": "Both", "kind": "EPs", "date": ago(90), "artist": "Guest & Tool & Muse", "artist_ids": [TOOL, MUSE], "told": True}
    assert not found[mbid(1003)]["told"]
    query, = musicbrainz.asked
    assert MUSE in query and TOOL in query and "primarytype:(album OR ep OR single)" in query and f"[{ago(90)} TO *]" in query


def test_a_look_at_many_artists(library, musicbrainz):
    for number in range(26):
        library.add(f"Artist {number}", "Album", mbid(100 + number))
    musicbrainz.page = 2
    musicbrainz.groups = [group(number, f"New {number}", [(mbid(100 + number), "x")], ago(3)) for number in range(5)]
    assert discover.look(library.root, library.db, []) == ([], [])
    assert len(discover.read(library.db)["releases"]) == 5
    assert [query.count(" OR ") - 2 for query in musicbrainz.asked] == [24, 24, 24, 0]  # Three pages for the first 25 artists.


def test_a_look_that_fails(library, musicbrainz):
    many = {mbid(100 + number): f"Artist {number}" for number in range(60)}
    for one, name in many.items():
        library.add(name, "Album", one)
    first, second, third = mbid(100), mbid(130), mbid(155)  # One in each request.
    musicbrainz.groups = [group(1, "One", [(first, "x")], ago(3)), group(2, "Two", [(second, "x")], ago(3)), group(3, "Three", [(third, "x")], ago(3))]
    for error, told in ((HTTPError("503"), 25), (RetryError("503"), 25), (Offline("down"), 35)):
        musicbrainz.down, musicbrainz.asked = {second: error}, []
        with discover.changing(library.db) as known:
            known.clear()
            known |= {"releases": {mbid(1002): {"title": "Two", "kind": "Albums", "date": ago(5), "artist": "x", "artist_ids": [second], "told": True}}, "hidden": {}}
        news, failed = discover.look(library.root, library.db, [])
        titles = {one["title"] for one in discover.read(library.db)["releases"].values()}
        assert news == [] and len(failed) == told and titles == ({"One", "Two", "Three"} if told == 25 else {"One", "Two"})
        assert len(musicbrainz.asked) == (3 if told == 25 else 2)
        assert "last" not in discover.read(library.db) and discover.read(library.db)["tried"] > time.time() - 60


def test_a_look_that_is_stopped(library, musicbrainz):
    for number in range(30):
        library.add(f"Artist {number}", "Album", mbid(100 + number))
    musicbrainz.groups, musicbrainz.down = [group(1, "One", [(mbid(100), "x")], ago(3))], {mbid(129): KeyboardInterrupt()}
    with pytest.raises(KeyboardInterrupt):
        discover.look(library.root, library.db, [])
    known = discover.read(library.db)
    assert mbid(1001) in known["releases"] and "last" not in known


def test_what_leaves_the_list(library, musicbrainz):
    library.add("Muse", "Showbiz", MUSE)
    tool = library.add("Tool", "Lateralus", TOOL)
    corrected = group(1, "Corrected", [(MUSE, "Muse")], ago(3))
    musicbrainz.groups = [corrected, group(2, "Both", [(MUSE, "Muse"), (TOOL, "Tool")], ago(3)), group(3, "Tool's", [(TOOL, "Tool")], ago(3))]
    discover.look(library.root, library.db, [])
    musicbrainz.groups.remove(corrected)
    tool.remove()
    discover.look(library.root, library.db, [])
    assert {one["title"]: one["artist_ids"] for one in discover.read(library.db)["releases"].values()} == {"Both": [MUSE]}


def test_when_a_look_is_due(library, musicbrainz):
    assert discover.due(library.db)
    discover.look(library.root, library.db, [])
    assert "last" not in discover.read(library.db)  # There was no artist to look for.
    now = time.time()
    for known, due in (({"last": now - 80000, "tried": now - 80000}, False), ({"last": now - 90000, "tried": now - 90000}, True),
                       ({"last": now - 90000, "tried": now - 60}, False), ({"tried": now - 3000}, False), ({"tried": now - 3700}, True)):
        with discover.changing(library.db) as file:
            file.clear()
            file |= known | {"releases": {}, "hidden": {}}
        assert discover.due(library.db) == due, known


def test_a_new_find_makes_the_saved_albums_old(library, musicbrainz, monkeypatch):
    titles, asked = ["Showbiz"], []

    class Api:
        api_root = ""

        def get_json(self, url, params):
            asked.append(url)
            if not titles:
                raise Offline
            return {"release_group_count": 1, "release_groups": [{"id": "g", "title": titles[0], "primary_type": "Album"}]}
    monkeypatch.setattr(discography, "_api", Api)
    library.add("Muse", "Showbiz", MUSE)
    discography.albums_by(MUSE)
    discover.look(library.root, library.db, [])
    assert discography.albums_by(MUSE)[0]["title"] == "Showbiz" and len(asked) == 1
    musicbrainz.groups = [group(1, "New", [(MUSE, "Muse")], ago(1))]
    discover.look(library.root, library.db, [])
    titles.clear()
    assert discography.albums_by(MUSE)[0]["title"] == "Showbiz" and len(asked) == 2  # Asked again; the old list is better than none.
    titles.append("New")
    assert discography.albums_by(MUSE)[0]["title"] == "New"
    discover.look(library.root, library.db, [])
    discography.albums_by(MUSE)
    assert len(asked) == 3  # It was known by then.


def test_the_list(library, musicbrainz, monkeypatch):
    library.add("Muse", "Whole", MUSE, mb_releasegroupid=mbid(1001))
    library.add("Muse", "Part", MUSE, tracks=(1, 3), total=3, mb_releasegroupid=mbid(1002))
    library.add("Tool", "Lateralus", TOOL)
    folder = library.source / "Tool" / "Waits"
    folder.mkdir(parents=True)
    (folder / "1.flac").touch()
    monkeypatch.setattr(strays, "read_folder", lambda path: strays.Album("Tool", "Waits", [strays.Track(1, 1, 1, "x")], path))
    muse, tool = [(MUSE, "Muse")], [(TOOL, "Tool")]
    musicbrainz.groups = [
        group(1, "Whole", muse, ago(4)), group(2, "Part", muse, ago(5)), group(3, "Waits", tool, ago(6)), group(4, "Later", tool, ago(-30)),
        group(5, "Soon", muse, ago(-3)), group(6, "Lacks", tool, ago(2)), group(7, "Hidden", tool, ago(1))]
    discover.look(library.root, library.db, library.sources)
    discover.hide(library.db, "release", [mbid(1007)], True, discover.release_names(library.db))
    read = []
    monkeypatch.setattr(discography, "owned", lambda *a, real=discography.owned: read.append(1) or real(*a))
    found = discover.releases(library.root, library.db, library.sources)
    assert [(one["title"], one["mark"], one["announced"]) for one in found] == [
        ("Lacks", "", False), ("Part", "incomplete", False), ("Soon", "", True), ("Later", "", True)]
    assert found[0] == {"id": mbid(1006), "title": "Lacks", "kind": "Albums", "date": ago(2), "artist": "Tool", "artist_id": TOOL, "announced": False, "mark": ""}
    assert read == [1]


def test_singles(library, musicbrainz):
    library.add("Muse", "Drones", MUSE, tracks=(1, 2))  # Its songs are "Drones 1" and "Drones 2".
    library.add("Tool", "Lateralus", TOOL)
    muse, both = [(MUSE, "Muse")], [(MUSE, "Muse"), (mbid(77), "Guest")]
    musicbrainz.groups = [group(number, title, artists, ago(number), "Single") for number, (title, artists) in enumerate((
        ("Drones 1", muse), ("Drones 2 (feat. Guest)", both), ("Drones 1 / Drones 2", muse), ("Drones 1 / Other", muse), ("Drones 1 (Live)", muse), ("Lateralus 1", muse), ("Will", muse)), 1)]
    musicbrainz.groups.append(group(9, "Will", muse, ago(9)))
    discover.look(library.root, library.db, [])
    found = [(one["title"], one["kind"]) for one in discover.releases(library.root, library.db, [])]
    # Not those whose songs are in the library already. The song of another artist is another song.
    assert found == [("Drones 1 / Other", "Singles"), ("Drones 1 (Live)", "Singles"), ("Lateralus 1", "Singles"), ("Will", "Singles"), ("Will", "Albums")]


def test_a_folder_is_the_album_and_not_its_single(library, musicbrainz, monkeypatch):
    library.add("Muse", "Drones", MUSE)
    musicbrainz.groups = [group(1, "Will", [(MUSE, "Muse")], ago(1), "Single"), group(2, "Will", [(MUSE, "Muse")], ago(2))]
    discover.look(library.root, library.db, [])
    monkeypatch.setattr(discography, "owned", lambda *a, real=discography.owned: real(*a)._replace(folders=[strays.Album("Muse", "Will", [])]))
    assert [one["kind"] for one in discover.releases(library.root, library.db, [])] == ["Singles"]


def test_each_release_is_told_once(library, musicbrainz):
    def look():
        return [one["title"] for one in discover.look(library.root, library.db, [])[0]]
    assert look() == []  # An empty library.
    library.add("Muse", "Showbiz", MUSE)
    library.add("Tool", "Lateralus", TOOL)
    musicbrainz.groups, musicbrainz.down = [group(1, "Backlog", [(MUSE, "Muse")], ago(9))], {TOOL: HTTPError("503")}
    assert look() == []  # Not whole.
    musicbrainz.down = {}
    assert look() == []  # The first whole one.
    musicbrainz.groups += [group(2, "New", [(MUSE, "Muse")], ago(1)), group(3, "Coming", [(TOOL, "Tool")], ago(-5))]
    assert look() == ["New"] and look() == []
    musicbrainz.groups[2]["first_release_date"] = ago(0)
    assert look() == ["Coming"] and look() == []
    musicbrainz.groups.append(group(4, "Own", [(MUSE, "Muse")], ago(1)))
    library.add("Muse", "Own", MUSE, mb_releasegroupid=mbid(1004))
    assert look() == []


def test_the_text_about_new_releases():
    def text(*names):
        return notify.news([{"title": title, "artist": artist} for title, artist in names])
    assert text() == "" and text(("Drones", "Muse")) == "New: Drones by Muse"
    assert text(*[(title, "Muse") for title in "ABCDE"]) == "New: A by Muse, B by Muse, C by Muse and 2 more"


# ---- `groovedex new`, `status` and `auto`

@pytest.fixture
def groovedex(library, monkeypatch, capfd):
    """Runs a command. Returns its code, its data, the kinds of its problems and what it said."""
    config.save_user_settings({"library": str(library.root), "source": str(library.source)})

    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["groovedex", *arguments, "--json"])
        code = cli.main()
        out, err = capfd.readouterr()
        lines = [json.loads(line) for line in out.splitlines()]
        return code, lines[-1]["data"] if lines else None, [line["problem"] for line in lines if line["type"] == "problem"], out + err
    return run


def test_the_command_new(library, musicbrainz, groovedex, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", sent.append)
    assert groovedex("new") == (0, {"releases": []}, [], groovedex("new")[3])  # An empty library.
    library.add("Muse", "Showbiz", MUSE)
    library.add("Tool", "Lateralus", TOOL)
    musicbrainz.groups = [group(1, "Drones", [(MUSE, "Muse")], ago(3)), group(2, "Will", [(TOOL, "Tool")], ago(-9), "EP")]
    code, data, problems, _ = groovedex("new")
    assert (code, [one["title"] for one in data["releases"]], problems, sent) == (0, ["Drones", "Will"], [], [])
    musicbrainz.groups.append(group(3, "Later", [(MUSE, "Muse")], ago(1)))
    assert groovedex("new", "--notify")[0] == 0 and sent == ["New: Later by Muse"]
    asked = len(musicbrainz.asked)
    assert groovedex("new", f"--hide={mbid(1001)}")[:2] == (0, {"changed": [mbid(1001)]})
    assert groovedex("new", "--hidden")[:2] == (0, {"hidden": [{"id": mbid(1001), "kind": "release", "name": "Drones by Muse"}]})
    assert groovedex("new", f"--hide={mbid(9)}")[0] == groovedex("new", f"--show={mbid(9)}")[0] == groovedex("new", "--hidden", f"--show={mbid(1001)}")[0] == 2
    assert len(musicbrainz.asked) == asked  # These ask nobody.
    musicbrainz.down = {TOOL: Offline("down")}
    code, data, problems, said = groovedex("new")
    assert (code, [one["title"] for one in data["releases"]], problems) == (1, ["Later", "Will"], ["service"]) and "Muse, Tool" in said
    assert groovedex("new", f"--show={mbid(1001)}")[1] == {"changed": [mbid(1001)]} and groovedex("new", "--hidden")[1] == {"hidden": []}


def test_status_counts_the_new_releases(library, musicbrainz, groovedex, monkeypatch):
    library.add("Muse", "Showbiz", MUSE)
    assert groovedex("status")[1]["new_releases"] is None
    musicbrainz.groups = [group(1, "Drones", [(MUSE, "Muse")], ago(3)), group(2, "Will", [(MUSE, "Muse")], ago(-9))]
    discover.look(library.root, library.db, [])
    monkeypatch.setattr(socket.socket, "connect", lambda *_: pytest.fail("status asks nobody"))
    assert groovedex("status")[1]["new_releases"] == 1


def test_the_automatic_import_looks_once_a_day(library, musicbrainz, groovedex, monkeypatch):
    sent, codes = [], [0, 3, 0]
    monkeypatch.setattr(notify, "send", lambda text: text and sent.append(text))
    monkeypatch.setattr(auto, "run", lambda *_: codes.pop(0))
    library.add("Muse", "Showbiz", MUSE)
    musicbrainz.down = {MUSE: Offline("down")}
    assert groovedex("auto")[0] == 0 and len(musicbrainz.asked) == 1
    assert groovedex("auto")[0] == 3 and len(musicbrainz.asked) == 1  # Not every five minutes.
    musicbrainz.down, musicbrainz.groups = {}, [group(1, "Drones", [(MUSE, "Muse")], ago(3))]
    with discover.changing(library.db) as known:
        known |= {"last": 1, "tried": 1}
    assert groovedex("auto")[0] == 0 and sent == ["New: Drones by Muse"]
    monkeypatch.setattr(discover, "due", lambda _: True)
    monkeypatch.setattr(discover, "look", lambda *_: 1 / 0)
    codes.append(0)
    assert groovedex("auto")[0] == 0  # Whatever happens there.


# ---- Artists that fit

@pytest.fixture
def listenbrainz(monkeypatch):
    """`rows`: by artist, the similar ones as (ID, name, score, listeners). `down`: what an address with this text in it raises."""
    service = SimpleNamespace(rows={}, down={}, asked=[], top={"data": []}, bodies=[])

    def answer(value):
        def refuse():
            if isinstance(value, Exception):
                raise value
        return SimpleNamespace(raise_for_status=refuse, json=lambda: value)

    def request(method, url, params=None, json=None, timeout=None, headers=None):
        assert timeout and headers["User-Agent"].startswith("groovedex/") and method == ("POST" if json else "GET")
        service.asked.append(address := f"{url} {params or ''}")
        service.bodies.append(json)
        for text, error in service.down.items():
            if text in address:
                if isinstance(error, (Offline, Timeout)):
                    raise error
                return answer(error)
        if "similar-artists" in url:
            return answer([{"artist_mbid": one, "name": name, "comment": "", "type": "Group", "score": score, "reference_mbid": params["artist_mbids"]}
                           for one, name, score, _ in service.rows.get(params["artist_mbids"], [])])
        if url.endswith("/popularity/artist"):
            counts = {row[0]: row[3] for rows in service.rows.values() for row in rows}
            return answer([{"artist_mbid": one, "total_user_count": counts[one], "total_listen_count": 1} for one in json["artist_mbids"]])
        assert url.startswith("https://api.deezer.com/artist/")
        return answer(service.top)
    monkeypatch.setattr(discover.requests, "request", request)
    monkeypatch.setattr(discover, "PAUSE", 0)
    return service


def test_asking_listenbrainz(library, listenbrainz, monkeypatch):
    for number in range(2):
        library.add("Muse", f"Album {number}", MUSE)
    library.add("Tool", "Lateralus", TOOL)
    listenbrainz.rows = {MUSE: [(mbid(11), "Placebo", 50, 1000)], TOOL: [(mbid(12), "Karnivool", 50, 1000)]}
    assert discover.ask(library.root, library.db) == []
    similar = [address for address in listenbrainz.asked if "similar-artists" in address]
    assert MUSE in similar[0] and TOOL in similar[1] and len(similar) == 2 and len(listenbrainz.asked) == 4
    assert "Muse" not in str((listenbrainz.asked, listenbrainz.bodies)) and str(library.root) not in str(listenbrainz.asked)
    found = {one["name"]: one for one in discover.suggestions(library.root, library.db)}
    assert found["Placebo"] == {"id": mbid(11), "name": "Placebo", "about": "", "because": ["Muse"]}
    assert discover.ask(library.root, library.db) == [] and len(listenbrainz.asked) == 4  # Saved.
    monkeypatch.setattr(discover, "MOST", 1)
    monkeypatch.setattr(discography, "KEEP_ANSWERS", 0)
    listenbrainz.asked.clear()
    discover.ask(library.root, library.db)
    assert [TOOL in address for address in listenbrainz.asked if "similar-artists" in address] == [False]  # Those with the most albums.


def test_one_request_a_second(monkeypatch):
    waits = []
    monkeypatch.setattr(discover, "_answer", lambda *_, **__: None)
    monkeypatch.setattr(discover.time, "sleep", waits.append)
    monkeypatch.setattr(discover, "_last", 0.0)
    for _ in range(3):
        discover._listenbrainz("GET", "")
    assert waits[0] == 0 and all(0.9 < wait <= 1 for wait in waits[1:])


@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize(("error", "requests"), [(Offline("down"), 1), (Timeout("slow"), 1), (HTTPError("429"), 2), ("changed", 2), ([{"other": 1}], 2)])
def test_listenbrainz_does_not_answer(library, listenbrainz, monkeypatch, old, error, requests):
    library.add("Low", "Hey What", LOW)
    library.add("Low", "Double Negative", LOW)
    listenbrainz.rows = {LOW: [(mbid(11), "Placebo", 50, 1000)]}
    discover.ask(library.root, library.db)
    library.add("Muse", "Showbiz", MUSE)
    library.add("Tool", "Lateralus", TOOL)
    if old:
        monkeypatch.setattr(discography, "KEEP_ANSWERS", 0)
    listenbrainz.asked.clear()
    listenbrainz.down = {"similar-artists": error}
    failed = discover.ask(library.root, library.db)
    assert failed == (["Low", "Muse", "Tool"] if old else ["Muse", "Tool"])
    assert len(listenbrainz.asked) == (1 if requests == 1 else 3 if old else 2)
    assert [one["name"] for one in discover.suggestions(library.root, library.db)] == ["Placebo"]


def ranked(mine, rows, hidden=()):
    """The names, by rows of (name, score, listeners) for each artist of the library: {name: (albums, rows)}."""
    names = list(dict.fromkeys([*mine, *(name for some in rows.values() for name, *_ in some)]))
    ids = {name: mbid(at + 1) for at, name in enumerate(names)}
    answers = {ids[own]: [{"id": ids[name], "name": name, "about": "", "score": score, "listeners": count} for name, score, count in some] for own, some in rows.items()}
    back = {one: name for name, one in ids.items()}
    return [(back[one], [back[own] for own in because]) for one, because in
            discover.rank({ids[name]: discover.Artist(name, albums) for name, albums in mine.items()}, answers, {ids[name] for name in hidden})]


def test_each_taste_has_its_share():
    rock = [("U2", 300, 90000), ("Queen", 300, 100000), *((f"Band {at}", 100 - at, 2000) for at in range(30))]
    found = ranked({"Muse": 5, "Tool": 4, "Rapper": 1, "Singer": 1}, {
        "Muse": rock, "Tool": rock, "Rapper": [("MF Grimm", 40, 900), ("U2", 40, 90000)], "Singer": [("Ariana", 500, 50000)]})
    names = [name for name, _ in found]
    assert len(found) == 20 == len(set(names)) and not {"U2", "Queen"} & set(names[:6])
    assert {"MF Grimm", "Ariana"} <= set(names[:6])
    assert found[0] == ("Band 0", ["Muse", "Tool"]) and dict(found)["MF Grimm"] == ["Rapper"]
    more = ranked({"Muse": 1, "Tool": 9}, {"Muse": [("A", 9, 100)], "Tool": [("B", 9, 100)]})
    assert more == [("B", ["Tool"]), ("A", ["Muse"])]


def test_who_is_never_suggested():
    rows = {"Low": [("Slowdive", 50, 1000), ("Low Roar", 90, 1000), ("Muse", 90, 1000), ("Guest", 200, 1000), ("Unknown", 90, None), ("Not for me", 90, 1000)]}
    assert ranked({"Low": 1, "Muse": 1}, rows, ["Not for me"]) == [("Slowdive", ["Low"])]
    assert ranked({"Low": 1}, {"Low": []}) == []


def test_who_is_heard_most_comes_first(library, listenbrainz):
    library.add("Muse", "A", MUSE)
    library.add("Muse", "B", MUSE)
    library.add("Tool", "C", TOOL)
    listenbrainz.rows = {MUSE: [(mbid(11), "Placebo", 50, 1000)], TOOL: [(mbid(12), "Karnivool", 50, 1000)]}
    discover.ask(library.root, library.db)

    def names():
        return [one["name"] for one in discover.suggestions(library.root, library.db)]
    assert names() == ["Placebo", "Karnivool"]
    item = open_library(library.root, library.db).items("artist:Tool").get()
    item["plays"] = 12
    item.store()
    assert discover.artists(library.root, library.db)[TOOL] == ("Tool", 1, 12) and names() == ["Karnivool", "Placebo"]


def test_a_new_album_takes_the_artist_off_the_list(library, listenbrainz):
    library.add("Muse", "Showbiz", MUSE)
    listenbrainz.rows = {MUSE: [(TOOL, "Tool", 50, 1000), (mbid(11), "Placebo", 40, 1000)]}
    discover.ask(library.root, library.db)
    assert [one["name"] for one in discover.suggestions(library.root, library.db)] == ["Tool", "Placebo"]
    library.add("Tool", "Lateralus", TOOL)
    assert [one["name"] for one in discover.suggestions(library.root, library.db)] == ["Placebo"]


def test_the_command_discover(library, listenbrainz, groovedex):
    code, data, _, said = groovedex("discover")
    assert (code, data, listenbrainz.asked) == (0, {"artists": []}, []) and "MusicBrainz ID" in said
    library.add("Muse", "Showbiz", MUSE)
    listenbrainz.down = {"similar": Offline("down")}
    code, data, _, said = groovedex("discover")
    assert (code, data) == (1, {"artists": []}) and "ListenBrainz did not answer" in said
    listenbrainz.down, listenbrainz.rows = {}, {MUSE: [(mbid(at), f"Band {at}", 100 - at, 1000) for at in range(10, 40)]}
    code, data, problems, _ = groovedex("discover")
    assert (code, len(data["artists"]), problems) == (0, 20, [])
    assert data["artists"][0] == {"id": mbid(10), "name": "Band 10", "about": "", "because": ["Muse"]}
    listenbrainz.asked.clear()
    assert groovedex("discover", f"--hide={mbid(10)}", f"--hide={mbid(39)}")[1] == {"changed": [mbid(10), mbid(39)]}  # The last one was in no place.
    assert [one["name"] for one in groovedex("discover", "--hidden")[1]["hidden"]] == ["Band 10", "Band 39"]
    assert groovedex("discover", f"--hide={mbid(99)}")[0] == groovedex("discover", f"--show={mbid(11)}")[0] == 2 and not listenbrainz.asked
    assert mbid(10) not in [one["id"] for one in groovedex("discover")[1]["artists"]]
    assert groovedex("discover", f"--show={mbid(10)}")[1] == {"changed": [mbid(10)]}
    library.add("Tool", "Lateralus", TOOL)
    listenbrainz.down = {"similar": HTTPError("429")}
    code, data, problems, said = groovedex("discover")
    assert (code, len(data["artists"]), problems) == (1, 20, ["service"]) and "about Tool" in said


def test_saving_an_artist_for_later(library, listenbrainz, groovedex):
    library.add("Muse", "Showbiz", MUSE)
    listenbrainz.rows = {MUSE: [(mbid(at), f"Band {at}", 100 - at, 1000) for at in (10, 11)]}
    groovedex("discover")
    assert groovedex("discover", "--saved")[1] == {"saved": []}
    assert groovedex("discover", f"--save={mbid(10)}")[1] == {"changed": [mbid(10)]}
    assert groovedex("discover", f"--save={mbid(10)}")[1] == {"changed": []}
    assert [one["name"] for one in groovedex("discover", "--saved")[1]["saved"]] == ["Band 10"] and groovedex("discover", "--hidden")[1] == {"hidden": []}
    assert [one["name"] for one in groovedex("discover")[1]["artists"]] == ["Band 11"]
    assert groovedex("discover", f"--save={mbid(99)}")[0] == groovedex("discover", f"--unsave={mbid(11)}")[0] == groovedex("discover", f"--show={mbid(10)}")[0] == 2
    assert groovedex("discover", f"--unsave={mbid(10)}")[1] == {"changed": [mbid(10)]}
    assert [one["name"] for one in groovedex("discover")[1]["artists"]] == ["Band 10", "Band 11"]
    groovedex("discover", f"--hide={mbid(10)}")
    groovedex("discover", f"--save={mbid(10)}")  # One mark for each artist: the last one counts.
    assert (discover.hidden(library.db, "artist"), len(discover.hidden(library.db, "saved"))) == ([], 1)


def test_previews(listenbrainz, monkeypatch):
    def song(title, artist=42, url="https://cdnt-preview.dzcdn.net/a.mp3?hdnea=1"):
        return {"title": title, "preview": url, "artist": {"id": artist}}
    links = [{"type": "free streaming", "ended": True, "url": {"resource": "https://www.deezer.com/artist/41"}},
             {"type": "free streaming", "url": {"resource": "https://open.spotify.com/artist/9"}}]
    monkeypatch.setattr(discography, "links", lambda artist: links)
    assert discover.listen(MUSE) == [] and not listenbrainz.asked  # No search by name.
    links.append({"type": "free streaming", "ended": False, "url": {"resource": "https://www.deezer.com/artist/42"}})
    listenbrainz.top = {"data": [song("Other", 7), song("None", url=""), song("Plain", url="http://cdnt-preview.dzcdn.net/a"), song("Else", url="https://dzcdn.net.example/a"),
                                 *(song(f"Song {at}") for at in range(6))]}
    assert [one["title"] for one in discover.listen(MUSE)] == [f"Song {at}" for at in range(5)]
    assert discover.listen(MUSE)[0]["url"] == "https://cdnt-preview.dzcdn.net/a.mp3?hdnea=1" and len(listenbrainz.asked) == 2  # Not saved.
    for answer, text in (({"error": {"code": 4, "message": "Quota limit exceeded"}}, "Quota"), (Offline("down"), "did not answer")):
        listenbrainz.top, listenbrainz.down = answer, {"deezer": answer} if text != "Quota" else {}
        with pytest.raises(config.Failed, match=text):
            discover.listen(MUSE)
    listenbrainz.top, listenbrainz.down = {"error": {"code": 800}}, {}
    assert discover.listen(MUSE) == []


# ---- Playlists from ListenBrainz

def made_for(number, kind, days, left, songs, naive=False):
    """A playlist as ListenBrainz gives it, `days` old and good for `left` more days (None: it does not expire)."""
    now = datetime.now(timezone.utc)
    ends = None if left is None else now + timedelta(days=left)
    about = {"algorithm_metadata": {"source_patch": kind}} | ({"expires_at": (ends.replace(tzinfo=None) if naive else ends).isoformat()} if ends else {})
    tracks = [{"identifier": [f"https://musicbrainz.org/recording/{one}"], "title": title, "creator": " feat. ".join(artists), "album": "Somewhere", "duration": 200000,
               "extension": {"https://musicbrainz.org/doc/jspf#track": {"additional_metadata": {"artists": [{"artist_credit_name": name} for name in artists]}}}}
              for one, title, *artists in songs]
    return {"playlist": {"identifier": f"https://listenbrainz.org/playlist/{mbid(number)}", "title": f"{kind} for someone", "date": (now - timedelta(days=days)).isoformat(),
                         "extension": {"https://musicbrainz.org/doc/jspf#playlist": {"additional_metadata": about}}, "track": tracks}}


@pytest.fixture
def made(monkeypatch):
    """`lists`: what ListenBrainz made for the name "some one". An address with a text in `down` raises what is there."""
    service = SimpleNamespace(lists=[], down={}, asked=[])

    def request(method, url, params=None, timeout=None, headers=None):
        assert method == "GET" and timeout and set(headers) == {"User-Agent"}
        service.asked.append(url)
        for text, error in service.down.items():
            if text in url:
                raise error
        if url.endswith("/createdfor"):
            answer = {"playlists": [{"playlist": one["playlist"] | {"track": []}} for one in service.lists]}
        else:
            answer = next(one for one in service.lists if one["playlist"]["identifier"].endswith(url.rpartition("/")[2]))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: answer)
    monkeypatch.setattr(discover.requests, "request", request)
    monkeypatch.setattr(discover, "PAUSE", 0)
    return service


def test_the_playlists_for_a_name(made):
    song = [(mbid(501), "Starlight", "Muse", "Guest")]
    made.lists = [made_for(1, "weekly-jams", 9, 5, song), made_for(2, "weekly-jams", 2, 12, song, naive=True), made_for(3, "weekly-exploration", 2, 12, []), made_for(4, "daily-jams", 20, -1, song),
                  made_for(5, "top-discoveries-for-year", 300, None, song), made_for(6, "../../Etc/x", 1, 5, []), made_for(7, "///", 1, 5, song)]
    found = discover.recommended("some one/?")
    assert set(found) == {"Weekly Jams", "Weekly Exploration", "Etc X"}  # The newest of each kind that has an end which is not past.
    assert made.asked[0].endswith("/1/user/some%20one%2F%3F/playlists/createdfor") and len(made.asked) == 4 and any(mbid(2) in url for url in made.asked)
    one, = found["Weekly Jams"]
    assert (one.title, one.artists, one.duration, one.recording, one.link) == ("Starlight", ["Muse", "Guest"], 200.0, mbid(501), f"https://musicbrainz.org/recording/{mbid(501)}")


@pytest.mark.parametrize(("where", "error", "text"), [
    ("createdfor", HTTPError("404", response=SimpleNamespace(status_code=404)), "^ListenBrainz does not know the name someone$"), ("createdfor", Offline("down"), "^ListenBrainz did not answer. Is"),
    ("/playlist/", HTTPError("503"), "did not answer as it should: 503"), ("createdfor", JSONDecodeError("x", "<html>", 0), "web page")])
def test_no_playlists_from_listenbrainz(library, made, groovedex, where, error, text):
    library.add("Muse", "Showbiz", MUSE)
    config.change_settings({"listenbrainz_user": "someone"})
    made.lists, made.down = [made_for(1, "weekly-jams", 1, 5, [])], {where: error}
    with pytest.raises(config.Failed, match=text):
        discover.recommended("someone")
    assert groovedex("playlist", "--listenbrainz")[0] == 1 and not list(library.root.glob("*.m3u8"))


@pytest.fixture
def heard(library, made):
    """A library with songs of both playlists, and the setting."""
    for title, recording in (("Drones", 501), ("Absolution", 502)):
        album = library.add("Muse", title, MUSE, mb_trackid=mbid(recording))
        for item in album.items():
            item.filepath.parent.mkdir(parents=True)
            item.filepath.touch()
    made.lists = [made_for(1, "weekly-jams", 1, 5, [(mbid(502), "Named otherwise", "Someone else"), (mbid(900), "Drones 1 (feat. Guest)", "Muse"), (mbid(901), "Not here", "Muse")]),
                  made_for(2, "weekly-exploration", 1, 5, [(mbid(902), "Unknown", "Nobody")])]
    return library.root


def test_the_command_for_playlists_from_listenbrainz(library, made, heard, groovedex, monkeypatch):
    jams, files = heard / "Weekly Jams.m3u8", config.output_dir(library.db)
    code, _, _, err = groovedex("playlist", "--listenbrainz")
    assert code == 2 and "listenbrainz_user=" in err and not made.asked
    config.change_settings({"library": str(heard), "listenbrainz_user": "someone"})
    for more in ("--smart", "--name=x", "--output=x.m3u8", "some.csv"):
        assert groovedex("playlist", "--listenbrainz", more)[0] == 2
    assert not made.asked and groovedex("playlist", "--listenbrainz", "--dry-run")[0] == 0 and not jams.exists() and not files.exists()

    code, data, _, _ = groovedex("playlist", "--listenbrainz")
    assert code == 0 and [(one["name"], one["file"], [song["title"] for song in one["missing"]]) for one in data["playlists"]] == [
        ("Weekly Jams", str(jams), ["Not here"]), ("Weekly Exploration", None, ["Unknown"])]
    assert [(len(one["found"]), {song["how"] for song in one["found"]} <= {"recording", "title"}, all(song["item"] for song in one["found"])) for one in data["playlists"]] == [
        (2, True, True), (0, True, True)]
    assert [line for line in jams.read_text().splitlines() if not line.startswith("#")] == ["Muse/Absolution/1.flac", "Muse/Drones/1.flac"]  # In their order.
    assert [path.name for path in heard.glob("*.m3u8")] == ["Weekly Jams.m3u8"]
    assert [song.title for song in playlist.read_exportify(files / "Weekly Exploration - missing.csv")] == ["Unknown"]
    assert mbid(901) in (files / "Weekly Jams - missing.m3u8").read_text()

    made.lists[0] = made_for(3, "weekly-jams", 0, 6, [(mbid(501), "Drones 1", "Muse")])
    monkeypatch.setattr(ask, "possible", lambda: False)
    assert groovedex("playlist", "--listenbrainz")[0] == 0 and "Absolution" not in jams.read_text()  # Its own file: no question.
    assert not (files / "Weekly Jams - missing.csv").exists()


def test_a_playlist_of_the_person_with_that_name(library, made, heard, groovedex, monkeypatch):
    config.change_settings({"library": str(heard), "listenbrainz_user": "someone"})
    made.lists[1] = made_for(2, "weekly-exploration", 1, 5, [(mbid(501), "Drones 1", "Muse")])
    jams, other = heard / "Weekly Jams.m3u8", heard / "Weekly Exploration.m3u8"
    jams.write_text(mine := "#EXTM3U\nmine.flac\n")
    monkeypatch.setattr(ask, "possible", lambda: False)
    code, _, _, err = groovedex("playlist", "--listenbrainz")
    assert code == 2 and "--yes" in err and jams.read_text() == mine and not other.exists()  # Nothing is written.
    asked = []
    monkeypatch.setattr(ask, "possible", lambda: True)
    monkeypatch.setattr(ask, "yes", lambda question, default=False: asked.append(question) or False)
    assert groovedex("playlist", "--listenbrainz")[0] == 1 and len(asked) == 1 and jams.read_text() == mine and not other.exists()
    assert groovedex("playlist", "--listenbrainz", "--dry-run")[0] == 0 and len(asked) == 1 and jams.read_text() == mine
    assert groovedex("playlist", "--listenbrainz", "--yes")[0] == 0 and len(asked) == 1 and jams.read_text() != mine and other.exists()
