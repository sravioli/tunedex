"""What runs groovedex without a person: qbittorrent-hook.sh and the systemd timer."""

import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from beets.library import Item, Library
from test_groovedex import flac

from groovedex import auto, backup, cli, config, discography, importer, notify, replaced, strays

HOOK = Path(__file__).parents[1] / "qbittorrent-hook.sh"


def settings(tmp_path, monkeypatch, *folders: str) -> tuple[Path, Path, list[Path]]:
    """A new library, a source with these album folders, and settings that name both."""
    root, source = tmp_path / "lib", tmp_path / "in"
    paths = [source / "Artist" / name for name in folders]
    for path in paths:
        path.mkdir(parents=True)
        (path / "1.flac").touch()
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    monkeypatch.setattr(cli, "CONFIG_PATH", tmp_path / "config.toml")
    config.save_user_settings({"library": str(root), "source": str(source), "slskd_key": "k"})
    return root, source, paths


@pytest.fixture
def installed():
    """The command where install.sh puts it."""
    command = Path(os.environ["HOME"], ".local/bin/groovedex")
    command.parent.mkdir(parents=True)
    command.write_text(f"#!{sys.executable}\nimport sys\nfrom groovedex.cli import main\nsys.exit(main())\n")
    command.chmod(0o755)
    settings = Path(os.environ["HOME"], "settings/groovedex/config.toml")  # A process reads its own.
    settings.parent.mkdir(parents=True)
    return settings


def test_the_hook_imports_without_a_question(tmp_path, installed, calls):
    download, root = tmp_path / "in/Album", tmp_path / "lib"
    download.mkdir(parents=True)
    (download / "1.flac").write_bytes(b"not music")
    root.mkdir()
    installed.write_text(f'library = "{root}"\n')
    env = os.environ | {"XDG_CONFIG_HOME": str(installed.parents[1])}
    log = Path(os.environ["XDG_DATA_HOME"], "groovedex/hook.log")

    def hook(category: str, content: Path) -> int:
        return subprocess.run([str(HOOK), category, str(content)], env=env, stdin=subprocess.DEVNULL, timeout=60).returncode
    assert hook("films", download) == 0 and not log.exists()
    assert hook("music", download / "1.flac") == 0
    assert "single-file torrent" in log.read_text()
    assert hook("music", download) == 0
    assert "Albums found: 1" in log.read_text() and "--auto: strong matches are applied" in log.read_text()
    assert [call for call in calls() if call.startswith("notify-send")] == [
        "notify-send --app-name=groovedex groovedex 1 folder not imported: see the Inbox in groovedex ui"]


def test_the_timer(tmp_path, monkeypatch):
    root, source, (one, two, hidden) = settings(tmp_path, monkeypatch, "One", "Two", "Hidden")
    db, order, now = config.organizer_library_db(root), [], time.time()
    discography.set_hidden(db, {str(hidden)}, True)
    monkeypatch.setattr(discography, "repair", lambda library, library_db, sources: order.append(("repair", library, sources)))
    monkeypatch.setattr(auto, "import_and_notify", lambda sources, destination, folders, args, *_: order.append(
        ("import", sources, destination, folders, args.auto, args.dry_run, args.force)) or 0)
    monkeypatch.setattr(sys, "argv", ["groovedex", "auto"])

    def look(later: float) -> list:
        order.clear()
        monkeypatch.setattr(auto.time, "time", lambda: now + later)
        assert not cli.main()
        return order[1:] if order and order[0] == ("repair", root, [source]) else ["no repair first"]
    assert look(0) == []  # A file came a moment ago.
    imported = [("import", [source], root, [one, two], True, False, False)]
    assert look(auto.QUIET + 60) == imported
    os.utime(strays_record := auto.record_path(db), (now, now))
    assert look(auto.QUIET + 120) == []  # Tried, and no sure match.
    assert set(strays.read_contents(strays_record)) == {str(one), str(two)}
    assert look(auto.RETRY + 60) == imported


def test_the_timer_goes_on_when_slskd_is_off(tmp_path, monkeypatch, capsys):
    settings(tmp_path, monkeypatch, "One")

    def off(*_):
        raise discography.SlskdError("slskd does not answer")
    monkeypatch.setattr(discography, "repair", off)
    monkeypatch.setattr(auto, "QUIET", -5)
    monkeypatch.setattr(notify, "run_import", lambda *_: 0)
    monkeypatch.setattr(sys, "argv", ["groovedex", "auto"])
    assert not cli.main()
    assert "slskd does not answer" in capsys.readouterr().err


# The unit that 0.4.0 wrote, on a computer that was only updated since (SC-007).
UNIT_OF_0_4_0 = """[Unit]
Description=Import new music into the groovedex library

[Service]
Type=oneshot
Nice=10
Environment=PYTHONUNBUFFERED=1
ExecStart="{command}" auto
"""


def test_the_unit_of_0_4_0_still_imports(tmp_path, installed, calls):
    song, root = tmp_path / "in/Artist/Album/1.flac", tmp_path / "lib"
    song.parent.mkdir(parents=True)
    song.write_bytes(b"not music")
    installed.write_text(f'library = "{root}"\nsource = "{tmp_path / "in"}"\n')
    command = Path(os.environ["HOME"], ".local/bin/groovedex")
    command.write_text(command.read_text().replace("sys.exit(", "from groovedex import auto\nauto.QUIET = -5\nsys.exit("))  # The file is new.
    unit = UNIT_OF_0_4_0.format(command=command)
    line = re.search(r"^ExecStart=(.+)$", unit, re.MULTILINE)[1]
    env = os.environ | dict([re.search(r"^Environment=(.+)$", unit, re.MULTILINE)[1].split("=")]) | {"XDG_CONFIG_HOME": str(installed.parents[1])}

    def look() -> subprocess.CompletedProcess:
        return subprocess.run(shlex.split(line), env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    first = look()
    assert "Albums found: 1" in first.stdout and "Traceback" not in first.stderr, first
    assert len([call for call in calls() if call.startswith("notify-send")]) == 1
    second = look()  # Tried, and nothing new.
    assert (second.returncode, second.stdout, second.stderr) == (0, "", "")


@pytest.mark.parametrize("command", ["import {tmp}/in --as-is", "album remove {tmp}/lib/Muse/Showbiz --yes", "dedupe --yes --no-fingerprint", "lyrics",
                                     "backup --restore {tmp}/b.zip", "replaced --restore Old", "download --from {tmp}/list.csv"])
def test_a_command_says_that_it_waits(tmp_path, command):
    """Another command, or a task of the page, has the library."""
    root, song = tmp_path / "lib", tmp_path / "lib/Muse/Showbiz/1.flac"
    for path in (song, tmp_path / "in/Artist/Album/1.flac"):
        path.parent.mkdir(parents=True)
        path.touch()
    db = config.organizer_library_db(root)
    Library(str(db), directory=str(root)).add_album([Item(title="Uno", artist="Muse", album="Showbiz", albumartist="Muse", length=200.0, path=os.fsencode(song))])
    (old := replaced.replaced_dir(db) / "Old/1.flac").parent.mkdir(parents=True)
    flac(old, 44100, title="Old", track=1)
    (tmp_path / "list.csv").write_text('"Track Name","Artist Name(s)","Album Name"\n"Fillip","Muse","Showbiz"\n')
    backup.create(root, db, tmp_path / "b.zip")
    config.save_user_settings({"library": str(root), "slskd_key": "k", "slskd_url": "http://127.0.0.1:9"})
    with importer.wait_for_lock(config.organizer_data_dir()), discography.locked(db):
        run = subprocess.Popen([sys.executable, "-u", "-c", "import sys; from groovedex.cli import main; sys.exit(main())", *command.format(tmp=tmp_path).split()],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        said, alarm = [], threading.Timer(20, run.kill)
        alarm.start()
        while (line := run.stdout.readline()) and "Waiting for another" not in line:
            said.append(line)
        assert line, said
        time.sleep(0.2)
        assert run.poll() is None
    said.append(run.communicate(timeout=40)[0])
    alarm.cancel()
    assert run.returncode in (0, 1) and "Traceback" not in "".join(said), said


def test_a_repair_leaves_the_downloads_to_the_other_one(tmp_path, monkeypatch, capsys):
    """It does not wait: the page and the timer start it again and again, and it would hold up what the person asks for."""
    root, source, _ = settings(tmp_path, monkeypatch)
    db = config.organizer_library_db(root)
    monkeypatch.setattr(discography, "look_again", lambda _: {"x": {}})
    with discography.locked(db):
        assert discography.repair(root, db, [source]) == 0
    assert "Another groovedex task downloads now" in capsys.readouterr().out
