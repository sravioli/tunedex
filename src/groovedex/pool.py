"""A thread pool that stops cleanly on Ctrl+C and on errors."""

from __future__ import annotations

import signal
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

AGAIN = 0.005  # Seconds until a stop that came inside a lock is tried again.
_guarded = False


def _in_a_lock(frame) -> bool:
    """Whether an exception here could leave a lock of Python's pool closed for good."""
    waiting = frame is not None and frame.f_code is threading.Condition.wait.__code__  # It leaves its lock as it must be.
    while frame is not None:
        module = frame.f_globals.get("__name__")
        if module == "concurrent.futures.thread" or not waiting and module in ("threading", "concurrent.futures._base"):
            return True
        frame = frame.f_back
    return False


@contextmanager
def stops_outside_locks() -> Iterator[None]:
    """Ctrl+C and the other stops raise their exception a moment later if they come while the main thread has a lock of
    the pool. The lock would stay closed, and the workers and `shutdown` would wait for it forever."""
    global _guarded
    if _guarded or threading.current_thread() is not threading.main_thread():  # Only the main thread gets signals.
        yield
        return
    pending = None

    def stop(number, frame) -> None:
        nonlocal pending
        if _in_a_lock(frame):
            pending = number
            signal.setitimer(signal.ITIMER_REAL, AGAIN)
        else:
            pending = None
            before[number](number, frame)

    def again(_, frame) -> None:
        if pending is not None:
            stop(pending, frame)

    before = {number: handler for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP) if callable(handler := signal.getsignal(number))}
    alarm = signal.signal(signal.SIGALRM, again)
    _guarded = True
    try:
        for number in before:
            signal.signal(number, stop)
        yield
    except RuntimeError as exc:  # A stop inside `Condition.wait` can come out as "release unlocked lock".
        if isinstance(exc.__context__, KeyboardInterrupt):
            raise exc.__context__ from None
        raise
    finally:
        _guarded = False
        for number, handler in before.items():
            if signal.getsignal(number) is stop:  # A handler may have turned it off.
                signal.signal(number, handler)
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, alarm)
        if pending is not None:
            before[pending](pending, None)


@contextmanager
def thread_pool(workers: int) -> Iterator[ThreadPoolExecutor]:
    """On Ctrl+C, drop the queued tasks and wait for the running ones.

    A running task is never stopped halfway, so no file is left half-written.
    """
    with stops_outside_locks():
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
