"""What runs tunedex without a person: qbittorrent-hook.sh and the systemd timer."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tunedex import auto, cli, config, discography, notify, strays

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
    command = Path(os.environ["HOME"], ".local/bin/tunedex")
    command.parent.mkdir(parents=True)
    command.write_text(f"#!{sys.executable}\nimport sys\nfrom tunedex.cli import main\nsys.exit(main())\n")
    command.chmod(0o755)
    settings = Path(os.environ["HOME"], "settings/tunedex/config.toml")  # A process reads its own.
    settings.parent.mkdir(parents=True)
    return settings


def test_the_hook_imports_without_a_question(tmp_path, installed, calls):
    download, root = tmp_path / "in/Album", tmp_path / "lib"
    download.mkdir(parents=True)
    (download / "1.flac").write_bytes(b"not music")
    root.mkdir()
    installed.write_text(f'library = "{root}"\n')
    env = os.environ | {"XDG_CONFIG_HOME": str(installed.parents[1])}
    log = Path(os.environ["XDG_DATA_HOME"], "tunedex/hook.log")

    def hook(category: str, content: Path) -> int:
        return subprocess.run([str(HOOK), category, str(content)], env=env, stdin=subprocess.DEVNULL, timeout=60).returncode
    assert hook("films", download) == 0 and not log.exists()
    assert hook("music", download / "1.flac") == 0
    assert "single-file torrent" in log.read_text()
    assert hook("music", download) == 0
    assert "Albums found: 1" in log.read_text() and "--auto: strong matches are applied" in log.read_text()
    assert [call for call in calls() if call.startswith("notify-send")] == [
        "notify-send --app-name=tunedex tunedex 1 folder not imported: choose the match in tunedex ui"]


def test_the_timer(tmp_path, monkeypatch):
    root, source, (one, two, hidden) = settings(tmp_path, monkeypatch, "One", "Two", "Hidden")
    db, order, now = config.organizer_library_db(root), [], time.time()
    discography.set_hidden(db, {str(hidden)}, True)
    monkeypatch.setattr(discography, "repair", lambda library, library_db, sources: order.append(("repair", library, sources)))
    monkeypatch.setattr(auto, "import_and_notify", lambda sources, destination, folders, args, *_: order.append(
        ("import", sources, destination, folders, args.auto, args.dry_run, args.force)) or 0)
    monkeypatch.setattr(sys, "argv", ["tunedex", "auto"])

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
    monkeypatch.setattr(sys, "argv", ["tunedex", "auto"])
    assert not cli.main()
    assert "slskd does not answer" in capsys.readouterr().err
