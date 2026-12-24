"""The page runs the commands and reads their records."""

import re
import subprocess
import sys
import time

import pytest

from tunedex import config, records, ui


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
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
    site.run_commands("check", ["check", str(tmp_path / "library"), "--fast"])
    site.job.thread.join(30)
    state = site.job.state()
    assert state["problems"] == {"unreadable": [{"path": "1.flac", "text": ""}]} and state["failed"] and "Checked 1 track(s)" in "".join(state["lines"])
    assert subprocess.run([*ui.TUNEDEX, "check", str(tmp_path / "gone"), "--json"], capture_output=True, check=False).stdout == b""


def test_the_page_has_a_text_for_every_name():
    script = (ui.PAGE / "page.js").read_text()

    def keys(name):
        table = re.search(rf"^const {name} = \{{(.*?)\}};", script, re.MULTILINE | re.DOTALL)[1]
        return {quoted or plain for quoted, plain in re.findall(r"(?:'([^']+)'|(?<![\w'])(\w+)): ?(?=[\['])", table)}
    assert set(records.PROBLEMS) <= keys("PROBLEMS")
    assert keys("ENDS") == set(records.ENDS)
    assert set(records.STEPS) - {"song", "album"} <= keys("STEPS") | keys("ENDS") | keys("AFTER")
