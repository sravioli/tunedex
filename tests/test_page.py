"""The page runs the commands and reads their records."""

import http.client
import inspect
import io
import json
import os
import pickle
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import tracemalloc
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from beets.library import Item, Library
from mutagen.flac import FLAC, Picture
from PIL import Image
from test_config import as_words, wrong_values
from test_groovedex import flac, noise
from test_setup import KEY, slskd  # noqa: F401 (a fixture)

from groovedex import auto, check, cli, config, discography, discover, importer, playlist, records, replaced, setup, ui
from groovedex.fields import open_library


@pytest.fixture
def site(tmp_path):
    return ui.Site(tmp_path / "library", [], None)


def instead_of_groovedex(monkeypatch, script: str) -> None:
    monkeypatch.setattr(ui, "GROOVEDEX", [sys.executable, "-c", f"import sys, time\nfrom groovedex import records\n{script}"])


def until(state, seconds: float = 10):
    """Wait until `state()` is true, and return how long that took."""
    start = time.monotonic()
    while not state():
        assert time.monotonic() - start < seconds
        time.sleep(0.01)
    return time.monotonic() - start


def test_the_page_follows_an_import(site, tmp_path, monkeypatch):
    go = [tmp_path / name for name in "123"]
    instead_of_groovedex(monkeypatch, f"""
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
    ("print('groovedex: name the library', file=sys.stderr); raise SystemExit(2)", True, "name the library")])
def test_how_a_command_ended(site, monkeypatch, script, failed, reason):
    instead_of_groovedex(monkeypatch, script)
    site.run_commands("check", ["check"])
    site.job.thread.join(10)
    assert (site.job.state()["failed"], site.job.state()["reason"]) == (failed, reason)


def test_a_command_that_was_stopped_is_no_failure(site, monkeypatch):
    # Ends without a result. A shell starts what runs in the background with Ctrl+C ignored: undo that.
    instead_of_groovedex(monkeypatch, "import signal; signal.signal(2, signal.default_int_handler); print('ready', file=sys.stderr); time.sleep(20)")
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
    assert subprocess.run([*ui.GROOVEDEX, "check", f"--library={tmp_path / 'gone'}", "--json"], capture_output=True, check=False).stdout == b""


def test_a_note_is_shown_though_the_task_worked(site, monkeypatch):
    instead_of_groovedex(monkeypatch, """
with records.recording("import", "--json" in sys.argv):
    records.note("rule", "The playlist Mine stays as it is.")
    raise SystemExit(records.result(0))
""")
    site.run_commands("Import", ["import"])
    site.job.thread.join(10)
    state = site.job.state()
    assert state["problems"] == {"rule": [{"path": None, "text": "The playlist Mine stays as it is."}]} and not state["failed"]


def test_the_page_has_a_text_for_every_name():
    script = (ui.PAGE / "page.js").read_text()

    def keys(name):
        table = re.search(rf"^const {name} = \{{(.*?)\}};", script, re.MULTILINE | re.DOTALL)[1]
        return {quoted or plain for quoted, plain in re.findall(r"(?:'([^']+)'|(?<![\w'])(\w+)): ?(?=[\['])", table)}
    assert {*records.PROBLEMS, *records.NOTES} <= keys("PROBLEMS")
    assert {check.FOREIGN, check.LEFT} <= keys("WARNINGS")
    assert keys("ENDS") == set(records.ENDS)
    assert set(records.STEPS) - {"song", "album", "artist"} <= keys("STEPS") | keys("ENDS") | keys("AFTER")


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
    """Runs `groovedex` alone, with the page on this port."""
    def run(port):
        monkeypatch.setattr(ui, "PORT", port)
        monkeypatch.setattr(sys, "argv", ["groovedex"])
        monkeypatch.setattr(sys, "stdin", None)  # As from a menu.
        return cli.main()
    return run


@pytest.mark.parametrize("same", [True, False])
def test_plain_groovedex_when_a_page_runs(person, plain, calls, capsys, same):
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


def test_plain_groovedex_when_another_program_has_the_port(person, plain, calls, capsys):
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)  # It answers with an error.
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert plain(server.server_port) == 1
    finally:
        server.shutdown()
        server.server_close()
    assert calls() == [] and "Another program" in capsys.readouterr().err


@pytest.mark.parametrize("words", [[], ["ui", "--port=0"]])
def test_groovedex_without_a_library_opens_the_setup(words, calls):
    script = f"import sys; from groovedex import cli, ui; ui.PORT = 0; sys.argv = ['groovedex', *{words}]; sys.exit(cli.main())"
    with subprocess.Popen([sys.executable, "-u", "-c", script], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True) as run:
        lines = [run.stdout.readline() for _ in range(3)]
        until(calls)
        url = lines[2].split()[1]
        with urllib.request.urlopen(f"{url}api/state") as answer:
            state = json.load(answer)
        run.terminate()
    assert "set it on the page" in lines[0] and run.returncode == 0 and calls()[0] == f"browser {url}"
    assert state["library"] == "" and state["setup"] and not config.CONFIG_PATH.exists()


def test_folders_without_a_library(tmp_path, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(ui, "run", lambda library, *_: opened.append(library) or 0)
    for words, code in ((["--source", str(tmp_path)], 2), (["--old", str(tmp_path)], 2), (["--library", str(tmp_path / "lib")], 0)):
        monkeypatch.setattr(sys, "argv", ["groovedex", "ui", *words])
        assert cli.main() == code and ("--library" in capsys.readouterr().err) == bool(code)
    assert opened == [tmp_path / "lib"]


@pytest.mark.parametrize("text", ["library = [", "library = 3", "source = 5"])
def test_settings_that_cannot_be_read(plain, calls, capsys, text):
    config.CONFIG_PATH.parent.mkdir(parents=True)
    config.CONFIG_PATH.write_text(text)
    assert plain(0) == 2 and str(config.CONFIG_PATH) in capsys.readouterr().err and calls() == []


def test_a_second_start_without_a_library(tmp_path, plain, calls, capsys):
    with served(ui.Site(None, [], None)) as ask:
        assert plain(ask.port) == 0 and calls() == [f"browser http://127.0.0.1:{ask.port}/"]
        with pytest.raises(config.Failed, match="without a library"):
            ui.run(tmp_path / "lib", [], None, ask.port, True, ("library",))
    with served(ui.Site(tmp_path / "lib", [], None, ("library",))) as ask:
        assert plain(ask.port) == 1 and str(tmp_path / "lib") in capsys.readouterr().err
    assert len(calls()) == 1


def test_plain_groovedex_opens_the_page(person, calls):
    script = "import sys; from groovedex import cli, ui; ui.PORT = 0; sys.exit(cli.main())"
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


@contextmanager
def served(site):
    """The page of `site`. Gives what asks it: (status, answer, headers)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    server.RequestHandlerClass = ui.handler(site, server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(path, body=None, **headers):
        names = {name.replace("_", "-"): value for name, value in headers.items()} | ({"X-Groovedex": "1"} if body is not None else {})
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", None if body is None else json.dumps(body).encode(), names)
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return answer.status, answer.read().decode(errors="replace"), answer.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode(), exc.headers
    ask.port = server.server_port
    try:
        yield ask
    finally:
        server.shutdown()
        server.server_close()


def asks(site, path, body=None, **headers):
    with served(site) as ask:
        return ask(path, body, **headers)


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
    instead_of_groovedex(monkeypatch, """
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
    assert site.matches({"folders": [str(person / "in/A")], "artist": "Muse"}) == {"matches": [{"release": "R"}], "unanswered": [], "song_list": ""}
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
    site.job.start(ui.REPAIR, lambda job: gate.wait(10) and None)  # The one that groovedex does by itself.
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


def test_the_results_stay_for_their_pages(person):
    site = opened(person)
    library = Library(str(site.library_db), directory=str(site.library))
    for album, titles in (("Whole", "abc"), ("Part", "ab")):
        items = [Item(title=title, album=album, artist="Art", albumartist="Art", track=number, path=os.fsencode(site.library / album / f"{title}.flac"))
                 for number, title in enumerate(titles, 1)]
        for item in items:
            item.filepath.parent.mkdir(exist_ok=True)
            item.filepath.touch()
        library.add_album(items)
    assert site.state()["results"] == {}
    site.start_tool({"tool": "check", "fast": True})
    site.job.thread.join(30)
    found = site.state()["results"]["check"]  # Empty files are a problem: the command ends with 1, and its warnings are there.
    assert "unreadable" in site.job.state()["problems"] and found["checked"] == 5 and found["when"] > 0
    assert [warning["text"] for warning in found["warnings"] if "sharing" in warning["kind"]] == ["Art - Part: all its tracks are also in Art - Whole, `groovedex dedupe` can remove it"]
    (person / "other").mkdir()
    site.start_tool({"tool": "diff", "other": str(person / "other")})
    site.job.thread.join(30)
    results = site.state()["results"]
    assert results["check"] == found and results["diff"]["other"] == str(person / "other") and results["diff"]["only_second"] == []
    keep = site.keep_result("check")
    for outcome in ("failed", "stopped"):  # Not complete.
        keep({"outcome": outcome, "data": {"checked": 0, "warnings": []}})
    assert site.state()["results"]["check"] == found


def test_a_changed_sound_that_is_fine(person, monkeypatch):
    site, asked = opened(person), []
    monkeypatch.setattr(ui, "call", lambda *words: asked.append(words))
    kinds = [{"kind": check.FOREIGN, "path": "Art/1.flac", "text": ""}, {"kind": check.FOREIGN, "path": "Art/2.flac", "text": ""}, {"kind": check.LEFT, "path": "Art/1.flac", "text": ""}]
    site.keep_result("check")({"outcome": "ok", "data": {"checked": 2, "warnings": kinds}})
    with served(site) as ask:
        assert ask("/api/ok", {"path": str(site.library / "Art/1.flac"), "ok": True})[0] == 200
    assert asked == [("check", site.named, f"--fine={site.library / 'Art/1.flac'}")] and site.state()["results"]["check"]["warnings"] == kinds[1:]


def test_damaged_folders(person, monkeypatch):
    site, asked = opened(person), []
    far = person / "far"
    far.mkdir()
    (far / "1.flac").touch()
    importer.find_damage([person / "in/A", far], site.library_db, keep=True)  # Empty files.
    rows = {row["name"]: row["damaged"] for row in site.state()["waiting"]}
    assert rows == {"A": ["1.flac"], "B": [], "far": ["1.flac"]} and site.waiting_folder(str(far)) == far
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **_: asked.extend(commands))
    site.start_import({"folders": [str(person / "in/A")], "damaged": True})
    site.start_tool({"tool": "clean", "dry-run": True})
    site.start_tool({"tool": "clean"})
    assert "--damaged" in asked[0] and [command[2:] for command in asked[1:]] == [["--clean", "--dry-run"], ["--clean", "--yes"]]


def test_a_failed_search_does_not_say_that_there_are_no_duplicates(person, monkeypatch):
    site, kept = opened(person), []
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, found: kept.append(found))
    site.start_tool({"tool": "dedupe"})
    kept[0]({"outcome": "failed", "data": {"albums": []}})
    assert site.duplicates is None
    kept[0]({"outcome": "ok", "data": {"albums": []}})
    assert site.duplicates == []


def test_the_imports_of_the_page_are_in_the_list(person):
    site = opened(person)
    auto.record_run(site.library_db, ["Old by Art"], [], False)
    data = {"added": [{"artist": "Art", "album": "New", "folder": "/lib/Art/New"}, {"artist": "Art", "album": "", "folder": "/lib/Art"}], "videos": ["/in/a.mp4"], "dry_run": False,
            "skipped": [{"folder": "/in/B", "reason": "no sure match"}, {"folder": "/in/C", "reason": "downloading"}]}
    empty = {"added": [], "videos": [], "skipped": [], "dry_run": False}
    for outcome, one in (("problems", data), ("ok", data | {"dry_run": True}), ("stopped", empty)):  # The last two did nothing.
        site.keep_import({"outcome": outcome, "data": one})
    new, old = site.state()["imports"]
    assert (new["added"], new["waiting"], new["videos"], new["failed"], new["here"]) == (["A song", "New by Art"], ["/in/B"], 1, True, True)
    assert old["added"] == ["Old by Art"] and "here" not in old and len(auto.read_runs(site.library_db)) == 1


def test_an_import_of_the_page_is_recorded(person):
    site = opened(person)
    site.start_import({"folders": [str(person / "in/A")]})
    site.job.thread.join(30)
    run, = site.state()["imports"]
    assert run["added"] == [] and run["here"] and run["when"] > 0  # Its files are empty.


def test_songs_of_a_listenbrainz_playlist_can_be_downloaded(person, monkeypatch):
    site, ran = opened(person), []
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **more: ran.append(commands[0]))
    monkeypatch.setattr(site, "items", lambda: [Item(title="x", artist="x")])
    monkeypatch.setattr(discography.Library, "items", lambda self: [Item(title="x", artist="x")])
    song = playlist.Wanted("Yonkers", ["Tyler, The Creator", "Guest"], "Goblin", 249.0, "")
    data = {"playlists": [{"name": "Weekly Jams", "file": None, "missing": [playlist.song_data(song)], "found": []}]}
    site.keep_result("listenbrainz")({"outcome": "ok", "data": data})
    shown, = site.state()["results"]["listenbrainz"]["playlists"][0]["missing"]
    assert shown["search"].startswith("https://")
    site.start_tool({"tool": "download", "playlist": True, "songs": [shown["id"]]})
    path = config.playlist_songs(site.library_db)
    assert ran == [["download", site.named, f"--from={path}", f"--only={shown['id']}"]]
    assert [one.artists for one in playlist.read_exportify(path)] == [["Tyler, The Creator", "Guest"]]


def test_an_import_by_path(person, monkeypatch):
    site, ran = opened(person), []
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **more: ran.append((commands, more)))
    for path, error in (("else", "no such folder"), (str(person / "gone"), "no such folder"), (str(person / "more"), "no music"), (str(person / "lib"), "non-overlapping")):
        with pytest.raises(ValueError, match=error):
            site.start_tool({"tool": "import", "path": path})
    for name in ("One", "Two"):
        (person / "more" / name).mkdir()
        (person / "more" / name / "1.flac").touch()
    site.start_tool({"tool": "import", "path": f" {person / 'more'} ", "notify": True, "lyrics-jobs": "2"})
    (commands, more), = ran
    assert commands == (["import", str(person / "more"), site.named, "--notify", "--auto", "--jobs=2"],)
    # The queue and the progress know the albums, and it can start again from the queue.
    assert more["folders"] == more["request"]["folders"] == [str(person / "more" / name) for name in ("One", "Two")]
    site.start_tool(more["request"])
    assert ran[1][0] == commands


def test_imported_folders_are_listed(person):
    site = opened(person)
    with served(site) as ask:
        assert json.loads(ask("/api/imported")[1]) == []  # Both wait.
        site.library_db.with_suffix(".state.pickle").write_bytes(pickle.dumps({"taghistory": {(os.fsencode(person / "in/A"),)}}))
        assert json.loads(ask("/api/imported")[1]) == [str(person / "in/A")]
        discography.set_hidden(site.library_db, {str(person / "in/A")}, True)
        assert json.loads(ask("/api/imported")[1]) == []


def test_hidden_downloads_are_listed(person, monkeypatch):
    site, group, other = opened(person), "1c9f1380-2516-4fc9-a3e6-f9f61941d090", "2c9f1380-2516-4fc9-a3e6-f9f61941d090"
    monkeypatch.setattr(site, "items", list)
    monkeypatch.setattr(discography, "songs_known", lambda *_: {"Art / Alb / Lost": playlist.Wanted("Lost", ["Art"], "Alb", 1.0, ""), "Art / Alb / Seen": playlist.Wanted("Seen", ["Art"], "Alb", 1.0, "")})
    assert site.state()["hiddenDownloads"] == []
    attempt = {"title": "Whole", "artist": "Bob", "live": False, "better": None, "repairs": 1, "repaired": 0, "asked": 0, "batches": [], "songs": {"a.flac": [1, 1, "One", 60]}}
    config_path = discography.record_path(site.library_db)
    config_path.write_text(json.dumps({group: [attempt], other: [attempt | {"settled": True}]}))
    discography.set_hidden(site.library_db, {"Art / Alb / Lost", "Art / Alb / In the library now", group, other, "/in/folder"}, True)
    assert site.state()["hiddenDownloads"] == [{"id": "Art / Alb / Lost", "title": "Lost", "artist": "Art"}, {"id": group, "title": "Whole", "artist": "Bob"}]


def test_a_backup_from_elsewhere(person, monkeypatch):
    site, ran = opened(person), []
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **more: ran.append(commands[0]))
    with pytest.raises(ValueError, match="no such file"):
        site.start_tool({"tool": "backup", "path": str(person)})
    (person / "b.zip").touch()
    site.start_tool({"tool": "backup", "path": str(person / "b.zip")})
    assert ran == [["backup", site.named, f"--restore={person / 'b.zip'}"]]


def test_a_checked_playlist_gets_another_name(person, monkeypatch):
    site, ran = opened(person), []
    library = Library(str(site.library_db), directory=str(site.library))
    library.add_album([Item(title="One", artist="Art", albumartist="Art", album="Alb", length=1, path=os.fsencode(site.library / "1.flac"))])
    csv = '"Track Name","Artist Name(s)","Album Name","Duration (ms)"\n"One","Art","Alb","1000"\n'
    assert site.check_playlist({"filename": "Mine.csv", "content": csv})["name"] == "Mine"
    (site.library / "Mine too.m3u8").write_text("#EXTM3U\n")
    found = site.check_playlist({"name": "Mine too"})
    assert (found["name"], found["change"], site.check_playlist({})["name"]) == ("Mine too", "updated", "Mine too")
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **more: ran.append(commands[0]))
    site.start_tool({"tool": "playlist", "checked": True, "yes": True})
    assert ran[0][-2:] == ["--yes", "--name=Mine too"]
    with pytest.raises(ValueError, match="cannot contain"):
        site.check_playlist({"name": "../x"})
    assert site.check_playlist({"name": ""})["name"] == "Mine"


def test_the_state_says_what_is_not_there(person):
    site = opened(person)
    site.old = person / "old"
    state = site.state()
    assert (state["found"], state["looked"], state["oldKnown"], state["left"]) == (True, False, False, [])
    config.missing_list(site.library_db).parent.mkdir(parents=True, exist_ok=True)
    config.missing_list(site.library_db).touch()
    Library(str(config.organizer_library_db(site.old)), directory=str(site.old))
    (person / "lib").rmdir()
    state = site.state()
    assert (state["found"], state["looked"], state["oldKnown"]) == (False, True, True)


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
        for path in ("/", "/api/state", "/cover?id=1", "/api/album?id=1", "/api/search?q=x", "/api/stats"):
            assert asks(site, path, Sec_Fetch_Site=name)[0] == 403
        assert asks(site, "/api/no-hires", {"name": "x", "recorded": True}, Sec_Fetch_Site=name)[0] == 403
    for headers in ({}, {"Sec_Fetch_Site": "same-origin"}, {"Sec_Fetch_Site": "none"}):
        assert asks(site, "/api/job", **headers)[0] == 200
    status, html, headers = asks(site, "/")
    policy = dict(part.strip().split(" ", 1) for part in headers["Content-Security-Policy"].split(";"))
    assert policy["default-src"] == "'none'" and policy["script-src"] == policy["style-src"] == "'self'" and policy["frame-ancestors"] == "'none'"
    assert "https://coverartarchive.org" in policy["img-src"].split() and "unsafe-inline" in policy["style-src-attr"]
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


def test_what_the_page_asks_about_the_library(person):
    site = opened(person)
    with served(site) as ask:
        assert json.loads(ask("/api/search?q=x")[1]) == {"songs": [], "albums": []} and ask("/api/album?id=1")[0] == 404  # Nothing was imported yet.
        song = Item(title="Uno", album="Showbiz", albumartist="Muse", year=1999, path=os.fsencode(person / "lib/1.flac"))
        song.update({"producers": ['John "Mutt" Lange'], "artist_country": "GB"})
        album = open_library(person / "lib", site.library_db).add_album([song])
        album.albumtypes = ["album", "live"]
        album.store()
        for text in ('producers:"John \\"Mutt\\" Lange"', "year:1990..1999", ""):
            assert json.loads(ask(f"/api/search?q={urllib.parse.quote(text)}")[1]) == {"songs": [song.id], "albums": [album.id]}, text
        for name in ("search", "stats"):
            wrong = json.loads(ask(f"/api/{name}?q=yera:1999")[1])
            assert wrong["meant"] == "year" and "yera" in wrong["error"]
        assert json.loads(ask("/api/stats?q=year:1999")[1])["by"]["country"] == {"GB": 1}
        found = json.loads(ask(f"/api/album?id={album.id}")[1])
        assert found["album"]["credits"][0]["people"][0]["name"] == 'John "Mutt" Lange' and found["songs"][0]["id"] == song.id
        for number in ("2", "x", "", "9" * 30):
            assert ask(f"/api/album?id={number}")[0] == 404
    [shown] = site.state()["albums"]
    assert (shown["types"], shown["country"]) == (["album", "live"], "GB")


def test_a_search_in_a_large_library(person):  # SC-002
    db = config.organizer_library_db(person / "lib")
    Library(str(db), directory=str(person / "lib"))._close()
    with closing(sqlite3.connect(db)) as database:
        database.executemany("INSERT INTO albums (id, albumartist, album) VALUES (?, 'x', ?)", [(album, f"Album {album}") for album in range(1, 1001)])
        database.executemany("INSERT INTO items (id, album_id, path, title, year) VALUES (?, ?, ?, 'Song', ?)", [
            (number, number // 10 + 1, f"{number}.flac".encode(), 1950 + number % 70) for number in range(1, 10_000)])
        database.executemany("INSERT INTO item_attributes (entity_id, key, value) VALUES (?, ?, ?)", [
            (number, key, value) for number in range(1, 10_000) for key, value in (("producers", f"Person {number % 100}"), ("artist_country", "GB"))])
        database.commit()
    site = opened(person)

    def seconds(work, *arguments):
        start = time.process_time()  # Not the clock: other tests run at the same time.
        work(*arguments)
        return time.process_time() - start
    limit = 3 if os.environ.get("CI") else 1  # The computers of GitHub are three times slower, and beets makes an object of each song.
    for text in ('producers:"Person 7"', "year:1990..1999"):
        assert min(seconds(site.found, text, lambda songs: [song.id for song in songs]) for _ in range(3)) < limit, text
    assert min(seconds(opened(person).state) for _ in range(3)) < 2
    assert {album["country"] for album in site.state()["albums"]} == {"GB"}


@pytest.mark.parametrize("deaf", ["groovedex", "a program of it"])
def test_a_task_that_hangs_can_be_stopped_at_once(person, monkeypatch, deaf):
    """The first Stop is a Ctrl+C. The second one ends what does not listen to that, and the queue goes on."""
    monkeypatch.setattr(ui, "PATIENCE", 0.5)
    instead_of_groovedex(monkeypatch, """
import signal, subprocess
if sys.argv[1] == "import":
    if %r:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    else:  # It keeps the output open after groovedex has ended.
        subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); print('deaf', file=__import__('sys').stderr, flush=True); time.sleep(60)"])
    print("deaf", file=sys.stderr, flush=True)
    time.sleep(60)
with records.recording("download", True):
    raise SystemExit(records.result(0))
""" % (deaf == "groovedex"))
    site = opened(person)
    site.job.stop_now()  # Nothing runs.
    site.run_commands("Import", ["import"], request={"tool": "import"})
    until(lambda: "".join(site.job.lines).count("deaf") == (1 if deaf == "groovedex" else 2))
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


# ---- Without a library: the setup

MINE = '# mine\nkeep = "clean"  # for the car\n'


@pytest.fixture
def new(tmp_path):
    """The page of a person who has no library yet, but some settings."""
    (tmp_path / "in/Muse").mkdir(parents=True)
    config.CONFIG_PATH.parent.mkdir(parents=True)
    config.CONFIG_PATH.write_text(MINE)
    return ui.Site(None, [], None)


def test_without_a_library_only_the_setup_answers(new, tmp_path):
    config.CONFIG_PATH.write_text(f'{MINE}source = "{tmp_path}/in"\nslskd_key = "a-secret-key"\n')
    before = config.CONFIG_PATH.read_bytes()
    ours = {"/api/state", "/api/settings", "/api/slskd"}
    paths = set(re.findall(r'"(/[\w/-]+)"', inspect.getsource(ui.handler)))
    assert paths > {"/api/run", "/api/queue", "/api/job", "/api/trash", "/cover", "/file"}
    with served(new) as ask:
        start = time.monotonic()
        status, text, _ = ask("/api/state")
        assert time.monotonic() - start < 1  # SC-005
        state = json.loads(text)
        assert status == 200 and state["library"] == "" and set(state["setup"]) == {"timer"} and "programs" in state
        assert state["sources"] == state["albums"] == state["waiting"] == [] and not state["job"]["running"]
        assert state["settings"]["values"]["source"] == f"{tmp_path}/in" and state["settings"]["values"]["slskd_key"] is True and "a-secret" not in text
        for path in paths - ours:
            for body in (None, {"folder": "x", "name": "x"}):
                status, text, _ = ask(path, body)
                assert status == 409 and "library" in json.loads(text)["error"], path
        for path in ours:
            assert ask(path, {}, Sec_Fetch_Site="cross-site")[0] == 403, path
        for path in ui.PAGE_FILES:
            assert ask(path)[0] == 200
    assert config.CONFIG_PATH.read_bytes() == before and not new.job.running
    assert "setup" not in ui.Site(tmp_path / "lib", [], None).state()


def test_a_refused_setup_changes_nothing(new, tmp_path):
    right = {"library": f"{tmp_path}/lib", "source": f"{tmp_path}/in", "slskd_url": ""}
    with served(new) as ask:
        for text in (MINE, None):
            config.CONFIG_PATH.write_text(text) if text else config.CONFIG_PATH.unlink()
            for wrong in wrong_values(tmp_path) if text else wrong_values(tmp_path)[:1]:
                status, answer, _ = ask("/api/settings", right | wrong | {"auto": False})
                with pytest.raises(ValueError) as said:
                    ui.call("config", *as_words(right | wrong))
                assert status == 400 and json.loads(answer)["error"] == str(said.value), wrong
                assert (config.CONFIG_PATH.read_text() if config.CONFIG_PATH.exists() else None) == text
    assert new.library is None and "setup" in new.state()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_from_the_setup_to_an_import(new, tmp_path):
    flac(tmp_path / "in/Muse/1.flac", 44100, title="Uno", artist="Muse", albumartist="Muse", album="Showbiz", track=1)
    with served(new) as ask:
        # Two windows: the last one counts. The library folder is not there yet.
        for library in ("first", "lib"):
            assert ask("/api/settings", {"library": f"{tmp_path}/{library}", "source": f"{tmp_path}/in", "slskd_url": "", "auto": False})[0] == 200
        state = json.loads(ask("/api/state")[1])
        assert state["library"] == f"{tmp_path}/lib" and "setup" not in state and [folder["album"] for folder in state["waiting"]] == ["Showbiz"]
        assert config.CONFIG_PATH.read_text().startswith(MINE)
        assert new.job.queue_file == ui.inbox.queue_path(config.organizer_library_db(tmp_path / "lib"))
        assert ask("/api/run", {"tool": "import", "folders": [f"{tmp_path}/in/Muse"], "as-is": True, "no-lyrics": True, "no-check": True})[0] == 200
        new.job.thread.join(60)
        assert [album["album"] for album in json.loads(ask("/api/state")[1])["albums"]] == ["Showbiz"], new.job.lines


def test_a_library_from_the_terminal_ends_the_setup(new, tmp_path, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(ui, "REPAIR_CHECK", 0.01)
    monkeypatch.setattr(discography, "read_record", lambda library_db: seen.append(library_db) or {})
    threading.Thread(target=new.watch_downloads, daemon=True).start()
    assert "setup" in new.state()
    time.sleep(0.1)
    assert seen == [] and capsys.readouterr().err == ""
    ui.call("config", f"library={tmp_path / 'lib'}")
    state = new.state()
    assert state["library"] == str(tmp_path / "lib") and "setup" not in state and new.job.queue_file
    until(lambda: new.library_db in seen)


@pytest.mark.parametrize("library", [None, "lib"])
def test_the_check_of_slskd(new, tmp_path, slskd, library):  # noqa: F811
    site = ui.Site(tmp_path / library, [], None) if library else new
    with served(site) as ask:
        def problem(url, key):
            before = config.CONFIG_PATH.read_bytes()
            status, text, _ = ask("/api/slskd", {"url": url, "key": key})
            assert KEY not in text and config.CONFIG_PATH.read_bytes() == before
            return status, next(iter(json.loads(text).values()))
        assert problem(slskd, KEY) == (200, "")
        assert "refused the API key" in problem(slskd, KEY + "2")[1]
        assert problem(slskd, "")[1] != ""  # None is saved.
        status, text = problem("localhost:5030", KEY)
        assert status == 400 and "such as http" in text
        # The saved key counts if none is typed, but not the saved address: the empty field is what would be saved.
        config.save_user_settings({"slskd_key": KEY, "slskd_url": slskd})
        assert problem(slskd, "") == (200, "")
        ui.soulseek.DEFAULT_URL, usual = "http://127.0.0.1:9", ui.soulseek.DEFAULT_URL
        try:
            assert "does not answer at http://127.0.0.1:9" in problem("", "")[1]
        finally:
            ui.soulseek.DEFAULT_URL = usual
    records.secrets.clear()


def test_the_setup_is_saved_without_slskd_and_programs(new, tmp_path, monkeypatch):
    which = shutil.which
    monkeypatch.setattr(setup.shutil, "which", lambda name: None if name in ("fpcalc", "systemctl") else which(name) or name)
    state = new.state()
    assert [program["name"] for program in state["programs"]] == ["fpcalc (Chromaprint)"] and "sound" in state["programs"][0]["without"] and not state["setup"]["timer"]
    monkeypatch.setattr(setup.shutil, "which", lambda name: which(name) or name)
    assert (new.state()["programs"], new.state()["setup"]) == ([], {"timer": True})
    monkeypatch.setattr(setup.shutil, "which", lambda name: None)
    assert len(new.state()["programs"]) == len(setup.HELPERS)
    new.save_settings({"library": f"{tmp_path}/lib", "source": "", "slskd_url": "http://127.0.0.1:9", "slskd_key": KEY, "auto": False})
    assert new.library == tmp_path / "lib" and config.user_setting("slskd_key") == KEY
    records.secrets.clear()


def test_the_automatic_import_of_the_setup(new, tmp_path, monkeypatch):
    form = {"library": f"{tmp_path}/lib", "source": "", "slskd_url": "", "auto": True}
    with pytest.raises(ValueError, match="needs a source folder"):
        new.save_settings(dict(form))
    assert config.CONFIG_PATH.read_text() == MINE and new.library is None and not auto.is_on()
    call = ui.call

    def without_systemd(*command, **options):
        if command[0] == "auto":
            raise ValueError("no systemd here")
        return call(*command, **options)
    monkeypatch.setattr(ui, "call", without_systemd)
    with pytest.raises(ValueError, match="settings are saved, but not the automatic import: no systemd"):
        new.save_settings(form | {"source": f"{tmp_path}/in"})
    assert new.library == tmp_path / "lib" and "setup" not in new.state() and not auto.is_on()


def test_the_cover_of_a_folder_is_not_a_spectrogram(tmp_path, monkeypatch):
    def picture(size, color):
        Image.new("RGB", size, color).save(data := io.BytesIO(), "PNG")
        return data.getvalue()

    def color():
        with Image.open(io.BytesIO(site.folder_cover(str(folder)))) as image:
            return "red" if image.getpixel((5, 5))[0] > 200 else "blue"
    folder = tmp_path / "in" / "Album"
    (folder / "CD1").mkdir(parents=True)
    song, group = folder / "CD1" / "01 One.flac", "11111111-1111-1111-1111-111111111111"
    flac(song, 44100)
    site = ui.Site(tmp_path / "library", [tmp_path / "in"], None)
    (folder / "01 One.flac.spectrum.png").write_bytes(picture((1498, 728), "blue"))
    assert site.folder_cover(str(folder)) is None
    (folder / "scan.png").write_bytes(picture((500, 500), "blue"))
    assert color() == "blue"
    monkeypatch.setattr(ui.discography, "downloads_of", lambda folders, db: {folder: group})
    assert site.folder_cover(str(folder)) == f"https://coverartarchive.org/release-group/{group}/front-250"  # As in the list of downloads.
    with served(site) as ask:
        page = http.client.HTTPConnection("127.0.0.1", ask.port)
        page.request("GET", f"/cover?folder={urllib.parse.quote(str(folder))}")
        answer = page.getresponse()
        assert (answer.status, answer.headers["Location"]) == (302, site.folder_cover(str(folder)))
        page.close()
    tags = FLAC(song)
    art = Picture()
    art.data, art.type, art.mime = picture((500, 500), "red"), 3, "image/png"
    tags.add_picture(art)
    tags.save()
    assert color() == "red"
    (folder / "cover.png").write_bytes(picture((500, 500), "blue"))
    assert color() == "blue"


# ---- Discover

MUSE, PLACEBO, DRONES = (f"{at}c9f1380-2516-4fc9-a3e6-f9f61941d090" for at in (1, 2, 3))


@pytest.fixture
def found(person):
    """A page with a new release, an artist that fits, and answers that are saved."""
    site = opened(person)
    Library(str(site.library_db), directory=str(site.library)).add_album([Item(title="One", album="Showbiz", albumartist="Muse", mb_albumartistid=MUSE, path=b"1.flac")])
    today = time.strftime("%Y-%m-%d")
    with discover.changing(site.library_db) as known:
        known |= {"last": 5.0, "tried": time.time(), "releases": {DRONES: {"title": "Drones", "kind": "Albums", "date": today, "artist": "Muse", "artist_ids": [MUSE], "told": True}}}
    return site


def test_discover_asks_nobody(found, monkeypatch):
    monkeypatch.setattr(discography, "ask_now", lambda *_, **__: pytest.fail("asks MusicBrainz"))
    monkeypatch.setattr(discover.requests, "request", lambda *_, **__: pytest.fail("asks a service"))
    start = time.monotonic()
    status, answer, headers = asks(found, "/api/discover")
    assert status == 200 and time.monotonic() - start < 1  # SC-005
    answer = json.loads(answer)
    assert (answer["looked"], answer["asked"], answer["artists"], answer["hidden"]) == (5.0, False, [], [])
    assert [release["title"] for release in answer["releases"]] == ["Drones"]
    assert "; media-src 'self' https://*.dzcdn.net; " in headers["Content-Security-Policy"] and headers["Content-Security-Policy"].count("dzcdn") == 1
    discography.save(f"similar {MUSE}", [{"id": PLACEBO, "name": "Placebo", "about": "", "score": 50.0, "listeners": 1000}])
    answer = json.loads(asks(found, "/api/discover")[1])
    assert answer["asked"] and [artist["name"] for artist in answer["artists"]] == ["Placebo"]


def test_hiding_on_discover(found):
    discography.save(f"similar {MUSE}", [{"id": PLACEBO, "name": "Placebo", "about": "", "score": 50.0, "listeners": 1000}])
    with served(found) as ask:
        for kind, one in (("release", DRONES), ("artist", PLACEBO)):
            assert ask("/api/hide-music", {"kind": kind, "id": one, "hide": True})[0] == 200
        answer = json.loads(ask("/api/discover")[1])
        assert (answer["releases"], answer["artists"], [one["name"] for one in answer["hidden"]]) == ([], [], ["Drones by Muse", "Placebo"])
        assert ask("/api/hide-music", {"kind": "artist", "id": PLACEBO, "hide": False})[0] == 200
        assert ask("/api/hide-music", {"kind": "saved", "id": PLACEBO, "hide": True})[0] == 200
        answer = json.loads(ask("/api/discover")[1])
        assert (answer["artists"], [one["name"] for one in answer["saved"]], [one["name"] for one in answer["hidden"]]) == ([], ["Placebo"], ["Drones by Muse"])
        assert ask("/api/hide-music", {"kind": "saved", "id": PLACEBO, "hide": False})[0] == 200
        for wrong in ({"kind": "release", "id": MUSE, "hide": True}, {"kind": "song", "id": MUSE, "hide": True}, {"kind": "artist"}):
            assert ask("/api/hide-music", wrong)[0] == 400
        assert [artist["name"] for artist in json.loads(ask("/api/discover")[1])["artists"]] == ["Placebo"]


def test_looking_from_discover(found, monkeypatch):
    asked = []
    monkeypatch.setattr(ui, "call", lambda *command, **_: asked.append(command))
    monkeypatch.setattr(discover, "listen", lambda artist: [{"title": "Hysteria", "url": "https://x.dzcdn.net/a"}])
    end = threading.Event()
    found.job.start("Import", lambda job: end.wait(60) and None)
    with served(found) as ask:
        assert ask("/api/new", {})[0] == ask("/api/suggest", {})[0] == 200 and found.job.running
        assert json.loads(ask("/api/listen", {"artist": MUSE})[1]) == {"songs": [{"title": "Hysteria", "url": "https://x.dzcdn.net/a"}]}

        def refused(*_, **__):
            raise ValueError("MusicBrainz did not answer about Muse.")
        monkeypatch.setattr(ui, "call", refused)
        assert ask("/api/new", {})[:2] == (400, '{"error": "MusicBrainz did not answer about Muse."}')
    assert [command[0] for command in asked] == ["new", "discover"]
    end.set()
    found.job.thread.join(5)


def test_the_page_looks_once_a_day(found, monkeypatch):
    asked, rounds = [], iter(range(5))

    def sleep(_):
        if (now := next(rounds)) == 4:
            raise SystemExit  # Of the thread that never ends.
        monkeypatch.setattr(discover, "due", lambda _: now != 0)
        found.job.running = now == 1

    def call(*command, **_):
        asked.append(command)
        raise ValueError("MusicBrainz did not answer")
    monkeypatch.setattr(ui, "time", SimpleNamespace(sleep=sleep, time=time.time))
    monkeypatch.setattr(ui, "call", call)
    with pytest.raises(SystemExit):
        found.watch_downloads()  # There is no slskd key.
    assert asked == [("new", found.named, "--notify")] * 2


# ---- Listening

def fetch(ask, path, part=None):
    """Status, bytes and headers of a file."""
    request = urllib.request.Request(f"http://127.0.0.1:{ask.port}{path}", None, {"Range": part} if part else {})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, answer.read(), answer.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers


@pytest.fixture
def songs(person):
    """A page with a song, one whose file is gone, one outside the library, and two replaced files."""
    site = opened(person)
    (person / "lib/Alb").mkdir()
    data = bytes(range(256)) * 40
    (person / "lib/Alb/1.flac").write_bytes(data)
    (person / "elsewhere.flac").write_bytes(b"private")
    library = Library(str(site.library_db), directory=str(site.library))
    library.add_album([Item(title=str(at), album="Alb", albumartist="Art", artist="Art", track=at, path=os.fsencode(path)) for at, path in enumerate(
        (person / "lib/Alb/1.flac", person / "lib/Alb/2.flac", person / "elsewhere.flac"), 1)])
    kept = replaced.replaced_dir(site.library_db) / "Art/Old"
    kept.mkdir(parents=True)
    (kept / "1 & 2.mp3").write_bytes(b"old")
    (kept.parent.parent / "record.json").write_text("{}")
    return SimpleNamespace(site=site, data=data, size=len(data))


@pytest.mark.parametrize(("part", "first", "last"), [
    ("bytes=0-", 0, 10239), ("bytes=5-9", 5, 9), ("bytes=10000-", 10000, 10239), ("bytes=-10", 10230, 10239), ("bytes=10200-99999", 10200, 10239), ("bytes=-99999", 0, 10239)])
def test_a_part_of_a_song(songs, part, first, last):
    with served(songs.site) as ask:
        status, found, headers = fetch(ask, "/audio?id=1", part)
    assert (status, found, headers["Content-Range"]) == (206, songs.data[first:last + 1], f"bytes {first}-{last}/{songs.size}")


def test_a_whole_song(songs):
    with served(songs.site) as ask:
        for part in (None, "bytes=0-1,5-9", "bytes=9-5", "pages=1-2", "bytes=-"):
            status, found, headers = fetch(ask, "/audio?id=1", part)
            assert (status, found, headers["Accept-Ranges"], headers["Content-Range"]) == (200, songs.data, "bytes", None), part
            assert (headers["Content-Type"], headers["X-Content-Type-Options"], headers["Cache-Control"]) == ("audio/flac", "nosniff", "no-store")
        for part in (f"bytes={songs.size}-", "bytes=99999-", "bytes=-0"):
            status, _, headers = fetch(ask, "/audio?id=1", part)
            assert (status, headers["Content-Range"]) == (416, f"bytes */{songs.size}"), part
        status, found, headers = fetch(ask, "/audio?replaced=Art/Old/1%20%26%202.mp3")
        assert (status, found, headers["Content-Type"]) == (200, b"old", "audio/mpeg")


def test_only_what_the_page_lists_can_be_heard(songs, person):
    before = {path: path.stat().st_mtime_ns for path in person.rglob("*") if path.is_file()}
    with served(songs.site) as ask:
        for query in ("id=2", "id=3", "id=99", f"id={'9' * 30}", "id=x", "id=-1", "", f"id={person}/elsewhere.flac", "replaced=../../../../elsewhere.flac", f"replaced={person}/elsewhere.flac",
                      "replaced=record.json", "replaced=Art/Old", "replaced=", "replaced=Art/Old/../Old/1%20%26%202.mp3", "path=1.flac"):
            assert fetch(ask, f"/audio?{query}")[0] == 404, query
        assert ask("/audio?id=1", Sec_Fetch_Site="cross-site")[0] == ask("/audio?id=1", Host="example.org")[0] == 403
        assert "media-src 'self' https://*.dzcdn.net;" in fetch(ask, "/audio?id=1")[2]["Content-Security-Policy"]
    assert {path: path.stat().st_mtime_ns for path in before} == before


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_the_lyrics_of_a_song(songs, person):
    (person / "lib/Alb/1.flac").unlink()
    noise(person / "lib/Alb/1.flac", seconds=1, title="One", lyrics="[00:01.00]<00:01.00>One <00:01.50>two")
    with served(songs.site) as ask:
        status, found, _ = fetch(ask, "/api/lyrics?id=1")
        assert (status, json.loads(found)) == (200, {"lines": [{"at": 1.0, "parts": [[1.0, "One "], [1.5, "two"]]}]})
        assert json.loads(fetch(ask, "/api/lyrics?replaced=Art/Old/1%20%26%202.mp3")[1]) == {"lines": []}  # Not a real song.
        for query in ("id=2", "id=3", "id=99", "", "replaced=record.json", "path=1.flac"):  # As for the sound.
            assert fetch(ask, f"/api/lyrics?{query}")[0] == 404, query


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_songs_that_wait_for_the_import(person):
    site, new, other = opened(person), person / "in/New", person / "in/Other"
    noise(new / "b.flac", title="Uno", track=1)
    noise(new / "CD2/a & b.flac", title="Two", track=1, disc=2, artist="Guest", lyrics="Hi")
    noise(other / "x.mp3", title="", track=None)
    (new / "broken.flac").write_bytes(b"no song")
    (person / "private.flac").write_bytes(b"private")
    (new / "link.flac").symlink_to(person / "private.flac")
    before = {path: path.stat().st_mtime_ns for path in person.rglob("*") if path.is_file()}
    with served(site) as ask:
        status, found, _ = ask("/api/songs", {"folders": [str(new), str(other)]})
        assert status == 200 and [(song["title"], song["artist"], song["quality"], song["folder"], song["file"]) for song in json.loads(found)["songs"]] == [
            ("Uno", "Art", "16/44.1", str(new), "b.flac"), ("Two", "Guest", "16/44.1", str(new), "CD2/a & b.flac"), ("x", "Art", "MP3", str(other), "x.mp3")]
        where = urllib.parse.urlencode({"folder": str(new), "file": "CD2/a & b.flac"})
        assert fetch(ask, f"/audio?{where}", "bytes=0-3")[:2] == (206, b"fLaC")
        assert json.loads(fetch(ask, f"/api/lyrics?{where}")[1]) == {"lines": [{"at": None, "parts": [[None, "Hi"]]}]}
        for folder, file in ((new, "../../private.flac"), (new, str(person / "private.flac")), (new, "link.flac"), (person, "private.flac"), (new, ""), (new, "CD2"), (new, "gone.flac"), ("", "private.flac"),
                             (person / "in/../", "private.flac")):
            assert fetch(ask, f"/audio?{urllib.parse.urlencode({'folder': folder, 'file': file})}")[0] == 404, (folder, file)
        assert fetch(ask, f"/audio?{urllib.parse.urlencode({'folder': new})}")[0] == 404
        assert ask("/api/songs", {"folders": [str(person)]})[0] == 400
    assert {path: path.stat().st_mtime_ns for path in before} == before


def test_a_song_whose_drive_goes_away(songs, monkeypatch):
    class Failing(io.BytesIO):
        fileno = os.open(songs.site.library / "Alb/1.flac", os.O_RDONLY).__int__

        def read(self, size=-1):
            if self.tell() >= 200:
                raise OSError("the drive is gone")
            return super().read(size)
    real = Path.open
    monkeypatch.setattr(ui, "AUDIO_BLOCK", 100)
    monkeypatch.setattr(Path, "open", lambda path, *more, **options: Failing(songs.data) if path.name == "1.flac" else real(path, *more, **options))
    with served(songs.site) as ask, socket.create_connection(("127.0.0.1", ask.port)) as line:
        line.sendall(f"GET /audio?id=1 HTTP/1.0\r\nHost: 127.0.0.1:{ask.port}\r\n\r\n".encode())
        got = b"".join(iter(lambda: line.recv(65536), b""))
    head, _, body = got.partition(b"\r\n\r\n")
    assert b"200" in head and body == songs.data[:200]  # No text of an error among the sound.


def test_a_large_song_needs_little_memory(songs, person):
    with (person / "lib/Alb/1.flac").open("wb") as file:
        file.truncate(200 * 2**20)
    with served(songs.site) as ask:
        fetch(ask, "/audio?id=1", "bytes=0-9")
        tracemalloc.start()
        with urllib.request.urlopen(f"http://127.0.0.1:{ask.port}/audio?id=1", timeout=30) as answer:
            while answer.read(2**20):
                pass
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    assert peak < 20 * 2**20  # SC-002


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_the_state_says_what_can_be_heard(person):
    site = opened(person)
    folder = replaced.replaced_dir(site.library_db)
    library = Library(str(site.library_db), directory=str(site.library))
    flac(site.library / "Muse/Drones/1.flac", 44100, title="Psycho", track=1)
    library.add_album([Item.from_path(os.fsencode(site.library / "Muse/Drones/1.flac"))])
    flac(folder / "Muse/Drones/1.flac", 44100, title="Psycho", track=1)
    flac(folder / "Muse/Drones/2.flac", 44100, title="Mercy", track=2)
    (folder / "record.json").write_text("{}")
    config.verdicts_path(site.library_db).write_text(json.dumps({str(site.library / "Muse/Drones/1.flac"): {"stamp": "", "notes": ["bad"], "ok": False}}))
    state = site.state()
    assert [song["id"] for song in state["albums"][0]["songs"]] == [1] == [song["item"] for song in state["suspects"]]
    assert [(file["title"], file["now_id"]) for file in state["replaced"][0]["files"]] == [("Psycho", 1), ("Mercy", None)]


PLAYLIST = """Track Name,Artist Name(s),Album Name,Duration (ms),ISRC,Track URI
One,Art,Alb,1000,,spotify:track:1
Onee,Art,Alb,1000,,
Lost,"Tyler, The Creator;Guest",Far,1000,ABC,spotify:track:2
Vanished,Art,Far,1000,,
"""


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_playlist_is_checked(person, monkeypatch):
    site, ran = opened(person), []
    song = person / "lib/Art/Alb/1.flac"
    noise(song, title="One", track=1)
    Library(str(site.library_db), directory=str(person / "lib")).add_album([Item.from_path(os.fsencode(song))])
    music = {path: path.read_bytes() for path in (person / "lib").rglob("*") if path.is_file()}
    with served(site) as ask:
        def check(**body):
            status, text, _ = ask("/api/playlist", body)
            return status, json.loads(text)
        assert check() == (200, {"name": ""})  # None yet.
        status, found = check(filename="../../Road_Trip (1).csv", content=PLAYLIST)
        assert status == 200 and found["name"] == "Road Trip" and found["change"] == "created"
        assert [(one["title"], one["item"], one["how"]) for one in found["found"]] == [("One", 1, "title"), ("Onee", 1, "close title")]
        assert [one["id"] for one in found["missing"]] == ["Tyler, The Creator / Far / Lost", "Art / Far / Vanished"] and "Lost" in found["missing"][0]["search"]
        for wrong in ({"filename": "x.csv", "content": "a,b"}, {"filename": "x.txt", "content": PLAYLIST}, {"filename": "x.csv"}):
            status, said = check(**wrong)
            assert status == 400 and "/tmp" not in said["error"] and str(person) not in said["error"], said
        assert check()[1] == found  # The last good one stays, also for another page.
    assert {path: path.read_bytes() for path in (person / "lib").rglob("*") if path.is_file()} == music and site.files() == []  # Nothing is made.

    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **more: ran.append(commands[0]))
    lost, gone, near = "Tyler, The Creator / Far / Lost", "Art / Far / Vanished", "Art / Alb / Onee"
    listed = str(config.playlist_songs(site.library_db))
    with pytest.raises(ValueError, match="neither"):  # Not chosen on the page of the playlist.
        site.start_tool({"tool": "download", "songs": [lost]})
    site.start_tool({"tool": "download", "playlist": True, "songs": [lost]})
    site.start_tool({"tool": "download", "playlist": True, "songs": [gone, near]})
    site.start_tool({"tool": "download", "songs": [lost]})  # Again, from the Inbox.
    assert ran == [["download", site.named, f"--from={listed}", *(f"--only={name}" for name in names)] for names in ([lost], [gone, near], [lost])]
    ran.clear()
    with pytest.raises(ValueError, match="neither"):
        site.start_tool({"tool": "download", "playlist": True, "songs": ["Art / Alb / One", "x"]})
    assert set(discography.songs_known(site.library, site.library_db)) == {lost, gone, near}
    assert next(one for name, one in discography.songs_known(site.library, site.library_db).items() if name == lost).artists == ["Tyler, The Creator", "Guest"]
    with served(site) as ask:  # Another playlist: what was asked for from the first one can still be downloaded.
        ask("/api/playlist", {"filename": "b.csv", "content": PLAYLIST.replace("Lost", "Other")})
    site.start_tool({"tool": "download", "playlist": True, "songs": [lost]})
    assert ran.pop()[-1] == f"--only={lost}"

    site.start_tool({"tool": "playlist", "checked": True, "yes": True})
    assert ran.pop() == ["playlist", str(site.outputs / "b.csv"), site.named, "--yes"] and "Other" in (site.outputs / "b.csv").read_text()
    config.playlist_checked(site.library_db).unlink()
    with pytest.raises(ValueError, match="choose"):
        site.start_tool({"tool": "playlist", "checked": True})


def test_the_tool_for_playlists_from_listenbrainz(person, monkeypatch):
    site, ran = opened(person), []
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **more: ran.append(commands))
    with pytest.raises(ValueError, match="Settings"):
        site.start_tool({"tool": "listenbrainz"})
    config.save_user_settings({"listenbrainz_user": "someone"})
    assert site.settings()["values"]["listenbrainz_user"] == "someone"
    for body in ({"tool": "listenbrainz"}, {"tool": "listenbrainz", "yes": True}):
        site.start_tool(body)
    assert [command for command, in ran] == [["playlist", site.named, "--listenbrainz"], ["playlist", site.named, "--listenbrainz", "--yes"]]


def test_the_phone_tools(person, monkeypatch):
    site, ran = opened(person), []
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **more: ran.append(commands))
    with pytest.raises(ValueError, match="Settings"):
        site.start_tool({"tool": "phone"})
    (person / "phone").mkdir()
    config.save_user_settings({"phone": str(person / "phone")})
    for body in ({"tool": "phone"}, {"tool": "phone", "push": True, "dry-run": True}, {"tool": "phone", "push": True}, {"tool": "smart"}):
        site.start_tool(body)
    assert [command for command, in ran] == [["phone", site.named], ["phone", site.named, "--push", "--dry-run", "--yes"], ["phone", site.named, "--push", "--yes"], ["playlist", site.named, "--smart"]]
    assert site.settings()["values"]["phone"] == str(person / "phone")


# ---- Correct by hand (007, story 5)

def test_stars_and_changes_in_the_state(songs, person):
    library = Library(str(songs.site.library_db), directory=str(songs.site.library))
    with served(songs.site) as ask:
        assert ask("/api/mark", {"song": 1, "rating": 4})[0] == 200 and ask("/api/mark", {"song": 1, "favorite": True})[0] == 200
        item = library.get_item(1)
        item["edited"] = json.dumps({"title": {"to": "1", "was": "Uno"}})
        item.store()
        album = songs.site.state()["albums"][0]
        assert [(song["rating"], song["favorite"], song["edited"]) for song in album["songs"]] == [(4, True, ["title"]), (0, False, []), (0, False, [])]
        assert (album["rating"], album["favorite"]) == (0, False)
        for wrong in ({"song": 99, "rating": 1}, {"song": 1, "rating": 6}, {"song": 1}, {"album": "x", "rating": 1}, {"song": 1, "rating": "--library=/"}):
            assert ask("/api/mark", wrong)[0] == 400, wrong
        assert ask("/api/mark", {"song": 1, "favorite": False})[0] == 200
        assert songs.site.state()["albums"][0]["songs"][0]["favorite"] is False
        songs.site.job.running = True
        assert ask("/api/mark", {"song": 1, "rating": 1})[0] == 409


def test_what_an_edit_may_name(songs, person):
    folder = str(person / "lib/Alb")
    with served(songs.site) as ask:
        for wrong in ({"folder": folder, "values": {"--library": "x"}}, {"folder": folder, "values": {"path": "x"}}, {"folder": folder, "reset": ["comments"]}, {"folder": str(person / "in"), "values": {"album": "x"}}):
            assert ask("/api/run", {"tool": "edit", **wrong})[0] == 400, wrong
        assert ask("/api/run", {"tool": "cover", "folder": folder, "take": "../1"})[0] == 400
        assert ask("/api/covers", {"folder": str(person / "in")})[0] == 400


def test_the_pictures_to_choose_from(songs, person):
    from groovedex import covers
    place = covers.found_dir(songs.site.library_db)
    place.mkdir()
    Image.new("RGB", (900, 900), "blue").save(place / "1.png")
    (place / "covers.json").write_text(json.dumps({"folder": "x", "covers": [{"number": 1, "file": "1.png"}, {"number": 2, "file": "2.jpg"}]}))
    with served(songs.site) as ask:
        status, found, headers = fetch(ask, "/cover?candidate=1")
        assert (status, headers["Content-Type"], found[:2]) == (200, "image/jpeg", b"\xff\xd8")
        for wrong in ("2", "3", "x", "", "../1", "https://example.org/x.jpg"):
            assert fetch(ask, f"/cover?candidate={wrong}")[0] == 404, wrong


def test_replaced_covers_are_listed(songs, person):
    cover = person / "lib/Alb/cover.jpg"
    Image.new("RGB", (90, 90), "blue").save(cover)
    kept = replaced.keep(cover, person / "lib", replaced.replaced_dir(songs.site.library_db), cover=True, album="")
    [row] = [row for row in songs.site.replaced() if row["folder"] == "Alb"]
    assert row["album"] == "Alb" and [(file["path"], file["title"], file["cover"], file["now_id"]) for file in row["files"]] == [("Alb/cover.jpg", "Cover", True, None)]
    with served(songs.site) as ask:
        assert ask("/api/run", {"tool": "replaced", "action": "delete", "paths": ["Alb/cover.jpg"]})[0] == 200
        songs.site.job.thread.join(30)
    assert not songs.site.job.failed and not kept.exists()


# ---- Other programs and services (007, story 9)

def test_open_in_player(songs, person, calls):
    """The page names an album, never a file or a program."""
    with served(songs.site) as ask:
        assert ask("/api/open", {"album": 1, "player": "rm", "path": "/etc/passwd"})[0] == 200
        [call] = calls()
        name, _, playlist = call.partition(" ")
        assert name == "xdg-open" and playlist == str(songs.site.library_db.with_suffix(".play.m3u8"))
        lines = Path(playlist).read_text().splitlines()
        assert [str((Path(playlist).parent / line).resolve()) for line in lines if not line.startswith("#")] == [str(person / "lib/Alb/1.flac")]  # Not the one outside.
        config.save_user_settings({"player": "notify-send 'my player' ; browser $HOME"})
        assert ask("/api/open", {"album": 1})[0] == 200
        assert calls()[1:] == [f"notify-send my player ; browser $HOME {playlist}"]  # No shell.
        for wrong in ({"album": 99}, {"album": "../1"}, {}, {"path": str(person)}, {"album": None}):
            assert ask("/api/open", wrong)[0] == 400, wrong
        for wrong, said in (("/no/such/player", "cannot start"), ("false", "code 1")):
            config.save_user_settings({"player": wrong})
            status, answer, _ = ask("/api/open", {"album": 1})
            assert status == 400 and said in str(answer) and "groovedex config player=" in str(answer)
        assert len(calls()) == 2
        assert ask("/api/open", {"album": 1}, Sec_Fetch_Site="cross-site")[0] == 403


ARTIST = "9c9f1380-2516-4fc9-a3e6-f9f61941d090"


def test_pictures_of_artists_only_with_the_setting(songs, monkeypatch):
    asked = []
    monkeypatch.setattr(discography, "picture", lambda artist: asked.append(artist) or "https://commons.wikimedia.org/x")
    with served(songs.site) as ask:
        for value in ("", "no"):
            config.save_user_settings({"artist_pictures": value})
            assert ask("/api/picture", {"artist": ARTIST, "library": True})[0] == 400 and not asked
        config.save_user_settings({"artist_pictures": "yes"})
        assert ask("/api/picture", {"artist": ARTIST, "library": True})[0] == 200 and asked == [ARTIST]
        config.save_user_settings({"artist_pictures": ""})
        assert ask("/api/picture", {"artist": ARTIST})[0] == 200  # Of the artist that the person opened in Discover.


def test_back_covers_and_booklets(songs, monkeypatch):
    import requests
    library = Library(str(songs.site.library_db), directory=str(songs.site.library))
    asked, answer = [], {"images": [
        {"front": True, "types": ["Front"], "image": "http://coverartarchive.org/1.jpg", "thumbnails": {"250": "http://coverartarchive.org/1-250.jpg"}},
        {"front": False, "types": ["Booklet"], "comment": "p. 1", "image": "http://coverartarchive.org/2.jpg", "thumbnails": {"small": "http://coverartarchive.org/2-250.jpg"}},
        {"front": False, "types": ["Back", "Spine"], "comment": "", "image": "http://coverartarchive.org/3.jpg", "thumbnails": {"250": "http://coverartarchive.org/3-250.jpg", "1200": "https://coverartarchive.org/3-1200.jpg"}},
        {"front": False, "types": []}]}

    def get(url, **_):
        asked.append(url)
        response = requests.Response()
        response.status_code = 404 if answer is None else 200
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            raise requests.HTTPError("404", response=response)
        response._content = json.dumps(answer).encode()
        return response
    monkeypatch.setattr(discography, "_api", lambda: SimpleNamespace(session=SimpleNamespace(get=get)))
    with served(songs.site) as ask:
        def scans():
            status, text, _ = ask("/api/scans", {"album": 1})
            return status, json.loads(text)
        assert scans()[0] == 400  # Not from MusicBrainz.
        album = library.get_album(1)
        album.mb_albumid = ARTIST
        album.store()
        songs.site.state(), songs.site.album_info("1")
        assert not asked  # Only after a press.
        status, found = scans()
        assert status == 200 and found["scans"] == [
            {"what": "Back, Spine", "note": "", "small": "https://coverartarchive.org/3-250.jpg", "large": "https://coverartarchive.org/3-1200.jpg"},
            {"what": "Booklet", "note": "p. 1", "small": "https://coverartarchive.org/2-250.jpg", "large": "https://coverartarchive.org/2.jpg"}]
        assert scans()[1] == found and asked == [f"https://coverartarchive.org/release/{ARTIST}/"]  # Asked once.
        for number, (new, code) in enumerate(((None, 200), (requests.ConnectionError("off"), 400), ({"error": "x"}, 400)), 1):
            answer = new
            album.mb_albumid = ARTIST[:-1] + str(number)
            album.store()
            status, found = scans()
            assert status == code and (found == {"scans": []} if code == 200 else "Cover Art Archive" in found["error"]), (number, found)


def test_the_page_names_a_song_to_translate(songs, monkeypatch):
    """The service gets the lyrics of a song that is there, never a text that the page sends."""
    from groovedex import others
    asked = []
    monkeypatch.setattr(others, "translate", lambda lines: asked.append(lines) or [line.upper() for line in lines])
    monkeypatch.setattr(ui, "read_text", lambda *_: "[00:01.00]One <00:01.50>two\n[00:02.00]")
    monkeypatch.setattr(ui, "MutagenFile", lambda path: path)
    with served(songs.site) as ask:
        status, found, _ = ask("/api/translate", {"id": 1, "lines": ["mine"]})
        assert status == 200 and json.loads(found) == {"lines": ["ONE TWO", ""]} and asked == [["One two", ""]]
        for wrong in ({}, {"id": 99}, {"id": 3}, {"folder": "/etc", "file": "passwd"}, {"lines": ["mine"]}):
            assert ask("/api/translate", wrong)[0] == 400 and len(asked) == 1, wrong


def test_zips_and_loose_songs(person, monkeypatch):
    site, asked = opened(person), []
    noise(person / "in/one.flac", title="One", track=1, album="Lonely")
    shutil.make_archive(str(person / "in/Art - Alb"), "zip", person / "in/A")
    (person / "in/notes.txt").touch()
    song, archive = str(person / "in/one.flac"), str(person / "in/Art - Alb.zip")
    rows = {row["name"]: row for row in site.state()["waiting"]}
    assert set(rows) == {"A", "B", "one.flac", "Art - Alb.zip"} and rows["Art - Alb.zip"]["zip"] and rows["Art - Alb.zip"]["tracks"] == 1 and rows["one.flac"]["album"] == "Lonely"
    [heard] = site.folder_songs([song])
    assert heard["title"] == "One" and site.audio_file({"folder": song, "file": heard["file"]}) == Path(song)
    assert site.folder_songs([archive]) == [] and site.waiting_folder(archive) is None and site.waiting_folder(str(person / "in/notes.txt")) is None
    assert site.audio_file({"folder": song, "file": "../A/1.flac"}) is None and site.folder_cover(song) is None and site.folder_cover(archive) is None

    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **_: asked.extend(commands))
    site.start_import({"folders": [archive, song], "by-tags": True})
    site.start_import({"path": archive})
    assert asked[0][-2:] == [f"--only={archive}", f"--only={song}"] and "--by-tags" in asked[0] and asked[1][:2] == ["import", archive]
    for wrong in ({"path": str(person / "in/notes.txt")}, {"folders": [str(person / "in/notes.txt")]}):
        with pytest.raises(ValueError):
            site.start_import(wrong)


def test_files_that_came_along_among_the_replaced_ones(person, monkeypatch):
    root, db = person / "lib", config.organizer_library_db(person / "lib")
    noise(root / "Art/Alb/1.flac", title="One", track=1)
    (root / "Art/Alb/Scans").mkdir()
    (root / "Art/Alb/Scans/back.jpg").touch()
    library = open_library(root, db)
    album = library.add_album([Item.from_path(os.fsencode(root / "Art/Alb/1.flac"))])
    replaced.set_extras(album, ["Scans/back.jpg"])
    replaced.remove(library, root, replaced.replaced_dir(db), album)
    site, asked = opened(person), []
    [row] = site.replaced()
    assert row["folder"] == "Art/Alb" and [(file["path"], file["title"]) for file in row["files"]] == [("Art/Alb/1.flac", "One"), ("Art/Alb/Scans/back.jpg", "Scans/back.jpg")]
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **_: asked.extend(commands))
    site.start_tool({"tool": "replaced", "action": "restore", "paths": [file["path"] for file in row["files"]]})
    assert asked[0][-2:] == ["--restore=Art/Alb/1.flac", "--restore=Art/Alb/Scans/back.jpg"]
