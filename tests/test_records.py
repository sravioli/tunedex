"""The contract of --json: specs/001-cli-engine/contracts/records.md."""

import json
import os
import subprocess
import sys
import threading

import pytest

from groovedex import config, records


def written(capfd) -> list[dict]:
    """The records on standard output, each line as strict as the contract says."""
    lines = capfd.readouterr().out.split("\n")
    assert lines.pop() == "" and all(line.isascii() for line in lines)
    return [json.loads(line) for line in lines]


def test_every_line_is_one_record(capfd):
    names = ["two\nlines", "\u2028", "😀 è", os.fsdecode(b"/m/\xe8.flac"), 'a "quote" \\']
    print("before")
    with records.recording("import", True):
        print("for people")
        subprocess.run(["echo", "from a program"], check=True)
        records.progress("lookup", names[0])
        records.progress("song", names[1], 1, 2)
        for name in names[2:]:
            records.problem("no cover", name, name)
        records.data(added=[{"artist": "Muse"}], checked=3)
        records.data(added=[{"artist": "Air"}])
        assert records.result(0) == 1
    print("after")
    out, err = capfd.readouterr()
    assert err == "for people\nfrom a program\n"
    first, *lines, last, end = out.split("\n")
    assert (first, last, end) == ("before", "after", "")
    progress, song, *problems, result = map(json.loads, lines)
    assert progress == {"v": 1, "type": "progress", "step": "lookup", "path": names[0], "done": None, "total": None}
    assert (song["path"], song["done"], song["total"]) == (names[1], 1, 2)
    assert problems == [{"v": 1, "type": "problem", "problem": "no cover", "path": name, "text": name} for name in names[2:]]
    assert os.fsencode(problems[1]["path"]) == b"/m/\xe8.flac"
    assert result == {"v": 1, "type": "result", "command": "import", "outcome": "problems", "code": 1, "problems": 3, "error": None,
                      "data": {"added": [{"artist": "Muse"}, {"artist": "Air"}], "skipped": [], "videos": [], "dry_run": False}}


@pytest.mark.parametrize(("arguments", "outcome", "code"), [
    ((0,), "ok", 0), ((1,), "failed", 1), ((1, "why"), "failed", 1), ((1, None, True), "declined", 1), ((130,), "stopped", 130)])
def test_outcomes(capfd, arguments, outcome, code):
    with records.recording("album remove", True):
        assert records.result(*arguments) == code
    [result] = written(capfd)
    assert (result["command"], result["outcome"], result["code"], result["problems"]) == ("album remove", outcome, code, 0)


def test_problems_count_without_json(capfd):
    with records.recording("check", False):
        records.progress("song", "a", 1, 1)
        records.problem("no cover", "a")
        assert records.result(0) == 1
    assert capfd.readouterr().out == ""


def test_unknown_records_and_fields_are_passed_over():
    assert records.read('{"v": 2, "type": "smell", "step": "x"}') is None
    assert records.read("Matching releases...") is None and records.read("[1]") is None and records.read(b"\xe8") is None
    assert records.read(b'{"v": 1, "type": "progress", "step": "gain", "path": "/a", "new": 1}')["step"] == "gain"


def test_the_step_that_counts():
    for steps, last in ((("lookup", "gain", "done", "unchanged"), "done"), (("lookup", "failed"), "failed"),
                        (("skip", "failed"), "skip"), (("unchanged", "lookup"), "lookup"), (("found", "done"), "done")):
        now = ""
        for step in steps:
            now = records.later(now, step)
        assert now == last


def test_lines_of_two_processes_never_mix(capfd):
    long = "x" * 200_000  # Longer than a pipe takes at once.
    child = """
from groovedex import records
records.join()
for number in range(20):
    records.progress("gain", "x" * 200_000)
print("text of beets")
"""
    with records.recording("import", True):
        threads = [threading.Thread(target=lambda: [records.progress("files", long) for _ in range(5)]) for _ in range(3)]
        for thread in threads:
            thread.start()
        assert config.run_beets([sys.executable, "-c", child]) == 0
        for thread in threads:
            thread.join()
    found = written(capfd)
    assert sorted(record["step"] for record in found) == ["files"] * 15 + ["gain"] * 20


def test_work_goes_on_when_the_reader_is_gone(tmp_path):
    script = f"""
import sys, time
from pathlib import Path
from groovedex import records
with records.recording("import", True):
    records.progress("lookup", "/a")
    sys.stdin.readline()
    for _ in range(3):
        records.progress("gain", "/a")
    Path({str(tmp_path / "done")!r}).touch()
    raise SystemExit(records.result(0))
"""
    run = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert json.loads(run.stdout.readline())["step"] == "lookup"
    run.stdout.close()
    run.stdin.write("\n")
    run.stdin.close()
    assert run.wait(20) == 0 and (tmp_path / "done").exists() and run.stderr.read() == ""
    run.stderr.close()


def test_no_secret_in_a_record(tmp_path, monkeypatch, capfd):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    config.save_user_settings({"slskd_key": "s3cret-key"})
    config.user_setting("slskd_key")
    with records.recording("download", True):
        records.problem("service", None, "refused: X-API-Key s3cret-key")
        records.result(1, "s3cret-key?")
    assert "s3cret" not in capfd.readouterr().out
