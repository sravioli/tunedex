"""Tell the web page of tunedex which step of the import each album is at (tunedex/progress.py)."""

from __future__ import annotations

import os

from beets import config, plugins
from beets.plugins import BeetsPlugin

from tunedex.progress import report

STEPS = {"lyrics": "lyrics", "replaygain": "gain", "fetchart": "cover"}


def tell(task, step: str) -> None:
    if task.toppath:
        report(os.fsdecode(task.toppath), step)


class AlbumProgressPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        self.register_listener("import_task_start", lambda session, task: tell(task, "lookup"))
        self.register_listener("import_task_choice", lambda session, task: tell(task, "skip" if task.skip else "matched"))
        self.register_listener("import_task_files", lambda session, task: tell(
            task, "done" if config["import"]["write"].get(bool) else "found"))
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
