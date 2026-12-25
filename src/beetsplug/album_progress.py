"""Say which step of the import each album is at (groovedex/records.py), and which album MusicBrainz gave no answer for."""

from __future__ import annotations

import json
import os
from pathlib import Path

from beets import config, plugins
from beets.plugins import BeetsPlugin
from beetsplug._utils.musicbrainz import MusicBrainzAPI
from requests import RequestException

from groovedex import records

STEPS = {"replaygain": "gain", "fetchart": "cover"}


def tell(task, step: str) -> None:
    if task.toppath:
        records.progress(step, os.fsdecode(task.toppath))


class AlbumProgressPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        records.join()
        records.outlast_the_reader()
        self.asking = ""  # The album that is looked up: one at a time, but beets asks from other threads.
        self.watch_musicbrainz()
        self.register_listener("import_task_start", lambda session, task: setattr(self, "asking", os.fsdecode(task.toppath or b"")))
        self.register_listener("import_task_start", lambda session, task: tell(task, "lookup"))
        self.register_listener("import_task_choice", lambda session, task: tell(task, "skip" if task.skip else "matched"))
        self.register_listener("import_task_files", lambda session, task: tell(
            task, "done" if config["import"]["write"].get(bool) else "found"))
        self.register_listener("cli_exit", self.plan)
        self.register_listener("pluginload", self.watch_stages)
        # Loaded last: the files are written right after this stage.
        self.import_stages = [lambda session, task: tell(task, "files")]

    def watch_musicbrainz(self) -> None:
        """beets goes on without an answer, as if there was no match. Say it in the import log, for groovedex/importer.py."""
        request = MusicBrainzAPI.request

        def watched(api, *args, **options):
            try:
                return request(api, *args, **options)
            except RequestException as exc:
                status = getattr(exc.response, "status_code", 0)
                log = config["import"]["log"].get()
                if self.asking and log and (status == 429 or not 400 <= status < 500):  # Those are answers, such as "not found".
                    with open(log, "a", encoding="utf-8", errors="surrogateescape") as lines:
                        lines.write(f"noanswer {self.asking}\n")
                raise
        MusicBrainzAPI.request = watched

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
