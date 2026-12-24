"""A thread pool that stops cleanly on Ctrl+C and on errors."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager


@contextmanager
def thread_pool(workers: int) -> Iterator[ThreadPoolExecutor]:
    """On Ctrl+C, drop the queued tasks and wait for the running ones.

    A running task is never stopped halfway, so no file is left half-written.
    """
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        yield pool
    except BaseException as exc:
        # A stop inside a lock of `threading` comes out as "RuntimeError: release unlocked lock".
        stopped = isinstance(exc, KeyboardInterrupt) or isinstance(exc.__context__, KeyboardInterrupt)
        if stopped:
            print("\nInterrupted: finishing the tracks in progress...", file=sys.stderr, flush=True)
        pool.shutdown(cancel_futures=True)  # Or an error would only show after all queued tasks.
        if stopped and not isinstance(exc, KeyboardInterrupt):
            raise KeyboardInterrupt from exc
        raise
    pool.shutdown()
