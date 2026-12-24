"""The settings file and the folders of tunedex."""

import json
import os
import subprocess
import sys

import pytest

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
