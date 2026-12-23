"""Let Ctrl+C stop an import while the loudness is measured.

The replaygain plugin sets its own handler for Ctrl+C, which swallows it: beets then
imports all other albums and never exits, and tunedex waits for it with the import lock.
"""

from __future__ import annotations

import signal

from beets import plugins
from beets.plugins import BeetsPlugin


class CleanStopPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        self.register_listener("pluginload", self.watch)

    def watch(self) -> None:
        gain = next((plugin for plugin in plugins.find_plugins() if plugin.name == "replaygain"), None)
        if gain is None:
            return
        open_pool = gain.open_pool

        def stop(*_) -> None:
            if gain.pool is not None:
                gain.exc_watcher._stopevent.set()  # Its thread would keep the process alive.
            raise KeyboardInterrupt

        def opened(threads: int) -> None:
            open_pool(threads)
            signal.signal(signal.SIGINT, stop)
        gain.open_pool = opened
