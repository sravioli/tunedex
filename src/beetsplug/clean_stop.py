"""Let Ctrl+C stop an import while the loudness is measured, and let a stop by the system be like Ctrl+C.

The replaygain plugin sets its own handler for Ctrl+C, which swallows it: beets then
imports all other albums and never exits, and tunedex waits for it with the import lock.
SIGTERM (systemd, a shutdown) and SIGHUP would kill beets in the middle of a file.
"""

from __future__ import annotations

import signal

from beets import plugins
from beets.plugins import BeetsPlugin

SYSTEM_STOPS = (signal.SIGTERM, signal.SIGHUP)


class CleanStopPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        self.register_listener("pluginload", self.watch)

    def watch(self) -> None:
        gain = next((plugin for plugin in plugins.find_plugins() if plugin.name == "replaygain"), None)

        def stop(number: int, _) -> None:
            if number != signal.SIGINT:  # systemd and tunedex both send it: once is enough.
                for name in SYSTEM_STOPS:
                    signal.signal(name, signal.SIG_IGN)
            if gain is not None and gain.pool is not None:
                gain.exc_watcher._stopevent.set()  # Its thread would keep the process alive.
            raise KeyboardInterrupt

        for name in SYSTEM_STOPS:
            if signal.getsignal(name) != signal.SIG_IGN:  # nohup
                signal.signal(name, stop)
        if gain is None:
            return
        open_pool = gain.open_pool

        def opened(threads: int) -> None:
            open_pool(threads)
            signal.signal(signal.SIGINT, stop)
        gain.open_pool = opened
