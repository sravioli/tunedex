"""The settings file and the folders of tunedex."""

import json
import os
import subprocess
import sys

import pytest

from tunedex import config

PATHS = """
import json
from tunedex import auto, config
print(json.dumps([str(config.CONFIG_PATH), str(config.organizer_data_dir()), str(auto.unit_dir())]))
"""


@pytest.mark.parametrize("own", [False, True])
def test_folders_of_settings_data_and_units(tmp_path, own):
    unset = ("XDG_CONFIG_HOME", "XDG_DATA_HOME")
    env = {name: value for name, value in os.environ.items() if name not in unset} | {"HOME": str(tmp_path)}
    settings, data = (tmp_path / "s", tmp_path / "d") if own else (tmp_path / ".config", tmp_path / ".local" / "share")
    if own:
        env |= {"XDG_CONFIG_HOME": str(settings), "XDG_DATA_HOME": str(data)}
    result = subprocess.run([sys.executable, "-c", PATHS], env=env, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [
        str(settings / "tunedex" / "config.toml"), str(data / "tunedex"), str(settings / "systemd" / "user")]


def test_comments_of_the_settings_stay(tmp_path, monkeypatch):
    path = tmp_path / "dotfiles.toml"
    (tmp_path / "config.toml").symlink_to(path)
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    path.write_text("""# top
"library" = "/a"  # the good one
source = [
  "/x",  # torrents
  # the other disk
  "/y",  # vinyl
]

[mine]
library = "no"  # not ours
""")
    path.chmod(0o644)
    config.save_user_settings({"library": "/ü", "source": ["/y", "/z"], "keep": "clean"})
    assert (tmp_path / "config.toml").is_symlink() and path.stat().st_mode & 0o777 == 0o644
    text = path.read_text()
    for kept in ("# top", '"library" = "/ü"  # the good one', "# the other disk", '"/y",  # vinyl', 'library = "no"  # not ours'):
        assert kept in text
    assert config.user_setting("keep") == "clean" and [str(folder) for folder in config.user_sources()] == ["/y", "/z"]
    config.save_user_settings({"source": ["/z", "/y"], "slskd_key": "secret"})
    assert [str(folder) for folder in config.user_sources()] == ["/z", "/y"] and path.stat().st_mode & 0o777 == 0o600
