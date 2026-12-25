"""`groovedex setup`: from no settings to an import."""

import builtins
import getpass
import json
import os
import pty
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from test_groovedex import flac

from groovedex import ask, auto, cli, config, records, setup, soulseek, ui

MAIN = "import sys; from groovedex.cli import main; sys.exit(main())"
KEY = "a-key-of-16-chars-or-more"


@pytest.fixture
def answer(tmp_path, monkeypatch, capfd):
    """Runs `groovedex setup` with (a part of the question, the answer) in this order. An answer may be an error, such as Ctrl+C."""
    (tmp_path / "in").mkdir()
    (tmp_path / "more").mkdir()

    def run(*answers, words=("setup",)):
        left = list(answers)

        def reply(question=""):
            assert left, f"not expected: {question}"
            part, text = left.pop(0)
            assert part in question, (part, question)
            assert KEY not in question
            if isinstance(text, type):
                raise text
            return text
        monkeypatch.setattr(ask, "possible", lambda: True)
        monkeypatch.setattr(builtins, "input", reply)
        monkeypatch.setattr(getpass, "getpass", reply)
        monkeypatch.setattr(sys, "argv", ["groovedex", *words])
        code = cli.main()
        assert not left, left
        out, err = capfd.readouterr()
        assert KEY not in out + err and "Traceback" not in err
        return code, out + err
    yield run
    records.secrets.clear()


@pytest.fixture
def slskd():
    """A made-up slskd that takes only KEY. Returns its address."""
    class Server(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.headers["X-API-Key"] == KEY else 401)
            self.end_headers()
            self.wfile.write(b"[]")

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


NO_SERVICES = (("slskd API key", ""), ("Genius", ""))
KEEP = (("Library", ""), ("Source", ""))


def test_all_settings_at_once(answer, tmp_path, slskd, calls):
    code, text = answer(
        ("Library", str(tmp_path / "lib")), ("Source", str(tmp_path / "in")), ("Another", str(tmp_path / "more")), ("Another", ""),
        ("slskd API key", KEY), ("slskd address", slskd), ("Genius", "token-of-genius"), ("by itself", "y"))
    assert code == 0 and "slskd answers" in text and "makes it" in text and "token-of-genius" not in text
    assert config.read_settings() == {
        "library": str(tmp_path / "lib"), "source": [str(tmp_path / "in"), str(tmp_path / "more")],
        "slskd_key": KEY, "slskd_url": slskd, "genius_token": "token-of-genius"}
    assert config.CONFIG_PATH.stat().st_mode & 0o777 == 0o600 and auto.is_on()


def test_what_is_there_stays(answer, tmp_path, slskd):
    config.CONFIG_PATH.parent.mkdir(parents=True)
    config.CONFIG_PATH.write_text(
        f'# mine\nlibrary = "{tmp_path}/lib"  # the good one\nsource = [\n  "{tmp_path}/in",  # torrents\n  "{tmp_path}/more",\n]\n'
        f'keep = "clean"\nslskd_key = "{KEY}"\nslskd_url = "{slskd}"\ngenius_token = "t"\n')
    before, when = config.CONFIG_PATH.read_bytes(), config.CONFIG_PATH.stat().st_mtime_ns
    code, text = answer(*KEEP, ("slskd API key", ""), ("slskd address", ""), ("Genius", ""), ("by itself", ""))
    assert code == 0 and "stay as they are" in text and not auto.is_on()
    assert config.CONFIG_PATH.read_bytes() == before and config.CONFIG_PATH.stat().st_mtime_ns == when
    # One new value: the rest stays, with its comments. `-` removes.
    assert answer(("Library", ""), ("Source", str(tmp_path / "more")), ("Another", ""), ("slskd API key", "-"), ("Genius", "-"), ("by itself", ""))[0] == 0
    text = config.CONFIG_PATH.read_text()
    assert "# mine" in text and "# the good one" in text and KEY not in text and "genius" not in text
    assert config.user_sources() == [tmp_path / "more"] and config.user_setting("keep") == "clean"


@pytest.mark.parametrize("end", [KeyboardInterrupt, EOFError])
@pytest.mark.parametrize("at", range(6))
def test_a_cancel_changes_nothing(answer, tmp_path, slskd, end, at):
    config.save_user_settings({"library": str(tmp_path / "old")})
    before = config.CONFIG_PATH.read_bytes()
    answers = [("Library", str(tmp_path / "lib")), ("Source", str(tmp_path / "in")), ("Another", ""), ("slskd API key", ""), ("Genius", "x"), ("by itself", "y")]
    code, text = answer(*answers[:at], (answers[at][0], end))
    assert code == (130 if end is KeyboardInterrupt else 1) and "Nothing was changed" in text
    assert config.CONFIG_PATH.read_bytes() == before and not auto.is_on()


def test_a_wrong_folder_is_asked_again(answer, tmp_path):
    (tmp_path / "file").touch()
    code, text = answer(
        ("Library", ""), ("Library", "-"), ("Library", str(tmp_path / "file")), ("Library", str(tmp_path / "lib")),
        ("Source", str(tmp_path / "gone")), ("Source", str(tmp_path / "lib/in")), ("Source", str(tmp_path / "in")),
        ("Another", str(tmp_path / "in/A")), ("Another", ""), *NO_SERVICES, ("by itself", "n"))
    assert code == 0 and config.user_sources() == [tmp_path / "in"]
    for part in ("is needed", "not a folder", "no such directory", "separate", "inside the other"):
        assert part in text, part


def test_the_library_may_take_the_place_of_a_source(answer, tmp_path):
    config.save_user_settings({"library": str(tmp_path / "lib"), "source": str(tmp_path / "in")})
    code, text = answer(("Library", str(tmp_path / "in/lib")), ("Source", ""), ("Source", str(tmp_path / "more")), ("Another", ""),
                        *NO_SERVICES, ("by itself", ""))
    assert code == 0 and "separate" in text and config.configured_library() == tmp_path / "in/lib"


def test_a_slskd_that_does_not_answer(answer, tmp_path, slskd):
    config.save_user_settings({"library": str(tmp_path / "lib")})
    code, text = answer(
        *KEEP, ("slskd API key", KEY), ("slskd address", "nonsense"), ("slskd address", "http://127.0.0.1:9"), ("Try again", ""),
        ("[set]", ""), ("http://127.0.0.1:9", slskd), ("Genius", ""))
    assert code == 0 and "such as http" in text and "does not answer" in text and "slskd answers" in text
    assert config.user_setting("slskd_url") == slskd
    # A wrong key. It may be off today: a no saves what was typed.
    code, text = answer(*KEEP, ("slskd API key", KEY + "2"), ("slskd address", ""), ("Try again", "n"), ("Genius", ""))
    assert code == 0 and "refused the API key" in text and config.user_setting("slskd_key") == KEY + "2"


def test_missing_programs(answer, tmp_path, monkeypatch):
    config.save_user_settings({"library": str(tmp_path / "lib"), "source": str(tmp_path / "in")})
    monkeypatch.setattr(setup.shutil, "which", lambda name: None)
    code, text = answer(*KEEP, *NO_SERVICES)
    assert code == 0 and "needs systemd" in text
    for _, name, without in setup.HELPERS:
        assert f"{name} is not installed: {without}" in text
    monkeypatch.setattr(setup.shutil, "which", lambda name: name if name != "magick" else None)  # An older ImageMagick has only `convert`.
    assert "not installed" not in answer(*KEEP, *NO_SERVICES, ("by itself", ""))[1]


def test_the_programs_that_the_page_shows(monkeypatch):
    monkeypatch.setattr(setup.shutil, "which", lambda name: None)
    assert setup.missing_programs() == [(name, without) for _, name, without in setup.HELPERS]
    monkeypatch.setattr(setup.shutil, "which", lambda name: name if name != "magick" else None)
    assert setup.missing_programs() == []


def test_why_slskd_does_not_answer(slskd, monkeypatch):
    assert setup.slskd_problem(slskd, KEY) == ""
    assert "refused the API key" in setup.slskd_problem(slskd, KEY + "2")
    assert "slskd_key" in setup.slskd_problem(slskd, "")
    assert "does not answer" in setup.slskd_problem("http://127.0.0.1:9", KEY)
    with socket.create_server(("127.0.0.1", 0)) as silent:  # It takes the call, and says nothing.
        monkeypatch.setattr(setup, "PATIENCE", 0.2)
        start = time.monotonic()
        assert "does not answer" in setup.slskd_problem(f"http://127.0.0.1:{silent.getsockname()[1]}", KEY) and time.monotonic() - start < 5
    for other in ({"error": "x"}, [1], [{"name": "x"}]):  # Another program, that also speaks JSON.
        monkeypatch.setattr(soulseek.Slskd, "call", lambda *_, answer=other, **__: answer)
        assert "is not slskd" in setup.slskd_problem(slskd, KEY)
    records.secrets.clear()


def test_a_timer_that_cannot_start(answer, tmp_path, monkeypatch):
    def switch(on):
        raise ValueError("no user bus")
    monkeypatch.setattr(auto, "switch", switch)
    code, text = answer(("Library", str(tmp_path / "lib")), ("Source", str(tmp_path / "in")), ("Another", ""), *NO_SERVICES, ("by itself", "y"))
    assert code == 1 and "are saved, but not the automatic import: no user bus" in text and config.configured_library() == tmp_path / "lib"


def test_no_source_no_timer(answer, tmp_path):
    config.save_user_settings({"library": str(tmp_path / "lib"), "source": str(tmp_path / "in")})
    auto.switch(True)
    code, text = answer(("Library", ""), ("Source", "-"), *NO_SERVICES)
    assert code == 0 and "Automatic import is off" in text and not auto.is_on() and not config.user_sources()


@pytest.mark.parametrize("source", ["5", '["{in}", 5]'])
def test_wrong_values_are_corrected(answer, tmp_path, source):
    config.CONFIG_PATH.parent.mkdir(parents=True)
    config.CONFIG_PATH.write_text(
        f'# mine\nlibrary = 5\nsource = {source.replace("{in}", str(tmp_path / "in"))}\nold = 1\nkeep = "loud"\nprefer = ["a"]\nslskd_url = 3\ngenius_token = 4\n')
    code, text = answer(
        ("Library", str(tmp_path / "lib")), ("Source", ""), *NO_SERVICES, ("keep", "louder"), ("keep", "clean"), ("prefer", ""),
        *([("by itself", "")] if "in" in source else []))
    assert code == 0 and "`old`" in text
    assert config.read_settings() == {"library": str(tmp_path / "lib"), "keep": "clean"} | ({"source": str(tmp_path / "in")} if "in" in source else {})
    assert "# mine" in config.CONFIG_PATH.read_text()
    cli.prepare()  # All other commands work now.


def test_a_file_that_cannot_be_read(answer):
    config.CONFIG_PATH.parent.mkdir(parents=True)
    config.CONFIG_PATH.write_text(f'keep = "clean"\nslskd_key = "{KEY}\n')
    code, text = answer()
    assert code == 2 and "line 2" in text and config.CONFIG_PATH.read_text() == f'keep = "clean"\nslskd_key = "{KEY}\n'


def test_without_a_terminal():
    result = subprocess.run([sys.executable, "-c", MAIN, "setup"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    assert result.returncode == 2 and "groovedex config" in result.stderr and not result.stdout and not config.CONFIG_PATH.exists()


@pytest.mark.parametrize(("reply", "code"), [("n", 0), (EOFError, 0), (KeyboardInterrupt, 130)])
def test_plain_groovedex_offers_it(answer, monkeypatch, reply, code):
    """Without it, the page opens with its own setup."""
    opened = []
    monkeypatch.setattr(ui, "run", lambda library, sources, *_: opened.append((library, sources)) or 0)
    assert answer(("Set up groovedex now", reply), words=())[0] == code
    assert opened == ([] if code else [(None, [])]) and not config.CONFIG_PATH.exists()


def in_a_terminal(words, answers):
    """Run groovedex in a real terminal, and answer when its question is there."""
    ours, its = pty.openpty()
    with subprocess.Popen([sys.executable, "-c", MAIN, *words], stdin=its, stdout=its, stderr=its, start_new_session=True) as run:
        os.close(its)
        alarm = threading.Timer(50, run.kill)
        alarm.start()
        text, left = "", list(answers)
        try:
            while more := os.read(ours, 4096):
                text += more.decode(errors="replace")
                if left and left[0][0] in text.rpartition("\n")[2] and text.endswith((": ", "] ")):
                    time.sleep(0.1)  # getpass drops what was typed before it turned the echo off.
                    os.write(ours, left.pop(0)[1].encode() + b"\n")
        except OSError:  # The end of a terminal.
            pass
        run.wait()
        alarm.cancel()
        os.close(ours)
    assert not left, (left, text)
    return run.returncode, text


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_from_nothing_to_an_import(tmp_path, slskd):
    (tmp_path / "in/Muse").mkdir(parents=True)
    flac(tmp_path / "in/Muse/1.flac", 44100, title="Uno", artist="Muse", albumartist="Muse", album="Showbiz", track=1)
    code, text = in_a_terminal([], [
        ("Set up groovedex now", ""), ("Library", str(tmp_path / "lib")), ("Source", str(tmp_path / "in")), ("Another", ""),
        ("slskd API key", KEY), ("slskd address", slskd), ("Genius", ""), ("by itself", "n")])
    assert code == 0 and "slskd answers" in text and KEY not in text, text
    result = subprocess.run([sys.executable, "-c", MAIN, "import", str(tmp_path / "in"), "--as-is", "--no-lyrics", "--no-check", "--json"],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True)
    assert result.returncode == 0 and json.loads(result.stdout.splitlines()[-1])["data"]["added"], result.stderr
    assert len(list((tmp_path / "lib").rglob("*.flac"))) == 1


def test_an_import_without_ffmpeg(tmp_path, monkeypatch):
    """What setup says of it."""
    (tmp_path / "in/Muse").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    flac(tmp_path / "in/Muse/1.flac", 44100, title="Uno", artist="Muse", albumartist="Muse", album="Showbiz", track=1)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    result = subprocess.run([sys.executable, "-c", MAIN, "import", str(tmp_path / "in"), "--library", str(tmp_path / "lib"), "--as-is", "--no-lyrics", "--no-check"],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True)
    assert result.returncode == 1 and "ffmpeg" in result.stdout + result.stderr and not list((tmp_path / "lib").rglob("*.flac"))
    assert Path(tmp_path / "in/Muse/1.flac").exists()
