"""Other programs and services (007, story 9): what they get, and what happens if they refuse or do not answer. All of them are stand-ins."""

import gzip
import io
import json
import os
import shutil
import socketserver
import subprocess
import sys
import threading
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from beets.library import Item, Library
from test_groovedex import noise

from groovedex import cli, config, others, ui

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
KEY = "SECRET-of-the-server"


class Service:
    """A stand-in: it keeps each request, and gives `answer`: (code, body), or a function of the request that returns it."""

    def __init__(self, answer=(200, b"")):
        self.answer, self.got = answer, []
        service = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                request = SimpleNamespace(method=self.command, path=self.path, headers=dict(self.headers), body=body)
                service.got.append(request)
                code, text = service.answer(request) if callable(service.answer) else service.answer
                self.send_response(code)
                if code == 302:
                    self.send_header("Location", "http://127.0.0.1:9/elsewhere")
                if code == 401:
                    self.send_header("WWW-Authenticate", 'Digest realm="x", nonce="abc", qop="auth", algorithm=MD5')
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)
            do_GET = do_POST = do_PUT = answer

            def log_message(self, *_):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def service():
    one = Service()
    yield one
    one.close()


@pytest.fixture
def mpd():
    """MPD speaks lines, not HTTP."""
    got = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write(b"OK MPD 0.23.5\n")
            for line in self.rfile:
                got.append(line.decode().rstrip("\n"))
                self.wfile.write(b"updating_db: 1\nOK\n" if line == b"update\n" else b"OK\n")
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(got=got, url=f"127.0.0.1:{server.server_address[1]}")
    server.shutdown()
    server.server_close()


@pytest.fixture
def run(monkeypatch, capfd):
    """Runs a command here. Returns its code, its records and its text."""
    def groovedex(*words, stdin="", js=True):
        monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, words), *(["--json"] if js else [])])
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        code = cli.main() or 0
        out, err = capfd.readouterr()
        return code, [json.loads(line) for line in out.splitlines()] if js else out, err
    return groovedex


@pytest.fixture
def place(tmp_path):
    """A library with one album, and settings that name it."""
    root = tmp_path / "lib"
    song = root / "Muse/1999 - Showbiz/01-01 - Uno.flac"
    noise(song, title="Uno", track=1, album="Showbiz")
    db = config.organizer_library_db(root)
    db.parent.mkdir(parents=True, exist_ok=True)
    Library(str(db), directory=str(root)).add_album([Item.from_path(os.fsencode(song))])
    config.save_user_settings({"library": str(root)})
    return SimpleNamespace(root=root, db=db, album=song.parent, tmp=tmp_path)


def subsonic(status="ok"):
    more = {"scanStatus": {"count": 3}} if status == "ok" else {"error": {"code": 40, "message": f"Wrong password {KEY}"}}
    return 200, json.dumps({"subsonic-response": {"status": status} | more}).encode()


def sections(request):
    return 200, b'<MediaContainer><Directory key="1" type="movie"/><Directory key="2" type="artist"/><Directory key="5" type="artist"/></MediaContainer>'


# ---- Music servers

def test_each_music_server_is_asked_in_its_way(run, service, mpd):
    answers = {"subsonic": subsonic(), "emby": (204, b""), "plex": sections, "kodi": (200, b'{"result": "OK"}')}
    asked = {}
    for name, answer in answers.items():
        service.answer, service.got[:] = answer, []
        config.save_user_settings({"server": name, "server_url": service.url + "/", "server_user": "me", "server_key": KEY})
        code, [result], _ = run("server")
        assert code == 0 and result["data"] == {"answered": True}, name
        asked[name] = [(one.method, one.path.split("?")[0]) for one in service.got]
        assert KEY not in "".join(one.path for one in service.got), name  # The log of a server has the addresses.
        headers = service.got[0].headers
        if name == "emby":
            assert headers["X-Emby-Token"] == KEY and headers["Authorization"] == f'MediaBrowser Token="{KEY}"'
        elif name == "plex":
            assert all(one.headers["X-Plex-Token"] == KEY for one in service.got)
        elif name == "kodi":
            assert json.loads(service.got[0].body)["method"] == "AudioLibrary.Scan" and headers["Authorization"].startswith("Basic ")
        else:
            assert "u=me" in service.got[0].path
    assert asked == {"subsonic": [("GET", "/rest/startScan")], "emby": [("POST", "/Library/Refresh")], "kodi": [("POST", "/jsonrpc")],
                     "plex": [("GET", "/library/sections"), ("GET", "/library/sections/2/refresh"), ("GET", "/library/sections/5/refresh")]}
    config.save_user_settings({"server": "mpd", "server_url": mpd.url, "server_key": 'a"b\\c'})
    assert run("server")[0] == 0 and mpd.got == [r'password "a\"b\\c"', "update", "close"]


def test_a_music_server_that_refuses_or_is_off(run, service):
    off = "http://127.0.0.1:9"
    wrong = {"subsonic": [(subsonic("failed"), "Wrong password ***"), ((200, b"<html>"), "non-JSON")], "emby": [((401, b""), "key"), ((302, b""), "302"), ((500, KEY.encode()), "500")],
             "plex": [((200, b"<a/>"), "no music library"), ((200, b"no"), "no answer of Plex"), ((403, b""), "key")], "kodi": [((401, b""), "401"), ((200, b'{"error": 1}'), "error")], "mpd": []}
    for name, cases in wrong.items():
        for url, answer, said in [(service.url, *case) for case in cases] + [(off if name != "mpd" else "127.0.0.1:9", None, "does not answer (Connection refused)")]:
            service.answer = answer
            config.save_user_settings({"server": name, "server_url": url, "server_user": "me", "server_key": KEY})
            code, [problem, result], text = run("server")
            assert code == 1 and problem["problem"] == "service" and said in problem["text"] and result["data"] == {"answered": False}, (name, problem)
            assert KEY not in json.dumps([problem, result]) + text and "?" not in problem["text"], name


def test_without_a_music_server_nothing_is_asked(run, place, monkeypatch):
    monkeypatch.setattr(others, "tell_server", lambda: pytest.fail("asked"))
    assert run("server")[0] == 2
    assert run("album", "edit", place.album, "genres=Jazz")[0] == 0


def test_the_music_server_hears_once_of_each_change(run, place, service):
    service.answer = subsonic()
    config.save_user_settings({"server": "subsonic", "server_url": service.url, "server_user": "me", "server_key": KEY})
    for quiet in (["search", "Uno"], ["album", "remove", place.album, "--dry-run"], ["mark", place.album, "--rating", "4"], ["config", "keep=clean"]):
        assert run(*quiet)[0] == 0 and not service.got, quiet
    code, records, _ = run("album", "remove", place.album, "--yes")
    assert code == 0 and len(service.got) == 1 and "notes" not in records[-1]


def test_a_music_server_that_is_off_is_only_a_note(run, place):
    """SC-004: the work is done, and the code is 0."""
    config.save_user_settings({"server": "subsonic", "server_url": "http://127.0.0.1:9", "server_user": "me", "server_key": KEY})
    code, [result], text = run("album", "remove", place.album, "--yes")
    assert code == 0 and result["outcome"] == "ok" and result["data"]["removed"] and not place.album.exists()
    [note] = result["notes"]
    assert note["kind"] == "server" and "does not answer" in note["text"] and "groovedex server" in note["text"]
    assert KEY not in json.dumps(result) + text and "t=" not in note["text"]


def test_an_import_with_a_music_server_that_is_off(place):
    """Row 9 of quickstart.md, as a real process."""
    config.save_user_settings({"server": "mpd", "server_url": "127.0.0.1:9", "server_key": KEY})
    noise(place.tmp / "in/New/1.flac", title="Three", track=1, album="New")
    done = subprocess.run([*ui.GROOVEDEX, "import", str(place.tmp / "in"), "--as-is", "--no-lyrics", "--no-check", "--json"],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    result = json.loads(done.stdout.splitlines()[-1])
    assert done.returncode == 0 and result["outcome"] == "ok" and len(result["data"]["added"]) == 1
    assert [note["kind"] for note in result["notes"]] == ["server"] and KEY not in done.stdout + done.stderr


# ---- The keys

def test_no_key_leaves_the_settings(run, place, monkeypatch):
    names = [name for name in config.SECRETS]
    keys = {name: f"SECRET-{name}" for name in names}
    code, [result], text = run("config", *(f"{name}=-" for name in names), stdin="".join(f"{key}\n" for key in keys.values()))
    assert code == 0 and config.user_setting("server_key") == "SECRET-server_key"
    assert all(result["data"]["settings"][name] is True for name in names) and "SECRET" not in json.dumps(result) + text
    for name in names:  # On a command line: refused, and not repeated.
        code, _, err = run("config", f"{name}=TYPED")
        assert code == 2 and "TYPED" not in err
    assert run("backup", "-o", place.tmp / "b.zip")[0] == 0
    with zipfile.ZipFile(place.tmp / "b.zip") as archive:
        assert not any(b"SECRET" in archive.read(name) for name in archive.namelist())
    # The page gets no key, and gives those that it saves to the command on its standard input.
    commands = []
    popen = subprocess.Popen
    monkeypatch.setattr(ui.subprocess, "Popen", lambda command, **options: commands.append(command) or popen(command, **options))
    site = ui.Site(place.root, [], None)
    assert "SECRET" not in json.dumps(site.settings()) and "player" not in site.settings()["values"]
    site.save_settings({name: f"SECRET-new-{name}" for name in names})
    assert commands and "SECRET" not in str(commands) and config.user_setting("setlist_key") == "SECRET-new-setlist_key"
    assert not [path for path in config.organizer_data_dir().rglob("*") if path.is_file() and b"SECRET" in path.read_bytes()]
    assert Path(config.CONFIG_PATH).stat().st_mode & 0o77 == 0


# ---- AcoustID

RECORDING = "1c9f1380-2516-4fc9-a3e6-f9f61941d090"


@pytest.fixture
def with_recordings(place, service, monkeypatch):
    """70 songs with a recording, one without, and one whose file is gone. AcoustID is the stand-in."""
    library = Library(str(place.db), directory=str(place.root))
    song = library.items().get().filepath
    for at in range(71):
        library.add(Item(title=str(at), length=200.0, mb_trackid=f"{at:08}{RECORDING[8:]}", path=os.fsencode(song if at < 70 else place.root / "gone.flac")))
    monkeypatch.setattr(others.acoustid, "set_base_url", lambda url: url.startswith("https://") and monkeypatch.setattr(others.acoustid, "API_BASE_URL", service.url + "/"))
    monkeypatch.setattr(others, "fingerprint", lambda path: (200.4, "AQAA"))
    service.answer = (200, b'{"status": "ok"}')
    config.save_user_settings({"acoustid_key": KEY})
    return place


def submitted(service) -> list[dict]:
    """The fields of each request."""
    return [dict(urllib.parse.parse_qsl((gzip.decompress(one.body) if one.headers.get("Content-Encoding") == "gzip" else one.body).decode())) for one in service.got]


def test_acoustid_gets_the_songs_with_a_recording_once(run, with_recordings, service):
    before = {path: path.read_bytes() for path in (*with_recordings.root.rglob("*.flac"), with_recordings.db)}
    code, records, _ = run("share", "acoustid", "--yes")
    assert code == 0 and records[-1]["data"] == {"sent": 70}
    first, second = submitted(service)
    assert first["user"] == KEY and (first["duration.0"], first["fingerprint.0"], first["mbid.0"]) == ("200", "AQAA", f"{0:08}{RECORDING[8:]}")
    assert {name.partition(".")[0] for name in first} == {"client", "user", "format", "duration", "fingerprint", "mbid"}  # Nothing else about the songs.
    assert sum(name.startswith("mbid") for name in (*first, *second)) == 70 and all(KEY not in one.path for one in service.got)
    assert before == {path: path.read_bytes() for path in before}
    code, records, _ = run("share", "acoustid", "--yes")
    assert code == 0 and records[-1]["data"] == {"sent": 0} and len(service.got) == 2


def test_acoustid_asks_first_and_needs_a_key(run, with_recordings, service, monkeypatch):
    assert run("share", "acoustid")[0] == 2  # Nobody can answer.
    monkeypatch.setattr(others.ask, "possible", lambda: True)
    asked = []
    monkeypatch.setattr("builtins.input", lambda text: asked.append(text) or "n")
    code, out, _ = run("share", "acoustid", js=False)
    assert code == 1 and asked and "70 song(s)" in out and "Nothing sent." in out
    config.save_user_settings({"acoustid_key": ""})
    code, _, err = run("share", "acoustid", "--yes")
    assert code == 2 and "acoustid_key" in err and not service.got


def test_acoustid_refuses_or_is_off(run, with_recordings, service, monkeypatch):
    for answer in ((400, json.dumps({"status": "error", "error": {"code": 4, "message": f"invalid key {KEY}"}}).encode()), (500, b"")):
        service.answer = answer
        code, records, text = run("share", "acoustid", "--yes")
        assert code == 1 and records[-2]["problem"] == "service" and "AcoustID" in records[-2]["text"] and records[-1]["data"] == {"sent": 0}
        assert KEY not in json.dumps(records) + text and not others.shared_path(with_recordings.db).exists()
    answers = iter([(200, b'{"status": "ok"}'), (500, b"")])
    service.answer = lambda _: next(answers)
    code, records, _ = run("share", "acoustid", "--yes")
    assert code == 1 and records[-1]["data"] == {"sent": 64}
    service.answer = (200, b'{"status": "ok"}')
    assert run("share", "acoustid", "--yes")[1][-1]["data"] == {"sent": 6}  # Only the others.


# ---- A concert

LINK = "https://www.setlist.fm/setlist/muse/2007/wembley-stadium-london-england-63de4613.html"
PLAYED = {"id": "63de4613", "eventDate": "16-06-2007", "artist": {"name": "Muse", "mbid": "x"}, "venue": {"name": "Wembley / Stadium"}, "sets": {"set": [
    {"song": [{"name": "Dance of the Knights", "tape": True}, {"name": "Uno"}, {"name": "Lost", "info": "x"}]}, {"encore": 1, "song": [{"name": "Feeling Good", "cover": {"name": "Nina Simone"}}, {"name": ""}]}]}}


@pytest.fixture
def setlists(place, service, monkeypatch):
    monkeypatch.setattr(others, "SETLISTS", service.url + "/setlist/")
    config.save_user_settings({"setlist_key": KEY})
    service.answer = (200, json.dumps(PLAYED).encode())
    noise(place.root / "Nina/2.flac", title="Feeling Good", artist="Nina Simone", albumartist="Nina Simone", album="Alb")
    noise(place.root / "Muse/1.flac", title="Uno", artist="Muse", albumartist="Muse", album="Alb")
    library = Library(str(place.db), directory=str(place.root))
    for name in ("Nina/2.flac", "Muse/1.flac"):
        library.add(Item.from_path(os.fsencode(place.root / name)))
    return place


def test_a_playlist_of_a_concert(run, setlists, service):
    for shape in (PLAYED, {**PLAYED, "sets": None, "set": PLAYED["sets"]["set"]}):
        service.answer = (200, json.dumps(shape).encode())
        code, records, _ = run("playlist", "--concert", LINK, "--yes")
        data = records[-1]["data"]
        assert code == 0 and [one["title"] for one in data["found"]] == ["Uno", "Feeling Good"] and [one["title"] for one in data["missing"]] == ["Lost"]
    assert Path(data["file"]).name == "Muse - 2007-06-16 - Wembley - Stadium.m3u8" and data["change"] == "same"
    assert Path(data["file"]).read_text().splitlines()[-1] == "Nina/2.flac"
    assert [(one.path, one.headers["x-api-key"], one.headers["Accept"]) for one in service.got] == [("/setlist/63de4613", KEY, "application/json")] * 2
    assert (config.output_dir(setlists.db) / "Muse - 2007-06-16 - Wembley - Stadium - missing.csv").exists()


def test_a_concert_that_cannot_be_had(run, setlists, service, monkeypatch):
    before = sorted(setlists.root.rglob("*"))
    for wrong in ("https://example.org/setlist/x-63de4613.html", "https://www.setlist.fm/setlist/muse/2007/x-../1.html", "63de4613", "https://setlist.fm.evil.org/setlist/x-63de4613.html"):
        assert run("playlist", "--concert", wrong)[0] == 2, wrong
    assert run("playlist", "x.csv", "--concert", LINK)[0] == run("playlist", "--smart", "--concert", LINK)[0] == 2 and not service.got
    for answer, said in (((403, b""), "does not take the key"), ((404, KEY.encode()), "404"), ((200, b"<html>"), "as it should"), ((302, b""), "302"), ((200, b"[]"), "as it should"),
                         ((200, json.dumps(PLAYED | {"sets": {"set": []}}).encode()), "does not know yet")):
        service.answer = answer
        code, [result], text = run("playlist", "--concert", LINK)
        assert code == 1 and said in result["error"] and KEY not in str(result) + text, answer
    monkeypatch.setattr(others, "SETLISTS", "http://127.0.0.1:9/")
    assert "did not answer" in run("playlist", "--concert", LINK)[1][-1]["error"]
    config.save_user_settings({"setlist_key": ""})
    code, _, err = run("playlist", "--concert", LINK)
    assert code == 2 and "setlist_key" in err and sorted(setlists.root.rglob("*")) == before


# ---- A translation

def test_a_translation(place, service, monkeypatch):
    monkeypatch.setattr(others, "TRANSLATOR", service.url + "/translate")
    others._translated.cache_clear()
    service.answer = lambda request: (200, json.dumps([{"translations": [{"text": one["Text"].upper(), "to": "it"}]} for one in json.loads(request.body)]).encode())
    for missing in ({"translator_key": KEY}, {"translator_key": "", "translate_to": "it"}):
        config.save_user_settings(missing)
        with pytest.raises(ValueError, match="Settings"):
            others.translate(["Hello"])
    assert not service.got
    config.save_user_settings({"translator_key": KEY, "translate_to": "it"})
    before = {path: path.read_bytes() for path in place.tmp.rglob("*") if path.is_file()}
    lines = ["Hello | you", "", "La", " La ", "Bye"]
    assert others.translate(lines) == others.translate(lines) == ["HELLO | YOU", "", "LA", "LA", "BYE"]
    [request] = service.got  # The same words are asked for once.
    assert request.path == "/translate?api-version=3.0&to=it" and request.headers["Ocp-Apim-Subscription-Key"] == KEY and json.loads(request.body) == [{"Text": "Hello | you"}, {"Text": "La"}, {"Text": "Bye"}]
    assert others.translate(["", " "]) == ["", ""] and len(service.got) == 1
    for answer, said in (((401, b""), "key"), ((500, KEY.encode()), "500"), ((200, b"no"), "as it should"), ((200, b"[]"), "as it should"), ((200, b'{"a": 1}'), "as it should")):
        service.answer = answer
        with pytest.raises(config.Failed, match=said) as failed:
            others.translate(["New"])
        assert KEY not in str(failed.value)
    monkeypatch.setattr(others, "TRANSLATOR", "http://127.0.0.1:9/")
    with pytest.raises(config.Failed, match="did not answer"):
        others.translate(["New"])
    with pytest.raises(ValueError, match="too long"):
        others.translate(["a" * 60_000])
    assert before == {path: path.read_bytes() for path in place.tmp.rglob("*") if path.is_file()}  # Never in a file.


# ---- The collection at MusicBrainz

@pytest.fixture
def collections(place, service, monkeypatch):
    """201 albums from MusicBrainz more, one from Bandcamp and one of nobody. MusicBrainz is the stand-in."""
    library = Library(str(place.db), directory=str(place.root))
    for album in library.albums():
        album.mb_albumid = ""
        album.store()
    for at in range(203):
        library.add_album([Item(title="x", album=str(at), mb_albumid=[f"{at:08}{RECORDING[8:]}", "https://a.bandcamp.com/album/b", ""][max(0, at - 200)])])
    from beetsplug.mbcollection import MusicBrainzUserAPI
    monkeypatch.setattr(MusicBrainzUserAPI, "api_root", service.url + "/ws/2")
    monkeypatch.setattr("urllib3.util.retry.Retry.sleep", lambda *_: None)
    config.save_user_settings({"musicbrainz_user": "me", "musicbrainz_token": KEY})

    def answer(request):
        if "Authorization" not in request.headers:
            return 401, b""
        return 200, json.dumps({"collections": [{"id": "E", "entity-type": "event"}, {"id": "C", "entity-type": "release", "release-count": 0}]}).encode()
    service.answer = answer
    return place


def test_the_albums_go_to_the_collection(run, collections, service):
    before = collections.db.read_bytes()
    code, records, text = run("share", "musicbrainz", "--yes")
    assert code == 0 and records[-1]["data"] == {"sent": 201}, text
    sent = [one for one in service.got if one.method == "PUT" and "Authorization" in one.headers]
    ids = [one for request in sent for one in request.path.partition("/ws/2/collection/C/releases/")[2].partition("?")[0].split("%3B")]
    assert len(sent) == 2 and len(set(ids)) == 201 and all(others.UUID.fullmatch(one) for one in ids)
    assert all(one.headers["Authorization"].startswith('Digest username="me"') for one in sent)
    assert all(KEY not in one.path + str(one.headers) for one in service.got) and KEY not in json.dumps(records) + text and collections.db.read_bytes() == before


def test_the_collection_cannot_be_had(run, collections, service):
    assert run("share", "musicbrainz")[0] == 2 and not service.got  # Nobody can answer.
    for answer, said in (((401, b""), "does not take"), ((500, b""), "as it should"), ((200, b"no"), "as it should")):
        service.answer = answer
        code, records, text = run("share", "musicbrainz", "--yes")
        assert code == 1 and said in records[-2]["text"] and records[-1]["data"] == {"sent": 0} and KEY not in json.dumps(records) + text, answer
    service.answer = (200, b'{"collections": []}')
    code, records, _ = run("share", "musicbrainz", "--yes")
    assert code == 1 and "no collection of releases" in records[-1]["error"]
    service.got.clear()
    config.save_user_settings({"musicbrainz_token": ""})
    code, _, err = run("share", "musicbrainz", "--yes")
    assert code == 2 and "musicbrainz_token" in err and not service.got
