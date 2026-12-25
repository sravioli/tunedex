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
    "tool list") for name in beets tunedex; do [ ! -e "$HOME/old-$name" ] || echo "$name v1.0"; done;;
    "tool uninstall") rm "$HOME/old-$3" "$HOME/.local/bin/beet";;
    "tool install")
        [ ! -e "$HOME/offline" ] || exit 2
        while [ "$1" != --constraints ]; do shift; done; cp "$2" "$HOME/constraints.txt"
        for name in groovedex beet; do
            rm -f "$HOME/.local/bin/$name"
            printf '#!/bin/sh\necho "$*" >>"$HOME/groovedex.txt"\n' >"$HOME/.local/bin/$name"; chmod +x "$HOME/.local/bin/$name"
        done;;
esac
'''


@pytest.fixture
def home():
    home = Path(os.environ["HOME"])
    (home / "bin").mkdir()
    (home / "bin" / "uv").write_text(UV)
    (home / "bin" / "uv").chmod(0o755)
    for name, answer in {"pgrep": '[ ! -e "$HOME/running" ] || echo "1 /bin/tunedex ui"; [ -e "$HOME/running" ]',
                         "systemctl": 'echo "$*" >>"$HOME/systemctl.txt"'}.items():
        (home / "bin" / name).write_text(f"#!/bin/sh\n{answer}\n")
        (home / "bin" / name).chmod(0o755)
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
    (commands / "groovedex").symlink_to("/bin/true")
    (commands / "organize-music").symlink_to("/bin/true")
    (home / "old-beets").touch()
    (home / "offline").touch()
    assert install(home) == 2
    assert (commands / "groovedex").is_symlink() and (commands / "organize-music").is_symlink()
    assert "uninstall" not in (home / "uv.txt").read_text()


def test_earlier_installations_go_once_the_new_one_works(home):
    commands = home / ".local" / "bin"
    (commands / "organize-music").symlink_to("/bin/true")
    (commands / "beet").touch()
    (home / "old-beets").touch()
    assert install(home) == 0
    assert not (commands / "organize-music").is_symlink()
    assert (commands / "beet").read_text() == (commands / "groovedex").read_text() != ""


@pytest.fixture
def tunedex(home):
    """An installation from before the new name, with the automatic import on."""
    data, config, units = home / ".local/share/tunedex", home / ".config/tunedex", home / ".config/systemd/user"
    for folder in (data, config, units):
        folder.mkdir(parents=True)
    (data / "beets-1.db").write_text("songs")
    (data / "beets-1.yaml").write_text(f'library: "{data}/beets-1.db"\ndirectory: "/music/tunedex"\n')
    (config / "config.toml").write_text('library = "/music/tunedex"\n')
    for kind in ("timer", "service"):
        (units / f"tunedex-auto.{kind}").touch()
    (home / "old-tunedex").touch()
    return home


def test_the_folders_of_tunedex_move(tunedex):
    assert install(tunedex) == 0
    data = tunedex / ".local/share/groovedex"
    assert (data / "beets-1.db").read_text() == "songs"
    assert (data / "beets-1.yaml").read_text() == f'library: "{data}/beets-1.db"\ndirectory: "/music/tunedex"\n'
    assert (tunedex / ".config/groovedex/config.toml").read_text() == 'library = "/music/tunedex"\n'
    assert not data.with_name("tunedex").exists() and not (tunedex / ".config/tunedex").exists()
    assert (tunedex / ".local/bin/beet").exists() and not (tunedex / "old-tunedex").exists()
    assert "disable --now tunedex-auto.timer" in (tunedex / "systemctl.txt").read_text()
    assert not list((tunedex / ".config/systemd/user").iterdir())
    assert (tunedex / "groovedex.txt").read_text() == "auto --on\n"
    assert install(tunedex) == 0  # Again: nothing is left to move.


@pytest.mark.parametrize("obstacle", ["running", ".local/share/groovedex", ".config/groovedex", "offline"])
def test_the_folders_of_tunedex_stay_if_they_cannot_move(tunedex, obstacle):
    (tunedex / obstacle).mkdir()
    assert install(tunedex) != 0
    assert (tunedex / ".local/share/tunedex/beets-1.db").exists() and (tunedex / ".config/tunedex/config.toml").exists()
    assert (tunedex / ".config/systemd/user/tunedex-auto.timer").exists() and (tunedex / "old-tunedex").exists()
