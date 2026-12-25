"""Leave videos out of an import that are named like a song: "Song.m4a" with a film in it.

beets would take their sound for the song. Loaded first, so no other plugin sees these files.
"""

from __future__ import annotations

from beets.plugins import BeetsPlugin

from groovedex.scan import is_video


class NoVideosPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        self.register_listener("import_task_created", self.leave_out)

    def leave_out(self, session, task):
        songs = [item for item in task.items if not is_video(item.filepath)]
        if len(songs) == len(task.items):
            return None  # beets goes on with the task as it is.
        task.items = songs
        return [task] if songs else []
