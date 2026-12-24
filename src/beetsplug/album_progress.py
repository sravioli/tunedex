"""Say which step of the import each album is at (tunedex/records.py)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from beets import config, plugins
from beets.plugins import BeetsPlugin

from tunedex import records

STEPS = {"replaygain": "gain", "fetchart": "cover"}


def tell(task, step: str) -> None:
    if task.toppath:
        records.progress(step, os.fsdecode(task.toppath))


class AlbumProgressPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        records.join()
        self.register_listener("import_task_start", lambda session, task: tell(task, "lookup"))
        self.register_listener("import_task_choice", lambda session, task: tell(task, "skip" if task.skip else "matched"))
        self.register_listener("import_task_files", lambda session, task: tell(
            task, "done" if config["import"]["write"].get(bool) else "found"))
        self.register_listener("cli_exit", self.plan)
        self.register_listener("pluginload", self.watch_stages)
        # Loaded last: the files are written right after this stage.
        self.import_stages = [lambda session, task: tell(task, "files")]

    def watch_stages(self) -> None:
        def announced(step, stage):
            def run(session, task):
                tell(task, step)
                stage(session, task)
            return run
        for plugin in plugins.find_plugins():
            if step := STEPS.get(plugin.name):
                plugin.import_stages = [announced(step, stage) for stage in plugin.import_stages]

    @staticmethod
    def plan(lib) -> None:
        """After a preview, write where its albums would go: only beets with all its plugins knows."""
        if config["import"]["write"].get(bool):
            return
        albums = [(album, item) for album in lib.albums() if (item := album.items().get())]
        Path(os.fsdecode(lib.path)).with_suffix(".planned.json").write_text(json.dumps([
            {"artist": album.albumartist, "album": album.album, "folder": os.path.dirname(os.fsdecode(item.destination()))}
            for album, item in albums]))
