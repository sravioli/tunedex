"""Ctrl+C, `systemctl stop`, a shutdown and a closed terminal: each long command stops, says so, and can run again."""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from beets.library import Library
from mediafile import MediaFile
from test_groovedex import noise

from groovedex import config, records, replaced
from groovedex.pool import thread_pool

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
SLOW = """
import sys, time
from groovedex import check, cli, fingerprint, lyrics, missing, soulseek
def slow(answer):
    def function(*_, **__):
        print("at work", file=sys.stderr, flush=True)
        time.sleep(0.4)
        return answer
    return function
check.decode_error = slow(None)
fingerprint.similarity = slow(1.0)
lyrics.upgrade_track_lyrics = slow(("none", []))
soulseek.connect = lambda: type("Fake", (), {"transfers": staticmethod(lambda: [])})()
soulseek.ask = slow(True)
missing.leave_out = slow(("", []))
sys.exit(cli.main())
"""


@pytest.fixture
def library(tmp_path):
    from beets.library import Item
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    library = Library(str(db), directory=str(root))
    for album, titles in (("Alb", "ABCD"), ("Deluxe", "ABCDE")):
        folder = root / "Art" / album
        for number, title in enumerate(titles, 1):
            noise(folder / f"{number}.flac", title=title, track=number, album=album)
        library.add_album([Item.from_path(os.fsencode(path)) for path in sorted(folder.glob("*.flac"))])
    (tmp_path / "m.csv").write_text('"Track Name","Artist Name(s)","Album Name"\n' + "".join(f'"{n}","Muse","X"\n' for n in "FGHIJK"))
    return root, db


def start(script: str, *arguments) -> subprocess.Popen:
    # A group of its own, as the page starts it. Ctrl+C reaches all of it, the others only groovedex.
    return subprocess.Popen([sys.executable, "-c", script, *map(str, arguments), "--json"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)


def stop(run: subprocess.Popen, name: str) -> dict:
    """Send the signal, and return the last record."""
    number = getattr(signal, name)
    (os.killpg if name == "SIGINT" else os.kill)(run.pid, number)
    try:
        out, err = run.communicate(timeout=20)
    finally:
        if run.poll() is None:
            os.killpg(run.pid, signal.SIGKILL)
    *others, result = map(json.loads, out.splitlines())
    assert (run.returncode, result["type"], result["outcome"], result["code"]) == (130, "result", "stopped", 130), err
    assert "result" not in {record["type"] for record in others} and "Traceback" not in err
    return result


@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM", "SIGHUP"])
@pytest.mark.parametrize("command", ["check", "lyrics", "dedupe --yes", "download --from {csv}", "download --list -o {out}"])
def test_a_long_command_stops(tmp_path, library, name, command):
    root, db = library
    before = {path: path.read_bytes() for path in root.rglob("*.flac")}
    arguments = [word.format(csv=tmp_path / "m.csv", out=tmp_path / "out.csv") for word in command.split()]
    arguments += ["--library", root]
    run = start(SLOW, *arguments)
    while (line := run.stderr.readline()) and "at work" not in line:
        pass
    stop(run, name)
    assert len(Library(str(db), directory=str(root)).items()) == 9
    assert {path: path.read_bytes() for path in root.rglob("*.flac")} == before
    if "check" in command or "lyrics" in command:  # The others need a service, or remove an album.
        again = start(SLOW.replace("time.sleep(0.4)", ""), *arguments)
        out, err = again.communicate(timeout=30)
        assert json.loads(out.splitlines()[-1])["outcome"] in ("ok", "problems"), err


@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_an_import_stops_and_goes_on(tmp_path, name):
    # beets measures an album on each core: with many more albums than that, some are always left at the stop.
    root, source, count = tmp_path / "lib", tmp_path / "in", min(max(2 * os.cpu_count(), 32), 80)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=60:r=44100", "-metadata", "title=One", "-metadata", "artist=Art",
                    "-metadata", "album_artist=Art", "-metadata", "track=1", tmp_path / "one.flac"], check=True)
    for number in range(10, 10 + count):
        (folder := source / f"Art/A{number}").mkdir(parents=True)
        media = MediaFile(shutil.copy(tmp_path / "one.flac", folder / "1.flac"))
        media.album = f"Alb{number}"
        media.save()
    before = {path: path.read_bytes() for path in source.rglob("*.flac")}
    arguments = ("import", source, "--library", root, "--as-is", "--no-lyrics", "--no-check")
    main = "import sys; from groovedex.cli import main; sys.exit(main())"
    run = start(main, *arguments)
    while (line := run.stdout.readline()) and '"done"' not in line.partition('"path"')[0]:
        pass
    stopped = stop(run, name)
    assert {path: path.read_bytes() for path in source.rglob("*.flac")} == before
    db = config.organizer_library_db(root)

    def albums():
        return sorted(item.album for item in Library(str(db), directory=str(root)).items() if item.filepath.is_relative_to(root))
    first = albums()
    # Only what reached the library: beets has the other albums in its database by then.
    assert 1 <= len(first) < count and [album["album"] for album in stopped["data"]["added"]] == first
    assert len(list(root.rglob("*.flac"))) >= len(first)
    out, err = start(main, *arguments).communicate(timeout=60)
    result = json.loads(out.splitlines()[-1])
    assert result["outcome"] == "ok", err
    # They are new in this run, so it is the one that gets their lyrics and checks them.
    assert [album["album"] for album in result["data"]["added"]] == sorted(set(albums()) - set(first))
    assert albums() == [f"Alb{number}" for number in range(10, 10 + count)] and len(list(source.rglob("*.flac"))) == count
    known = {item.filepath for item in Library(str(db), directory=str(root)).items()}
    assert {path.name for path in set(root.rglob("*.flac")) - known} == set() and len(known) == count


def test_a_stop_between_the_copy_and_its_record(tmp_path):
    """The file is in the library, perhaps only half of it, and beets does not know: the next import must not put a second one next to it."""
    root, source = tmp_path / "lib", tmp_path / "in"
    noise(song := source / "Art/A/1.flac", title="One", track=1, album="Alb")
    main = "import sys; from groovedex.cli import main; sys.exit(main())"
    arguments = ("import", source, "--library", root, "--as-is", "--no-lyrics", "--no-check")
    assert start(main, *arguments).wait(60) == 0
    [copy] = root.rglob("*.flac")
    db = config.organizer_library_db(root)
    [item] = Library(str(db), directory=str(root)).items()
    item.path = os.fsencode(song)
    item.store()
    db.with_suffix(".state.pickle").unlink()  # The album was not finished.
    whole = copy.read_bytes()
    copy.write_bytes(whole[:5000])
    assert start(main, *arguments).wait(60) == 0
    assert list(root.rglob("*.flac")) == [copy] and copy.stat().st_size > 5000
    [item] = Library(str(db), directory=str(root)).items()
    assert item.filepath == copy
    # Nothing is deleted.
    [kept] = replaced.replaced_dir(db).rglob("*.flac")
    assert kept.read_bytes() == whole[:5000]


def test_a_stop_waits_until_the_pool_has_let_go_of_its_locks():
    """An exception in the middle of `submit` can leave a lock closed: `shutdown` then never ends."""
    went_on, handler = [], signal.getsignal(signal.SIGINT)

    def acquire(timeout):  # `submit` calls it, and has its locks then.
        signal.raise_signal(signal.SIGINT)
        went_on.append(True)
        return False
    with pytest.raises(KeyboardInterrupt), thread_pool(1) as pool:
        pool._idle_semaphore = SimpleNamespace(acquire=acquire, release=lambda: None)
        pool.submit(int)
        time.sleep(10)
        went_on.append("the stop was lost")
    assert went_on == [True] and signal.getsignal(signal.SIGINT) is handler


def test_a_stop_ends_the_wait_for_a_result():
    gate = threading.Event()
    with pytest.raises(KeyboardInterrupt), thread_pool(1) as pool:
        future = pool.submit(gate.wait, 30)
        threading.Timer(0.2, os.kill, [os.getpid(), signal.SIGINT]).start()  # Like a real one, it wakes the main thread.
        try:
            future.result()
        finally:
            waited = not future.done()
            gate.set()
    assert waited


def test_a_stop_while_a_record_is_written_is_not_lost(tmp_path):
    def submit(*_):
        lock = threading.Lock()
        with lock:
            lock.release()  # As below.
            raise KeyboardInterrupt
    channel = records.Channel(-1, str(tmp_path / "lock"))
    channel.writer.shutdown()
    channel.write({})  # After the end: nothing happens.
    channel.writer = SimpleNamespace(submit=submit)
    with pytest.raises(KeyboardInterrupt):
        channel.write({})


def test_a_stop_inside_a_lock_is_a_stop():
    lock = threading.Lock()
    with pytest.raises(KeyboardInterrupt), thread_pool(1), lock:
        lock.release()  # As Condition.wait does; the signal comes before it has the lock again.
        raise KeyboardInterrupt
