"""What the person plays, from ListenBrainz (007, story 6)."""

import json
import sys
import time
from types import SimpleNamespace

import pytest
from requests.exceptions import ConnectionError as Offline
from requests.exceptions import HTTPError
from test_groovedex import library_item

from groovedex import backup, cli, config, discover, listens, playlist
from groovedex.fields import open_library

NOW = int(time.time())
ONE, OTHER = (f"{number:08d}-0000-4000-8000-000000000000" for number in (1, 2))


def listen(at, title, artist="Muse", recording="", mapped=""):
    about = {"artist_name": artist, "track_name": title, "additional_info": {"recording_mbid": recording} if recording else {}}
    return {"listened_at": at, "track_metadata": about | ({"mbid_mapping": {"recording_mbid": mapped, "artists": [{"artist_credit_name": artist.split(" feat. ")[0]}]}} if mapped else {})}


@pytest.fixture
def service(monkeypatch):
    """`heard`: every listen. `size`: how many one answer has. `fail_at`: the request that fails."""
    state = SimpleNamespace(heard=[], size=1000, asked=[], fail_at=None, error=Offline("down"))

    def request(method, url, params=None, timeout=None, headers=None):
        assert method == "GET" and timeout and params["count"] == 1000
        state.asked.append((url, params))
        if state.fail_at == len(state.asked):
            if isinstance(state.error, HTTPError):
                return SimpleNamespace(raise_for_status=lambda: (_ for _ in ()).throw(state.error))
            raise state.error
        found = sorted((one for one in state.heard if one["listened_at"] < params.get("max_ts", NOW * 2)), key=lambda one: -one["listened_at"])
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"payload": {"listens": found[:state.size]}})
    monkeypatch.setattr(discover.requests, "request", request)
    monkeypatch.setattr(discover, "PAUSE", 0)
    return state


@pytest.fixture
def world(tmp_path, monkeypatch, capfd):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)

    def add(title, artist="Muse", recording="", **fields):
        item = library_item(root, f"{artist}/{fields.get('album', 'A')}/{title}.flac", **{"album": "A", "albumartist": artist, "length": 60.0, "added": 1.0} | fields)
        item.title, item.artist, item.mb_trackid = title, artist, recording
        open_library(root, db).add_album([item])

    def run(user="me"):
        config.save_user_settings({"library": str(root), "listenbrainz_user": user})
        monkeypatch.setattr(sys, "argv", ["groovedex", "listens", "--json"])
        code = cli.main()
        out, err = capfd.readouterr()
        return code, json.loads(out.splitlines()[-1]) if out else None, out + err

    def plays():
        return {item.title: item.get("plays") for item in open_library(root, db).items()}
    return SimpleNamespace(root=root, db=db, add=add, run=run, plays=plays, item=lambda title: open_library(root, db).items(f"title:{title}").get())


def test_plays_are_counted_for_sure_matches(world, service):
    world.add("Uno", recording=ONE)
    world.add("Uno", recording=ONE, album="Best of")  # The same recording: both were heard.
    world.add("Low", artist="Low Band")
    world.add("Showbizz")
    world.add("Silent")
    service.heard = [listen(100, "Another name", "Someone", recording=ONE), listen(300, "uno", mapped=ONE), listen(200, "Uno (Remastered 2011)"),
                     listen(150, "Uno (Live)"), listen(160, "Low", "Low"), listen(170, "Showbiz"), listen(180, "Low", "Low Band feat. Guest", mapped=OTHER)]
    code, result, _ = world.run()
    assert code == 0 and result["data"] == {"read": 7, "matched": 3, "unknown": 3}
    assert world.plays() == {"Uno": 3, "Low": 1, "Showbizz": 0, "Silent": 0}
    assert world.item("Uno").last_played == 300 and world.item("Silent").get("last_played") is None
    assert [item.get("plays") for item in open_library(world.root, world.db).items("title:Uno")] == [3, 3]
    assert service.asked[0][0] == "https://api.listenbrainz.org/1/user/me/listens"


@pytest.mark.parametrize("size", [1, 3, 7, 1000])
def test_every_listen_counts_once(world, service, size):
    """Several listens of one second, also where an answer ends."""
    world.add("Uno")
    service.size, service.heard = size, [listen(at, "Uno") for at in (10, 20, 20, 30, 40, 40, 50, 60, 70)]
    if size == 1:  # More of one second than an answer holds cannot be read: nobody plays a thousand songs in a second.
        service.heard = [listen(at, "Uno") for at in range(10, 100, 10)]
    assert world.run()[1]["data"]["read"] == 9 and world.plays() == {"Uno": 9}
    service.heard += [listen(80, "Uno"), listen(90 + size, "Uno")]
    assert world.run()[1]["data"]["read"] == (1 if size == 1 else 2)


def test_a_stop_halfway(world, service):
    world.add("Uno")
    world.add("Never")
    service.size, service.heard = 3, [listen(at, "Uno") for at in range(1, 21)]
    service.fail_at = 4
    code, result, said = world.run()
    assert code == 1 and "did not answer" in said and 0 < world.plays()["Uno"] < 20 and world.plays()["Never"] is None  # Not known yet.
    service.fail_at = None
    service.heard += [listen(30, "Uno"), listen(31, "Uno")]
    assert world.run()[0] == 0 and world.plays() == {"Uno": 22, "Never": 0}
    assert world.item("Uno").last_played == 31
    service.heard += [listen(at, "Uno") for at in range(40, 50)]
    service.fail_at = len(service.asked) + 2
    assert world.run()[0] == 1 and world.plays() == {"Uno": 22, "Never": 0}  # Not a part of the new ones.
    service.fail_at = None
    assert world.run()[0] == 0 and world.plays() == {"Uno": 32, "Never": 0}


def test_another_user_starts_anew(world, service):
    world.add("Uno")
    service.heard = [listen(10, "Uno")]
    world.run()
    service.heard = [listen(5, "Uno"), listen(6, "Uno"), listen(7, "Uno")]
    assert world.run("you")[1]["data"]["read"] == 3 and world.plays() == {"Uno": 3}


def test_a_song_that_comes_later_has_its_earlier_plays(world, service):
    world.add("Uno")
    service.heard = [listen(10, "Uno"), listen(20, "Later")]
    world.run()
    world.add("Later")
    asked = len(service.asked)
    listens.count(world.root, world.db)
    assert world.plays() == {"Uno": 1, "Later": 1} and len(service.asked) == asked


def test_nothing_is_known(world, service):
    world.add("Uno")
    listens.count(world.root, world.db)  # No record.
    assert world.run()[0] == 0 and world.plays() == {"Uno": None}  # No plays at that name: nothing says "never played".
    service.fail_at, service.error = len(service.asked) + 1, HTTPError(response=SimpleNamespace(status_code=404))
    code, _, said = world.run("nobody")
    assert code == 1 and "does not know the name nobody" in said
    assert world.run("")[0] == 2


def test_the_files_and_other_fields_stay(world, service):
    world.add("Uno")
    before = dict(world.item("Uno"))
    service.heard = [listen(10, "Uno")]
    world.run()
    after = dict(world.item("Uno"))
    assert {name for name in after if after[name] != before.get(name)} == {"plays", "last_played"}


def test_playlists_of_plays(world, service):
    for title in ("Often", "Once", "Never"):
        world.add(title)
    playlist.smart(world.root, world.db)
    assert not {"Most played", "Never played", "Not heard for a year"} & {path.stem for path in world.root.glob("*.m3u8")}
    service.heard = [listen(NOW - 10, "Often"), listen(NOW - 20, "Often"), listen(NOW - 400 * 86400, "Once")]
    world.run()  # It brings the playlists up to date.

    def songs(name):
        return [line.rpartition("/")[2] for line in (world.root / f"{name}.m3u8").read_text().splitlines() if not line.startswith("#")]
    assert songs("Most played") == ["Often.flac", "Once.flac"] and songs("Never played") == ["Never.flac"] and songs("Not heard for a year") == ["Once.flac"]


def test_once_a_day(world, service, monkeypatch):
    world.add("Uno")
    config.save_user_settings({"library": str(world.root), "listenbrainz_user": "me"})
    listens.daily(world.root, world.db)
    assert not service.asked  # Only after the person did it once.
    service.heard = [listen(10, "Uno")]
    world.run()
    asked = len(service.asked)
    listens.daily(world.root, world.db)
    assert len(service.asked) == asked
    monkeypatch.setattr(listens.time, "time", lambda: NOW + 2 * 86400)
    service.heard.append(listen(20, "Uno"))
    listens.daily(world.root, world.db)
    assert world.plays() == {"Uno": 2}
    service.fail_at = len(service.asked) + 1
    monkeypatch.setattr(listens.time, "time", lambda: NOW + 4 * 86400)
    listens.daily(world.root, world.db)  # The import goes on, whatever happens.


def test_the_record_is_in_the_backup():
    assert config.Path("x.db").with_suffix(".listens.json") == listens.record_path(config.Path("x.db")) and ".listens.json" in backup.RECORDS
