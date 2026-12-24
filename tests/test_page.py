"""The page runs the commands and reads their records."""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from beets.library import Item, Library

from tunedex import cli, config, importer, records, ui


@pytest.fixture
def site(tmp_path):
    return ui.Site(tmp_path / "library", [], None)


def instead_of_tunedex(monkeypatch, script: str) -> None:
    monkeypatch.setattr(ui, "TUNEDEX", [sys.executable, "-c", f"import sys, time\nfrom tunedex import records\n{script}"])


def until(state, seconds: float = 10):
    """Wait until `state()` is true, and return how long that took."""
    start = time.monotonic()
    while not state():
        assert time.monotonic() - start < seconds
        time.sleep(0.01)
    return time.monotonic() - start


def test_the_page_follows_an_import(site, tmp_path, monkeypatch):
    go = [tmp_path / name for name in "123"]
    instead_of_tunedex(monkeypatch, f"""
from pathlib import Path
def wait(name):
    while not Path(name).exists():
        time.sleep(0.01)
print("not a record")
with records.recording("import", "--json" in sys.argv):
    for folder, step in (("/è", "lookup"), ("/b", "skip"), ("/c", "gain"), ("/other", "gain")):
        records.progress(step, folder)
    print("text for people")
    wait({str(go[0])!r})
    for folder, step in (("/è", "unchanged"), ("/b", "unchanged"), ("/c", "failed")):
        records.progress(step, folder)
    records.progress("check")
    records.progress("song", "A/1.flac", 1, 3)
    wait({str(go[1])!r})
    records.problem("no cover", "A/B/01 - è.flac")
    raise SystemExit(records.result(0))
""")
    site.run_commands("Import", ["import"], folders=["/è", "/b", "/c", "/d"])

    def steps():
        return {album["folder"]: album["step"] for album in site.job.state()["albums"]}
    until(lambda: steps() == {"/è": "lookup", "/b": "skip", "/c": "gain", "/d": ""})
    go[0].touch()
    assert until(lambda: site.job.state()["done"] == 1) < 2  # SC-008
    assert steps() == {"/è": "unchanged", "/b": "skip", "/c": "failed", "/d": ""}
    state = site.job.state()
    assert (state["after"], state["total"], state["failed"]) == ("check", 3, False)
    go[1].touch()
    site.job.thread.join(10)
    state = site.job.state()
    assert state["albums"] == [] and state["after"] == "" and state["problems"] == {"no cover": [{"path": "A/B/01 - è.flac", "text": ""}]}
    assert state["failed"] and state["unit"] == "song"
    assert state["lines"] == ["text for people"]


@pytest.mark.parametrize(("script", "failed", "reason"), [
    ("with records.recording('check', True): raise SystemExit(records.result(0))", False, ""),
    ("with records.recording('check', True): raise SystemExit(records.result(1, 'the disk is full'))", True, "the disk is full"),
    ("with records.recording('check', True): raise SystemExit(records.result(1, declined=True))", True, ""),
    ("pass", True, "The task ended before it was done"),
    ("import os; os.kill(os.getpid(), 9)", True, "The task ended before it was done"),
    ("print('tunedex: name the library', file=sys.stderr); raise SystemExit(2)", True, "name the library")])
def test_how_a_command_ended(site, monkeypatch, script, failed, reason):
    instead_of_tunedex(monkeypatch, script)
    site.run_commands("check", ["check"])
    site.job.thread.join(10)
    assert (site.job.state()["failed"], site.job.state()["reason"]) == (failed, reason)


def test_a_command_that_was_stopped_is_no_failure(site, monkeypatch):
    # Ends without a result. A shell starts what runs in the background with Ctrl+C ignored: undo that.
    instead_of_tunedex(monkeypatch, "import signal; signal.signal(2, signal.default_int_handler); print('ready', file=sys.stderr); time.sleep(20)")
    site.run_commands("check", ["check"])
    until(lambda: site.job.state()["lines"] == ["ready"])
    site.job.stop()
    until(lambda: not site.job.running, 5)
    state = site.job.state()
    assert not state["failed"] and state["reason"] == "" and state["stopping"]


def test_the_page_runs_the_real_command(site, tmp_path):
    (tmp_path / "library").mkdir()
    (tmp_path / "library" / "1.flac").write_bytes(b"no music")
    site.run_commands("check", ["check", f"--library={tmp_path / 'library'}", "--fast"])
    site.job.thread.join(30)
    state = site.job.state()
    assert state["problems"] == {"unreadable": [{"path": "1.flac", "text": ""}]} and state["failed"] and "Checked 1 track(s)" in "".join(state["lines"])
    assert subprocess.run([*ui.TUNEDEX, "check", f"--library={tmp_path / 'gone'}", "--json"], capture_output=True, check=False).stdout == b""


def test_the_page_has_a_text_for_every_name():
    script = (ui.PAGE / "page.js").read_text()

    def keys(name):
        table = re.search(rf"^const {name} = \{{(.*?)\}};", script, re.MULTILINE | re.DOTALL)[1]
        return {quoted or plain for quoted, plain in re.findall(r"(?:'([^']+)'|(?<![\w'])(\w+)): ?(?=[\['])", table)}
    assert set(records.PROBLEMS) <= keys("PROBLEMS")
    assert keys("ENDS") == set(records.ENDS)
    assert set(records.STEPS) - {"song", "album"} <= keys("STEPS") | keys("ENDS") | keys("AFTER")


# ---- What the page asks of the commands, and what its state says.

@pytest.fixture
def person(tmp_path):
    """The folders of a person, with settings that name them."""
    for name in ("lib", "in/A", "in/B", "more"):
        (tmp_path / name).mkdir(parents=True)
    for name in "AB":
        (tmp_path / "in" / name / "1.flac").touch()
    config.save_user_settings({"library": str(tmp_path / "lib"), "source": str(tmp_path / "in")})
    return tmp_path


@pytest.fixture
def plain(monkeypatch):
    """Runs `tunedex` alone, with the page on this port."""
    def run(port):
        monkeypatch.setattr(ui, "PORT", port)
        monkeypatch.setattr(sys, "argv", ["tunedex"])
        monkeypatch.setattr(sys, "stdin", None)  # As from a menu.
        return cli.main()
    return run


@pytest.mark.parametrize("same", [True, False])
def test_plain_tunedex_when_a_page_runs(person, plain, calls, capsys, same):
    if not same:
        config.save_user_settings({"library": str(person / "more"), "source": str(person / "in")})
    site = opened(person)
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    server.RequestHandlerClass = ui.handler(site, server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        code = plain(server.server_port)
    finally:
        server.shutdown()
        server.server_close()
    out, err = capsys.readouterr()
    url = f"http://127.0.0.1:{server.server_port}/"
    if same:
        assert code == 0 and calls() == [f"browser {url}"] and url in out
    else:  # Its buttons would change the other library.
        assert code == 1 and calls() == [] and str(person / "lib") in err and "--port" in err


def test_plain_tunedex_when_another_program_has_the_port(person, plain, calls, capsys):
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)  # It answers with an error.
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert plain(server.server_port) == 1
    finally:
        server.shutdown()
        server.server_close()
    assert calls() == [] and "Another program" in capsys.readouterr().err


def test_plain_tunedex_without_a_library(plain, calls, capsys):
    assert plain(0) == 2 and "tunedex setup" in capsys.readouterr().err and calls() == []


def test_plain_tunedex_opens_the_page(person, calls):
    script = "import sys; from tunedex import cli, ui; ui.PORT = 0; sys.exit(cli.main())"
    with subprocess.Popen([sys.executable, "-u", "-c", script], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True) as run:
        lines = [run.stdout.readline() for _ in range(3)]
        until(calls)
        run.terminate()
    assert f"Library: {person / 'lib'}\n" == lines[0] and run.returncode == 0
    assert calls() == [f"browser {lines[2].split()[1]}"]


def opened(folder, given=()):
    site = ui.Site(folder / "lib", [folder / "in"], None, given)
    site.library_db.parent.mkdir(parents=True, exist_ok=True)
    return site


def asks(site, path, body=None, **headers):
    """A request to the page: (status, answer, headers)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    server.RequestHandlerClass = ui.handler(site, server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    names = {name.replace("_", "-"): value for name, value in headers.items()} | ({"X-Tunedex": "1"} if body is not None else {})
    request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", None if body is None else json.dumps(body).encode(), names)
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, answer.read().decode(), answer.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(), exc.headers
    finally:
        server.shutdown()
        server.server_close()


def test_small_things_do_not_wait_for_a_long_task(person):
    site = opened(person)
    Library(str(site.library_db), directory=str(site.library)).add_album([Item(title="One", album="Alb", albumartist="-Art", path=b"1.flac")])
    end = threading.Event()
    site.job.start("Import", lambda job: end.wait(60) and None)
    with importer.wait_for_lock(config.organizer_data_dir()):  # As the import holds it.
        start = time.monotonic()
        assert asks(site, "/api/no-hires", {"name": "-Art - Alb", "recorded": True})[0] == 200
        assert asks(site, "/api/hide-folders", {"folders": [str(person / "in/A")], "hide": True})[0] == 200
        assert time.monotonic() - start < 10 and site.job.running
        assert site.state()["noHires"] == ["-Art - Alb"] and [row["name"] for row in site.state()["waiting"]] == ["B"]
        status, answer, _ = asks(site, "/api/no-hires", {"name": "Nobody - x", "recorded": True})
        assert status == 400 and "not an album of the library" in answer
        assert asks(site, "/api/settings", {"keep": "clean"})[0] == 409  # That one waits.
    end.set()
    site.job.thread.join(5)


def test_a_new_search_ends_the_one_before(person, monkeypatch):
    instead_of_tunedex(monkeypatch, """
if "--artist=slow" in sys.argv:
    time.sleep(30)
with records.recording("album matches", True):
    records.data(matches=[{"release": "R"}])
    raise SystemExit(records.result(0))
""")
    site, said = opened(person), []

    def slow():
        try:
            site.matches({"folders": [str(person / "in/A")], "artist": "slow"})
        except ValueError as exc:
            said.append(str(exc))
    first = threading.Thread(target=slow)
    first.start()
    until(lambda: site.search)
    start = time.monotonic()
    assert site.matches({"folders": [str(person / "in/A")], "artist": "Muse"}) == [{"release": "R"}]
    first.join(5)
    assert time.monotonic() - start < 10 and said == ["a newer search took its place"]


def test_keys_do_not_show_among_the_arguments(person, monkeypatch):
    site, seen, start = opened(person), [], ui.start
    monkeypatch.setattr(ui, "start", lambda *command: seen.append(command) or start(*command))
    site.save_settings({"slskd_key": "secret1", "keep": "clean", "genius_token": "secret2"})
    assert config.user_setting("slskd_key") == "secret1" and config.user_setting("genius_token") == "secret2" and "secret" not in str(seen)
    assert "secret" not in json.dumps(site.state())
    with pytest.raises(ValueError, match="keep must be one of"):
        site.save_settings({"keep": "loud", "prefer": "standard"})
    assert config.user_setting("prefer") == "" and len(seen) == 2


def test_settings_are_saved_also_if_the_timer_fails(person, monkeypatch):
    site, call = opened(person), ui.call

    def without_systemd(*command, **options):
        if command[0] == "auto":
            raise ValueError("no systemd here")
        return call(*command, **options)
    monkeypatch.setattr(ui, "call", without_systemd)
    with pytest.raises(ValueError, match="settings are saved.*no systemd"):
        site.save_settings({"keep": "clean", "auto": True})
    assert config.user_setting("keep") == "clean"


def test_settings_of_the_terminal_reach_the_page(person):
    site = opened(person)
    site.state()
    ui.call("config", f"source={person / 'more'}", "keep=clean")
    end = threading.Event()
    site.job.start("Import", lambda job: end.wait(60) and None)
    assert [source["path"] for source in site.state()["sources"]] == [str(person / "in")]  # Not under a task that uses the folders.
    end.set()
    site.job.thread.join(5)
    state = site.state()
    assert [source["path"] for source in state["sources"]] == [str(person / "more")] and state["settings"]["values"]["keep"] == "clean"
    ui.call("config", f"library={person / 'other'}")
    assert site.state()["library"] == str(person / "other") and site.library_db == config.organizer_library_db(person / "other")


def test_a_page_started_with_a_library_keeps_it(person):
    site = opened(person)
    pinned = ui.Site(person / "mine", [person / "in"], None, ("library",))
    form = site.settings()["values"] | {"keep": "radio"}
    form = {name: value for name, value in form.items() if name not in config.SECRETS}
    pinned.save_settings(dict(form))  # The page sends its whole form.
    assert pinned.library == person / "mine" and config.configured_library() == person / "lib"
    ui.call("config", f"library={person / 'other'}", f"source={person / 'more'}")
    assert pinned.state()["library"] == str(person / "mine") and pinned.sources == [person / "more"]
    pinned.save_settings(form | {"library": str(person / "third"), "source": str(person / "more")})  # Now the person changes it here.
    assert pinned.library == person / "third"


def test_ready_folders_and_what_is_asked_for(person, monkeypatch):
    site = opened(person)
    a, b = str(person / "in/A"), str(person / "in/B")
    album, other = "1c9f1380-2516-4fc9-a3e6-f9f61941d090", "2c9f1380-2516-4fc9-a3e6-f9f61941d090"

    def ready():
        return {row["name"]: row["ready"] for row in site.state()["waiting"]}
    assert ready() == {"A": True, "B": True}
    monkeypatch.setattr(ui.discography, "downloads_of", lambda folders, db: {Path(b): "group"})
    assert ready() == {"A": True, "B": True}
    config.save_user_settings({"slskd_key": "k"})
    assert ready() == {"A": True, "B": False}  # slskd has not answered yet.
    for state, done in (("active", False), ("checking", False), ("done", True), ("failed", True)):
        site.known_downloads = {"group": {"state": state}}
        assert ready()["B"] is done
    gate, started = threading.Event(), []

    def run_commands(title, *commands, request=None, folders=None, **_):
        started.append(request)
        site.job.start(title, lambda job: gate.wait(10) and None, request)
    monkeypatch.setattr(site, "run_commands", run_commands)
    site.queue([{"tool": "discography", "artist": album, "albums": [album]}, {"tool": "import", "folders": [a]}, {"tool": "repair", "albums": [other]}])
    assert ready() == {"A": False, "B": True} and site.state()["job"]["asked"] == {album: "searching", other: "queued"}
    assert site.queue([{"tool": "repair", "albums": [album]}, {"tool": "discography", "artist": album, "albums": [other, album]}]) == []
    assert len(started) == 3  # Each album only once, whoever asks.
    for group in (album, other):  # What did not arrive is looked for again, or waits for that.
        monkeypatch.setattr(ui.discography, "downloads_of", lambda folders, db, group=group: {Path(b): group})
        site.known_downloads = {group: {"state": "partial"}}
        assert ready()["B"] is False
    (person / "in/A/2.flac.part").touch()
    gate.set()
    site.job.thread.join(5)
    gate.clear()
    site.job.start(ui.REPAIR, lambda job: gate.wait(10) and None)  # The one that tunedex does by itself.
    assert ready()["B"] is False
    gate.set()
    site.job.thread.join(5)
    assert site.job_state()["asked"] == {} and ready() == {"A": False, "B": True}  # Nobody has it: the person may import what came.


def test_download_all_counts_for_each_song(person, monkeypatch):
    site = opened(person)
    Library(str(site.library_db), directory=str(site.library)).add_album([Item(title="One", album="Alb", albumartist="Art", path=b"1.flac")])
    site.outputs.mkdir(parents=True)
    config.missing_list(site.library_db).write_text('"Track Name","Artist Name(s)","Album Name"\n"Two","Art","Alb"\n"Three","Art","Alb"\n')
    gate = threading.Event()
    monkeypatch.setattr(site, "run_commands", lambda title, *_, request: site.job.start(title, lambda job: gate.wait(10) and None, request))
    site.start_tool({"tool": "download", "songs": []})
    assert site.asked() == {"missing": "searching", "Art / Alb / Two": "searching", "Art / Alb / Three": "searching"}
    site.start_tool({"tool": "download", "songs": ["Art / Alb / Two"]})
    assert len(site.job.asked()) == 1
    site.job.stopping = True  # The one that stops gets nothing more: it can be asked for again.
    assert site.asked() == {}
    gate.set()
    site.job.thread.join(5)


def test_duplicates_with_a_reason_against_them(person):
    site = opened(person)
    library = Library(str(site.library_db), directory=str(site.library))
    for album, titles in (("Whole", "abc"), ("Part", "ab"), ("Small", "c")):
        items = [Item(title=title, album=album, artist="Art", albumartist="Art", track=number, tracktotal=5 if album == "Part" else len(titles),
                      path=os.fsencode(site.library / album / f"{title}.flac")) for number, title in enumerate(titles, 1)]
        for item in items:
            item.filepath.parent.mkdir(exist_ok=True)
            item.filepath.touch()
        library.add_album(items)
    site.start_tool({"tool": "dedupe", "no-fingerprint": True})
    site.job.thread.join(30)
    found = {row["album"]: row for row in site.state()["duplicates"]}
    assert set(found) == {"Part", "Small"} and found["Small"]["reasons"] == [] and "incomplete (2 of 5" in found["Part"]["reasons"][0]
    assert found["Part"]["kept"]["album"] == "Whole" and found["Part"]["songs"][0]["title"] == "a"
    assert "Also incomplete" not in (ui.PAGE / "page.js").read_text()  # They are always in the list.


QUEUE_OF_0_4_0 = [
    {"tool": "import", "folders": ["{A}"], "no-lyrics": True, "title": "A", "art": "/cover?folder=x"},
    {"tool": "discography", "artist": "1c9f1380-2516-4fc9-a3e6-f9f61941d090", "albums": ["1c9f1380-2516-4fc9-a3e6-f9f61941d090"], "title": "x", "art": ""},
    {"tool": "repair", "albums": ["2c9f1380-2516-4fc9-a3e6-f9f61941d090"], "title": "y", "art": ""},
    {"tool": "download", "songs": [], "title": "All missing songs", "art": ""},
    {"tool": "download", "suspects": True, "title": "Copies of all suspect songs", "art": ""}]


def test_the_queue_of_an_earlier_version(person, monkeypatch):
    site, commands, gate = opened(person), [], threading.Event()

    def run_commands(title, *lines, request=None, **_):
        commands.append(lines[0])
        site.job.start(title, lambda job: gate.wait(10) and None, request)
    monkeypatch.setattr(site, "run_commands", run_commands)
    queue = json.loads(json.dumps(QUEUE_OF_0_4_0).replace("{A}", str(person / "in/A")))
    gone = [{"tool": "import", "folders": [str(person / "in/gone")], "title": "Gone", "art": ""}, {"tool": "sing"}]
    path = site.library_db.with_suffix(".queue.json")
    path.write_text(json.dumps([gone[0], *queue, gone[1], "?"]))
    site.keep_queue()
    assert [command[0] for command in commands] == ["import", "discography", "download", "download", "download"]
    stuck = site.job.state()["stuck"]
    assert [{name: value for name, value in request.items() if name != "error"} for request in stuck] == gone
    assert "not a folder of the sources" in stuck[0]["error"] and stuck[1]["error"]
    assert json.loads(path.read_text()) == [*queue, *stuck]  # Tried again at the next start.
    site.job.stop(stuck[1])  # "Remove from queue".
    assert site.job.state()["stuck"] == stuck[:1] and json.loads(path.read_text()) == [*queue, stuck[0]]
    (person / "in/gone").mkdir()
    (person / "in/gone/1.flac").touch()
    assert site.queue([gone[0]]) == [] and site.job.state()["stuck"] == []  # The person starts it again.
    gate.set()
    site.job.stop()


def test_other_sites_cannot_read_the_page(person):
    site = opened(person)
    for name in ("cross-site", "same-site"):
        for path in ("/", "/api/state", "/cover?id=1"):
            assert asks(site, path, Sec_Fetch_Site=name)[0] == 403
        assert asks(site, "/api/no-hires", {"name": "x", "recorded": True}, Sec_Fetch_Site=name)[0] == 403
    for headers in ({}, {"Sec_Fetch_Site": "same-origin"}, {"Sec_Fetch_Site": "none"}):
        assert asks(site, "/api/job", **headers)[0] == 200
    status, html, headers = asks(site, "/")
    policy = dict(part.strip().split(" ", 1) for part in headers["Content-Security-Policy"].split(";"))
    assert policy["default-src"] == "'none'" and policy["script-src"] == policy["style-src"] == "'self'" and policy["frame-ancestors"] == "'none'"
    assert "https://coverartarchive.org" in policy["img-src"] and "unsafe-inline" in policy["style-src-attr"]
    assert status == 200 and not re.search(r"<script(?! src=)|<style| on\w+=", html)
    for path in re.findall(r'(?:src|href)="(/[^"]+)"', html):
        assert asks(site, path)[0] == 200, path


def test_the_first_view_of_a_large_library(person):
    for root in (person / "lib", person / "old"):
        db = config.organizer_library_db(root)
        Library(str(db), directory=str(root))._close()
        with closing(sqlite3.connect(db)) as database:
            database.executemany("INSERT INTO albums (id, albumartist, album, added) VALUES (?, ?, ?, 1)", [
                (number, f"Artist {number % 200}", f"Album {number}") for number in range(1, 1001)])
            database.executemany("INSERT INTO items (album_id, path, title, artist, album, track, tracktotal, length, format, bitdepth, samplerate) "
                                 "VALUES (?, ?, ?, 'x', 'y', ?, 12, 200, 'FLAC', 16, 44100)", [
                                     (album, f"{album}/{track}.flac".encode(), f"Song {track}", track) for album in range(1, 1001) for track in range(1, 13)])
            database.commit()
    start = time.monotonic()
    state = ui.Site(person / "lib", [person / "in"], person / "old").state()
    assert len(state["albums"]) == len(state["left"]) == 1000 and len(state["albums"][0]["songs"]) == 12
    assert time.monotonic() - start < 2


@pytest.mark.parametrize("deaf", ["tunedex", "a program of it"])
def test_a_task_that_hangs_can_be_stopped_at_once(person, monkeypatch, deaf):
    """The first Stop is a Ctrl+C. The second one ends what does not listen to that, and the queue goes on."""
    monkeypatch.setattr(ui, "PATIENCE", 0.5)
    instead_of_tunedex(monkeypatch, """
import signal, subprocess
if sys.argv[1] == "import":
    if %r:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    else:  # It keeps the output open after tunedex has ended.
        subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); print('deaf', file=__import__('sys').stderr, flush=True); time.sleep(60)"])
    print("deaf", file=sys.stderr, flush=True)
    time.sleep(60)
with records.recording("download", True):
    raise SystemExit(records.result(0))
""" % (deaf == "tunedex"))
    site = opened(person)
    site.job.stop_now()  # Nothing runs.
    site.run_commands("Import", ["import"], request={"tool": "import"})
    until(lambda: "".join(site.job.lines).count("deaf") == (1 if deaf == "tunedex" else 2))
    site.job.stop_now()  # Not before a first Stop.
    time.sleep(1)
    assert site.job.running and not site.job.stopping
    assert asks(site, "/api/stop", {})[0] == 200
    site.run_commands("Download", ["download"], request={"tool": "download", "songs": ["a"]})
    time.sleep(1)
    assert site.job.running and site.job.stopping
    assert asks(site, "/api/stop", {"now": True})[0] == 200
    site.job.thread.join(10)
    assert not site.job.running and not site.job.failed and site.job.title == "Download"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
@pytest.mark.parametrize("seconds", [1, 10, 100])
def test_the_spectrum_of_a_short_song(person, seconds):
    song = person / "lib/1.flac"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"anoisesrc=d={seconds}:r=44100", str(song)], check=True)
    site = opened(person)
    site.verdicts_record.write_text(json.dumps({str(path): {"stamp": "s", "notes": [], "ok": False, "limit": 0} for path in (song, person / "lib/gone.flac")}))
    assert site.spectrogram(str(song)).startswith(b"\x89PNG") and site.spectrogram(str(person / "lib/gone.flac")) is None
