"""`tunedex album matches`, each time as a process of its own: beets keeps its settings and plugins in globals."""

import json
import shutil
import subprocess
import sys

import pytest
from test_tunedex import noise

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
MUSICBRAINZ = """
import sys
from beets import metadata_plugins
from beets.autotag.hooks import AlbumInfo, TrackInfo
def candidates(items, artist, album, *_):
    print("asked for", artist, album)  # beets and its plugins print too: that is no record.
    if album != "Nothing":
        yield AlbumInfo([TrackInfo(title=t, index=n, length=1.0) for n, t in enumerate(("One", "Two"), 1)], album=album, album_id="R", artist=artist, year=2001)
metadata_plugins.candidates = candidates
"""
# The network is not there. beets tries six times: without its pauses of half a minute in all.
NO_NETWORK = "from urllib3.util.retry import Retry\nRetry.sleep = lambda *_: None\n"
MAIN = "import sys; from tunedex.cli import main; sys.exit(main())"


def matches(*arguments, script=MUSICBRAINZ):
    done = subprocess.run([sys.executable, "-c", script + MAIN, "album", "matches", *map(str, arguments), "--json"],
                          capture_output=True, text=True, timeout=60, check=False)
    records = [json.loads(line) for line in done.stdout.splitlines()]
    return done.returncode, records[-1] if records else None, done.stderr


def test_matches_of_a_folder(tmp_path):
    noise(tmp_path / "in/Alb/1.flac", title="One", track=1, album="Alb")
    noise(tmp_path / "in/More/2.flac", title="Other", track=5, album="Alb")
    library = f"--library={tmp_path / 'lib'}"
    code, result, err = matches(tmp_path / "in/Alb", library)
    [match] = result["data"]["matches"]
    assert code == 0 and result["command"] == "album matches", err
    assert (match["release"], match["album"], match["missing"], match["total"], match["year"]) == ("R", "Alb", ["2. Two"], 2, 2001)
    assert [track["file"] for track in match["tracks"]] == ["One"]
    code, result, _ = matches(tmp_path / "in/Alb", tmp_path / "in/More", library, "--artist=-dash", "--album=Else")  # Together, and by other names.
    [match] = result["data"]["matches"]
    assert (match["artist"], match["album"], len(match["tracks"]) + len(match["extra"])) == ("-dash", "Else", 2)
    code, result, _ = matches(tmp_path / "in/Alb", library, "--album=Nothing")
    assert (code, result["outcome"], result["data"]) == (0, "ok", {"matches": []})
    assert not (tmp_path / "lib").exists()  # It changes nothing.


def test_no_answer_is_not_an_empty_list(tmp_path):
    noise(tmp_path / "in/Alb/1.flac", title="One", track=1, album="Alb")
    code, result, err = matches(tmp_path / "in/Alb", f"--library={tmp_path / 'lib'}", script=NO_NETWORK)
    assert (code, result["outcome"]) == (1, "failed") and "did not answer" in result["error"], err


def test_wrong_folders(tmp_path):
    (tmp_path / "empty").mkdir()
    for folder in ("gone", "empty"):
        code, result, err = matches(tmp_path / folder, f"--library={tmp_path / 'lib'}")
        assert code == 2 and result is None and ("no such directory" if folder == "gone" else "no readable audio") in err
