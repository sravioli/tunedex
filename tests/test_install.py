"""install.sh, with a made-up uv."""

import os
import subprocess
from pathlib import Path

import pytest

INSTALL = Path(__file__).parents[1] / "install.sh"
UV = r'''#!/bin/sh
echo "$*" >>"$HOME/uv.txt"
case "$1 $2" in
    "export "*) while [ "$1" != --output-file ]; do shift; done; echo "beets==2.15.0" >"$2";;
    "tool list") [ ! -e "$HOME/old-beets" ] || echo "beets v1.0";;
    "tool uninstall") rm "$HOME/old-beets" "$HOME/.local/bin/beet";;
    "tool install")
        [ ! -e "$HOME/offline" ] || exit 2
        while [ "$1" != --constraints ]; do shift; done; cp "$2" "$HOME/constraints.txt"
        for name in tunedex beet; do echo new >"$HOME/.local/bin/$name"; done;;
esac
'''


@pytest.fixture
def home():
    home = Path(os.environ["HOME"])
    (home / "bin").mkdir()
    (home / "bin" / "uv").write_text(UV)
    (home / "bin" / "uv").chmod(0o755)
    (home / ".local" / "bin").mkdir(parents=True)
    return home


def install(home):
    return subprocess.run([str(INSTALL)], capture_output=True, text=True, env={
        "HOME": str(home), "PATH": f"{home}/bin:/usr/bin:/bin"}).returncode


def test_the_tested_versions_are_installed(home):
    assert install(home) == 0
    assert (home / "constraints.txt").read_text() == "beets==2.15.0\n"


def test_a_failed_installation_leaves_the_command(home):
    commands = home / ".local" / "bin"
    (commands / "tunedex").symlink_to("/bin/true")
    (commands / "organize-music").symlink_to("/bin/true")
    (home / "old-beets").touch()
    (home / "offline").touch()
    assert install(home) == 2
    assert (commands / "tunedex").is_symlink() and (commands / "organize-music").is_symlink()
    assert "uninstall" not in (home / "uv.txt").read_text()


def test_earlier_installations_go_once_the_new_one_works(home):
    commands = home / ".local" / "bin"
    (commands / "organize-music").symlink_to("/bin/true")
    (commands / "beet").touch()
    (home / "old-beets").touch()
    assert install(home) == 0
    assert not (commands / "organize-music").is_symlink()
    assert (commands / "beet").read_text() == (commands / "tunedex").read_text() == "new\n"
