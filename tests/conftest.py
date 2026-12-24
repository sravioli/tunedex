"""Every test gets settings and data folders of its own, never those of the person who runs it."""

import os
import tempfile

import pytest

# Before tunedex is imported: config.CONFIG_PATH is set then.
_settings = tempfile.TemporaryDirectory(prefix="tunedex-tests-")
os.environ["XDG_CONFIG_HOME"] = _settings.name


@pytest.fixture(autouse=True)
def own_folders(tmp_path_factory, monkeypatch):
    folder = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("XDG_DATA_HOME", str(folder / "data"))
    monkeypatch.setenv("BEETSDIR", str(folder / "beets"))
    (folder / "beets").mkdir()
