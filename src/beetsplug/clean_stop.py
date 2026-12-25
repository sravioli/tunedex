"""Let Ctrl+C and an error end an import while the loudness is measured, and let a stop by the system be like Ctrl+C.

The replaygain plugin sets its own handler for Ctrl+C, which swallows it: beets then
imports all other albums and never exits, and groovedex waits for it with the import lock.
Its thread also keeps beets alive after an error, such as a full disk.
SIGTERM (systemd, a shutdown) and SIGHUP would kill beets in the middle of a file.
"""

from __future__ import annotations

import os
import signal
from contextlib import suppress

from beets import plugins, util
from beets.plugins import BeetsPlugin

from beetsplug import replaygain

copy_file = util.copy


def copy_whole(path, dest, replace: bool = False) -> None:
    """beets would leave half of a song in the library when the disk is full."""
    new = not os.path.lexists(util.syspath(dest))
    try:
        copy_file(path, dest, replace)
    except BaseException:
        if new:
            with suppress(OSError):
                os.unlink(util.syspath(dest))
        raise


SYSTEM_STOPS = (signal.SIGTERM, signal.SIGHUP)


class Watcher(replaygain.ExceptionWatcher):
    """Ends with beets."""

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.daemon = True


class CleanStopPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        util.copy = copy_whole
        self.register_listener("pluginload", self.watch)

    def watch(self) -> None:
        gain = next((plugin for plugin in plugins.find_plugins() if plugin.name == "replaygain"), None)

        def stop(number: int, _) -> None:
            if number != signal.SIGINT:  # systemd and groovedex both send it: once is enough.
                for name in SYSTEM_STOPS:
                    signal.signal(name, signal.SIG_IGN)
            raise KeyboardInterrupt

        for name in SYSTEM_STOPS:
            if signal.getsignal(name) != signal.SIG_IGN:  # nohup
                signal.signal(name, stop)
        if gain is None:
            return
        replaygain.ExceptionWatcher = Watcher
        open_pool = gain.open_pool

        def opened(threads: int) -> None:
            open_pool(threads)
            signal.signal(signal.SIGINT, stop)
        gain.open_pool = opened
