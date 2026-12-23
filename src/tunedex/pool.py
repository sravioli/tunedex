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
    except KeyboardInterrupt:
        print("\nInterrupted: finishing the tracks in progress...", file=sys.stderr, flush=True)
        pool.shutdown(cancel_futures=True)
        raise
    except BaseException:  # Or the error would only show after all queued tasks.
        pool.shutdown(cancel_futures=True)
        raise
    pool.shutdown()
