"""Each action of the page does what a command does: the same files, the same database, the same records and the same end (SC-001, SC-002)."""

import http.server
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import urllib.error
import urllib.request
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from beets.library import Item, Library
from PIL import Image
from test_groovedex import noise

from groovedex import backup, cli, config, discography, discover, hires, ui

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
ID = "1c9f1380-2516-4fc9-a3e6-f9f61941d090"
SAVED = "2c9f1380-2516-4fc9-a3e6-f9f61941d090"

# The action of the page: (its request, the command that a person types). An action that needs a service fails in both ways alike.
ACTIONS = {
    "analyze": ({}, ["check", "--new-audio"]),
    "matches": ({"folders": ["{in}/New"]}, ["album", "matches", "{in}/New"]),
    "matches, also": ({"folders": ["{in}/New"], "also": ["bandcamp", "x"]}, ["album", "matches", "--also=bandcamp", "{in}/New"]),
    "settings": ({"library": "{lib}", "source": "{in}\n{more}", "old": "", "keep": "clean", "prefer_country": "gb,XE", "prefer_original": "yes", "slskd_url": "http://localhost:1", "genius_token": "key"},
                 ["config", "library={lib}", "source={in}", "source={more}", "old=", "keep=clean", "prefer_country=gb,XE", "prefer_original=yes", "slskd_url=http://localhost:1", "genius_token=-"]),
    "settings, automatic import": ({"auto": True}, ["auto", "--on"]),
    "settings, refused": ({"keep": "clean", "source": "/no/such"}, ["config", "keep=clean", "source=/no/such"]),
    "no-hires": ({"name": "Art - Alb", "recorded": True}, ["hi-res", "--hide", "Art - Alb"]),
    "no-hires, back": ({"name": "Art - Old", "recorded": False}, ["hi-res", "--show", "Art - Old"]),
    "hide-download": ({"id": "Art / Alb / Lost"}, ["download", "--hide", "Art / Alb / Lost"]),
    "hide-download, back": ({"id": "Art / Alb / Gone", "hide": False}, ["download", "--show", "Art / Alb / Gone"]),
    "hide-folders": ({"folders": ["{in}/New"], "hide": True}, ["inbox", "--hide", "{in}/New"]),
    "hide-folders, back": ({"folders": ["{in}/Hidden"], "hide": False}, ["inbox", "--show", "{in}/Hidden"]),
    "trash": ({"folders": ["{in}/New"]}, ["inbox", "--trash", "{in}/New", "--yes"]),
    "ok": ({"path": "{lib}/Art/Alb/1.flac", "ok": True}, ["check", "--fine", "{lib}/Art/Alb/1.flac"]),
    "ok, back": ({"path": "{lib}/Art/Deluxe/1.flac", "ok": False}, ["check", "--not-fine", "{lib}/Art/Deluxe/1.flac"]),
    "new": ({}, ["new"]),
    "suggest": ({}, ["discover"]),
    "hide-music": ({"kind": "release", "id": ID, "hide": True}, ["new", "--hide", ID]),
    "hide-music, saved": ({"kind": "saved", "id": SAVED, "hide": False}, ["discover", "--unsave", SAVED]),
    "hide-music, back": ({"kind": "artist", "id": ID, "hide": False}, ["discover", "--show", ID]),
    "run import": ({"folders": ["{in}/New"], "as-is": True, "no-lyrics": True},
                   ["import", "{in}", "--only", "{in}/New", "--as-is", "--no-lyrics", "--auto"]),
    "run import, by path": ({"path": "{else}", "as-is": True, "no-lyrics": True}, ["import", "{else}", "--as-is", "--no-lyrics", "--auto"]),
    "run import, by tags": ({"folders": ["{in}/New"], "as-is": True, "no-lyrics": True, "by-tags": True},
                            ["import", "{in}", "--only", "{in}/New", "--as-is", "--no-lyrics", "--auto", "--by-tags"]),
    "run import, again": ({"folders": ["{in}/New"], "as-is": True, "no-lyrics": True, "force": True},
                          ["import", "{in}", "--only", "{in}/New", "--as-is", "--no-lyrics", "--auto", "--force"]),
    "run check": ({}, ["check"]),
    "run missing": ({"no-fingerprint": True, "live": True, "m3u": True}, ["download", "--list", "--no-fingerprint", "--live", "--output", "{files}/missing.m3u8"]),
    "run dedupe": ({"no-fingerprint": True}, ["dedupe", "--dry-run", "--no-fingerprint"]),
    "run dedupe, remove": ({"folders": ["{lib}/Art/Alb"]}, ["dedupe", "--only", "{lib}/Art/Alb", "--yes", "--no-fingerprint"]),
    "run lyrics": ({}, ["lyrics"]),
    "run lyrics, dry-run": ({"dry-run": True}, ["lyrics", "--dry-run"]),
    "run tags": ({}, ["tags"]),
    "run tags, dry-run": ({"dry-run": True}, ["tags", "--dry-run"]),
    "run tags, album": ({"folder": "{lib}/Art/Alb"}, ["tags", "{lib}/Art/Alb"]),
    "run covers": ({}, ["covers"]),
    "run changed": ({}, ["tags", "--from-files"]),
    "run changed, yes": ({"yes": True}, ["tags", "--from-files", "--yes"]),
    "run edit": ({"folder": "{lib}/Art/Alb", "values": {"year": "1999", "genres": "Rock; Metal"}}, ["album", "edit", "{lib}/Art/Alb", "year=1999", "genres=Rock; Metal"]),
    "run edit, song": ({"folder": "{lib}/Art/Deluxe", "song": "1-2", "values": {"title": "New"}}, ["album", "edit", "{lib}/Art/Deluxe", "--song", "1-2", "title=New"]),
    "run cover": ({"folder": "{lib}/Art/Alb", "from": "{files}/mine.png"}, ["album", "cover", "{lib}/Art/Alb", "--from", "{files}/mine.png"]),
    "covers": ({"folder": "{lib}/Art/Alb"}, ["album", "cover", "{lib}/Art/Alb"]),
    "mark": ({"album": 1, "rating": 4}, ["mark", "{lib}/Art/Alb", "--rating", "4"]),
    "mark, heart": ({"album": 1, "favorite": True}, ["mark", "{lib}/Art/Alb", "--favorite"]),
    "run diff": ({"other": "{more}"}, ["diff", "{more}"]),
    "run playlist": ({"filename": "Mine.csv", "content": "{csv}"}, ["playlist", "{files}/Mine.csv"]),
    "run playlist, named": ({"filename": "Mine.csv", "content": "{csv}", "name": "Other"}, ["playlist", "{files}/Mine.csv", "--name", "Other"]),
    "run remove": ({"folder": "{lib}/Art/Alb"}, ["album", "remove", "{lib}/Art/Alb", "--yes"]),
    "run rematch": ({"folder": "{lib}/Art/Alb", "release": ID}, ["album", "rematch", "{lib}/Art/Alb", "--release", ID]),
    "run replaced, restore": ({"action": "restore", "paths": ["Art/Old/1.flac"]}, ["replaced", "--restore", "Art/Old/1.flac", "--yes"]),
    "run replaced, delete": ({"action": "delete", "paths": ["Art/Old/1.flac"]}, ["replaced", "--delete", "Art/Old/1.flac", "--yes"]),
    "run search": ({}, ["search", "", "--albums", "--output", "{files}/albums.csv"]),
    "run search, by field": ({"query": "-album:Alb"}, ["search", "--albums", "--output", "{files}/albums.csv", " -album:Alb"]),
    "run backup": ({}, ["backup"]),
    "run server": ({}, ["server"]),
    "run share": ({"where": "acoustid"}, ["share", "acoustid", "--yes"]),
    "run concert": ({"link": "https://example.org"}, ["playlist", "--concert=https://example.org"]),
    "run share, musicbrainz": ({"where": "musicbrainz"}, ["share", "musicbrainz", "--yes"]),
    "run lacking": ({"eps": True}, ["discography", "--all", "--eps"]),
    "run clear": ({}, ["inbox", "--clear", "--yes"]),
    "run clear, dry-run": ({"dry-run": True}, ["inbox", "--clear", "--dry-run"]),
    "run clean": ({}, ["check", "--clean", "--yes"]),
    "run clean, dry-run": ({"dry-run": True}, ["check", "--clean", "--dry-run"]),
    "run rule": ({"query": "title:Two", "name": "Mine"}, ["search", "title:Two", "--save", "Mine"]),
    "run mix": ({"minutes": "5", "rule": "title:Two", "name": "Mine"}, ["playlist", "--mix", "5", "--rule", "title:Two", "--name", "Mine"]),
    "run listens": ({}, ["listens"]),
    "run smart": ({}, ["playlist", "--smart"]),
    "run listenbrainz": ({"yes": True}, ["playlist", "--listenbrainz", "--yes"]),
    "run phone": ({}, ["phone"]),
    "run phone, dry-run": ({"dry-run": True}, ["phone", "--dry-run"]),
    "run backup, restore": ({"restore": "groovedex-backup-1.zip"}, ["backup", "--restore", "{files}/groovedex-backup-1.zip"]),
    "run backup, restore by path": ({"path": "{files}/groovedex-backup-1.zip"}, ["backup", "--restore", "{files}/groovedex-backup-1.zip"]),
    "run download": ({"songs": ["Art / Alb / Lost"]}, ["download", "--only", "Art / Alb / Lost"]),
    "run download, all": ({"songs": []}, ["download", "--from", "{files}/missing.csv"]),
    "run download, suspects": ({"suspects": True}, ["download", "--suspects"]),
    "run discography": ({"artist": ID, "albums": [ID]}, ["discography", ID, "--download", ID]),
    "run better": ({"folder": "{lib}/Art/Alb"}, ["album", "better", "{lib}/Art/Alb"]),
    "run repair": ({"albums": [ID]}, ["download", "--repair", "--only", ID]),
}
# Those that change nothing but a list that the page shows, and those that spec.md leaves to the page: its queue, Stop, and
# remembering the artist that was opened. `open`, `scans` and `translate`: playing, pictures and the translation are the page's own (FR-001). `run` and `queue` start the tools above. `slskd` is a question of `groovedex setup`, `playlist` one of `groovedex playlist --dry-run`.
OF_THE_PAGE = {"run", "queue", "stop", "artists", "discography", "picture", "editions", "listen", "songs", "playlist", "slskd", "open", "scans", "translate"}


def test_every_action_has_a_command():
    script = Path(ui.__file__).read_text()
    paths = set(re.findall(r'self\.path == "/api/([\w-]+)"', script.split("def do_POST")[1]))
    tools = {f"run {tool}" for tool in ("import", *ui.TOOLS)}
    assert (paths - OF_THE_PAGE) | tools == {name.split(",")[0] for name in ACTIONS}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A person with a library, a source, settings and records, in one folder that can be put back as it was."""
    place = tmp_path / "world"
    for name, folder in {"HOME": "home", "XDG_CONFIG_HOME": "config", "XDG_DATA_HOME": "data", "BEETSDIR": "beets"}.items():
        (place / folder).mkdir(parents=True)
        monkeypatch.setenv(name, str(place / folder))
    for module in (config, cli, ui):
        monkeypatch.setattr(module, "CONFIG_PATH", place / "config/groovedex/config.toml")
    for module in (config, backup, hires):
        monkeypatch.setattr(module, "NO_HIRES_PATH", place / "config/groovedex/no-hires.txt")
    # No network, so beets tries six times: without its pauses of half a minute in all. For each program that runs here.
    (tmp_path / "python").mkdir()
    (tmp_path / "python/sitecustomize.py").write_text("from urllib3.util.retry import Retry\nRetry.sleep = lambda *_: None\n")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "python"))
    root, source, more = place / "lib", place / "in", place / "more"
    db = config.organizer_library_db(root)
    db.parent.mkdir(parents=True, exist_ok=True)
    for name, titles in (("Alb", ["One"]), ("Deluxe", ["One", "Two"])):
        for number, title in enumerate(titles, 1):
            noise(root / f"Art/{name}/{number}.flac", title=title, track=number, album=name)
        Library(str(db), directory=str(root)).add_album([Item.from_path(os.fsencode(path)) for path in sorted((root / "Art" / name).glob("*.flac"))])
    (root / "Art/Alb/notes.txt").write_text("a leftover")
    noise(source / "New/1.flac", title="Three", track=1, album="New")
    noise(source / "Hidden/1.flac", title="Four", track=1, album="Hidden")
    more.mkdir()
    noise(place / "else/Far/1.flac", title="Five", track=1, album="Far")
    noise(db.with_suffix(".replaced") / "Art/Old/1.flac", title="Old", track=1, album="Old")
    (db.with_suffix(".replaced") / "record.json").write_text("{}")
    (place / "phone").mkdir()
    # Never a real phone that is connected to this computer.
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/adb").write_text("#!/bin/sh\necho 'List of devices attached'\n")
    (tmp_path / "bin/adb").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    config.save_user_settings({"library": str(root), "source": str(source), "phone": str(place / "phone"), "listenbrainz_user": "someone", "slskd_key": "k", "slskd_url": "http://127.0.0.1:9"})
    hires.record_no_hires(["Art - Old"], set())
    discography.set_hidden(db, {str(source / "Hidden"), "Art / Alb / Gone"}, True)
    with discover.changing(db) as known:
        known["releases"][ID] = {"title": "Soon", "kind": "Albums", "date": "2999-01-01", "artist": "Art", "artist_ids": [ID], "told": False}
        known["hidden"][ID] = {"kind": "artist", "name": "Art"}
        known["hidden"][SAVED] = {"kind": "saved", "name": "Later"}
    files = config.output_dir(db)
    files.mkdir()
    csv = '"Track Name","Artist Name(s)","Album Name","Duration (ms)"\n"Lost","Art","Alb","1000"\n'
    config.missing_list(db).write_text(csv)
    (files / "Mine.csv").write_text(csv)
    Image.new("RGB", (1000, 1000), "blue").save(files / "mine.png")
    config.verdicts_path(db).write_text(json.dumps({
        str(root / "Art/Alb/1.flac"): {"stamp": "s", "notes": ["stops at 16.0 kHz"], "ok": False, "limit": 0},
        str(root / "Art/Deluxe/1.flac"): {"stamp": "s", "notes": ["stops at 16.0 kHz"], "ok": True, "limit": 0}}))
    backup.run(root, db, files / "groovedex-backup-1.zip", None)
    shutil.copytree(place, tmp_path / "before")
    names = {"lib": root, "in": source, "more": more, "else": place / "else", "files": files, "csv": csv}

    def again():
        shutil.rmtree(place)
        shutil.copytree(tmp_path / "before", place)
        return db
    return place, names, again


def filled(value, names):
    if isinstance(value, str):
        return re.sub(r"\{(\w+)\}", lambda name: str(names[name[1]]), value)
    return {key: filled(one, names) for key, one in value.items()} if isinstance(value, dict) else [filled(one, names) for one in value] if isinstance(value, list) else value


TIMES = re.compile(r'\d{4}-\d\d-\d\d[-T ]\d{2}:?\d{2}:?\d{2}|\d\d:\d\d:\d\d|\d{10}\.\d+|(?<=": )\d{10}\b')
OF_THE_MOMENT = {"added", "mtime", "lyrics_updated"}


def rows_of(table: str) -> str:
    """beets saves the attributes of a song in any order, so neither that nor their number counts."""
    return f"SELECT entity_id, key, value FROM {table} ORDER BY entity_id, key" if table.endswith("_attributes") else f"SELECT * FROM {table}"


def look(place: Path) -> dict[str, object]:
    """All that is there, without the time when it was made."""
    found = {}
    for path in sorted(place.rglob("*")):
        name = TIMES.sub("TIME", str(path.relative_to(place)))
        if path.is_dir() or path.name.endswith((".lock", ".queue.json", "-wal", "-shm", "-journal", "calls.txt")) or "__pycache__" in name:
            continue
        data = path.read_bytes()
        if data.startswith(b"SQLite"):
            with closing(sqlite3.connect(path)) as database:
                database.row_factory = sqlite3.Row
                tables = [row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
                found[name] = {table: [{key: row[key] for key in row.keys() if key not in OF_THE_MOMENT} for row in database.execute(rows_of(table))]  # noqa: SIM118
                               for table in tables if "albums" in tables} or tables  # Else what is kept of MusicBrainz.
        elif path.suffix == ".json":
            found[name] = json.loads(TIMES.sub('"TIME"', data.decode()))
        elif path.suffix == ".zip":
            found[name] = zipfile.ZipFile(path).namelist()
        elif path.suffix == ".pickle":
            found[name] = "beets' record"
        elif path.suffix == ".flac":
            found[name] = data
        else:
            found[name] = TIMES.sub("TIME", data.decode(errors="replace"))
    return found


def page(names, name: str, body: dict) -> tuple[bool, str]:
    """Do it as the browser does. Returns whether it worked, and what the page says."""
    site = ui.Site(names["lib"], [names["in"]], None)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    server.RequestHandlerClass = ui.handler(site, server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    path, _, tool = name.split(",")[0].partition(" ")

    def post(path, body):
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/{path}", json.dumps(body).encode(), {"X-Groovedex": "1"})
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                return True, answer.read().decode()
        except urllib.error.HTTPError as exc:
            return False, json.loads(exc.read())["error"]
    try:
        if name == "run dedupe, remove":  # The person ticks an album of the list.
            post("run", {"tool": "dedupe", "no-fingerprint": True})
            site.job.thread.join(60)
        worked, said = post(path, body | ({"tool": tool} if tool else {}))
        if worked and site.job.thread:
            site.job.thread.join(60)
            worked, said = not site.job.failed, "\n".join([*site.job.lines, site.job.reason])
        return worked, said
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("name", ACTIONS)
def test_the_page_and_the_command_do_the_same(world, name):
    place, names, again = world
    body, words = filled(list(ACTIONS[name]), names)
    before = look(place)
    worked, said = page(names, name, body)
    by_page = look(place)
    again()
    done = subprocess.run([*ui.GROOVEDEX, *words, "--json"], input="key\n", capture_output=True, text=True, timeout=60, check=False)
    by_command = look(place)
    assert [path for path in sorted(by_page.keys() | by_command.keys()) if by_page.get(path) != by_command.get(path)] == [], said + done.stderr
    outcome = json.loads(done.stdout.splitlines()[-1])["outcome"] if done.stdout else "refused"
    assert worked == (outcome == "ok"), (outcome, said, done.stderr)
    changes = name not in ("matches", "matches, also", "suggest", "run listenbrainz", "run listens", "settings, refused", "run clear", "run clear, dry-run", "run check", "run dedupe", "run lyrics", "run lyrics, dry-run", "run tags", "run tags, dry-run", "run tags, album", "run diff", "run rematch",
                           "run clean, dry-run", "run server", "run concert", "run share", "run share, musicbrainz", "run lacking", "covers", "run covers", "run changed", "run changed, yes") and "download" not in name
    if changes and name.split()[-1] not in ("discography", "better", "repair", "missing", "import)"):
        assert by_page != before or name == "settings, automatic import", said
