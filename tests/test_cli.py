"""The command line: what each command takes, asks and answers."""

import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from beets.library import Item, Library

from tunedex import (
    albums,
    ask,
    auto,
    backup,
    cli,
    config,
    dedupe,
    diff,
    discography,
    hires,
    importer,
    inbox,
    matches,
    missing,
    playlist,
    soulseek,
    status,
    ui,
)

POSSIBLE = ask.possible
MAIN = "import sys; from tunedex.cli import main; sys.exit(main())"


def tunedex(*arguments, **options) -> subprocess.CompletedProcess:
    """Run a command as a real process without a terminal."""
    assert "ui" not in arguments or "--port=0" in arguments, "the person's page may run on the default port"
    return subprocess.run([sys.executable, "-c", MAIN, *map(str, arguments)],
                          **{"stdin": subprocess.DEVNULL, "capture_output": True, "text": True, "timeout": 60} | options)


@pytest.fixture
def places(tmp_path, monkeypatch):
    """A library with a database, a source with an album, and settings that name both."""
    root, source, other = tmp_path / "lib", tmp_path / "in", tmp_path / "other"
    for folder in (root / "Muse/1999 - Showbiz", source / "Muse/Showbiz", source / "Muse/Drones", other):
        folder.mkdir(parents=True)
    song = root / "Muse/1999 - Showbiz/01-01 - Uno.flac"
    for file in (song, source / "Muse/Showbiz/1.flac", source / "Muse/Drones/1.flac"):
        file.touch()
    Library(str(config.organizer_library_db(root)), directory=str(root)).add_album([Item(
        title="Uno", artist="Muse", album="Showbiz", albumartist="Muse", length=200.0, path=os.fsencode(song))])
    csv = tmp_path / "list.csv"
    csv.write_text('"Track Name","Artist Name(s)","Album Name"\n"Fillip","Muse","Showbiz"\n"Falling","Muse","Showbiz"\n')
    monkeypatch.setattr(ask, "possible", lambda: True)
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    monkeypatch.setattr(cli, "CONFIG_PATH", tmp_path / "config.toml")
    config.save_user_settings({"library": str(root), "source": str(source)})
    return {"lib": str(root), "in": str(source), "other": str(other), "csv": str(csv), "tmp": str(tmp_path),
            "album": str(song.parent), "ID": "0" * 8 + "-0000-0000-0000-" + "0" * 12}


@pytest.fixture
def ran(monkeypatch):
    """The functions behind the commands, which only write down their arguments."""
    found = []

    def watch(module, name, shown=None):
        original = getattr(module, name)

        def function(*args, **kwargs):
            bound = inspect.signature(original).bind(*args, **kwargs)
            bound.apply_defaults()
            options = bound.arguments.get("options")  # Those of an import.
            found.append((shown or name, dict(bound.arguments) | (vars(options) if options else {})))
            return name == "lyrics_pass"  # True: it worked. The others give an exit code.
        monkeypatch.setattr(module, name, function)
    for module, name, shown in (
            (importer, "run", "import"), (cli, "import_and_notify", "notify"), (cli, "run_check", "check"),
            (missing, "print_missing_tracks", "missing"), (soulseek, "run", "download"), (discography, "run", "discography"),
            (discography, "better", "better"), (discography, "repair", "repair"), (discography, "retry", "repair one"),
            (dedupe, "run", "dedupe"), (albums, "remove", "remove"), (albums, "rematch", "rematch"),
            (albums, "manage_replaced", "replaced"), (backup, "run", "backup"), (cli, "lyrics_pass", "lyrics"),
            (hires, "run", "hi-res"), (playlist, "run", "playlist"), (diff, "run", "diff"), (auto, "run", "auto"),
            (auto, "switch", "switch"), (ui, "run", "ui"), (cli, "analyze_new", "analyze"), (cli, "mark_fine", "fine"),
            (discography, "hide", "hide download"), (hires, "hide", "hide album"), (matches, "run", "matches"), (inbox, "show_list", "inbox"),
            (inbox, "hide", "hide folder"), (inbox, "trash", "trash"), (config, "run", "config"),
            (status, "run", "status")):
        watch(module, name, shown)
    return found


# Every form of 0.4.0: the command, the function that it runs, and what that must get. {names}: see `places`.
IMPORT = {"auto": False, "dry_run": False, "force": False, "fingerprint": False, "partial": False, "move": False,
          "no_lyrics": False, "no_check": False, "lyrics_jobs": 4}
FORMS = [
    ("import {in}", "import", IMPORT | {"destination": "{lib}", "sources": ["{in}"], "albums": ["{in}/Muse/Drones", "{in}/Muse/Showbiz"]}),
    ("import {in} {tmp}/new", "import", {"destination": "{tmp}/new"}),
    ("import {in} --auto", "import", {"auto": True}),
    ("import {in} --auto --notify", "notify", {"auto": True, "destination": "{lib}"}),
    ("import {in} --auto --notify --dry-run", "import", {"dry_run": True}),
    ("import {in} --dry-run", "import", {"dry_run": True}),
    ("import {in} --force --fingerprint --partial --move --no-lyrics --no-check --lyrics-jobs 2", "import",
     {"force": True, "fingerprint": True, "partial": True, "move": True, "no_lyrics": True, "no_check": True, "lyrics_jobs": 2}),
    ("import {in} --also {other}", "import", {"sources": ["{in}", "{other}"]}),
    ("import {in} --only {in}/Muse/Drones --only {in}/Muse/Showbiz", "import", {"albums": ["{in}/Muse/Drones", "{in}/Muse/Showbiz"]}),
    ("import {in}/Muse/Drones --release {ID}", "import", {"release": "{ID}"}),
    ("import {in} --only {in}/Muse/Drones --release {ID}", "import", {"release": "{ID}", "albums": ["{in}/Muse/Drones"]}),
    ("import {in}/Muse/Drones --as-is", "import", {"as_is": True}),
    ("retry", "import", IMPORT | {"destination": "{lib}", "albums": ["{in}/Muse/Drones"]}),
    ("retry {lib}", "import", {"destination": "{lib}"}),
    ("retry --dry-run --force --fingerprint --partial --move --no-lyrics --no-check --lyrics-jobs 2", "import",
     {"dry_run": True, "force": True, "fingerprint": True, "partial": True, "move": True, "no_lyrics": True, "no_check": True,
      "lyrics_jobs": 2}),
    ("retry --list", None, "{in}/Muse/Drones"),
    ("retry {lib} --list", None, "1 skipped album(s)"),
    ("status", "status", {"library": "{lib}", "sources": ["{in}"]}),
    ("status --library {other}", "status", {"library": "{other}"}),
    ("check", "check", {"library": "{lib}", "decode": True}),
    ("check {other}", "check", {"library": "{other}"}),
    ("check --fast", "check", {"decode": False}),
    ("check --new-audio", "analyze", {"library": "{lib}"}),
    ("check {lib} --fine a --fine b", "fine", {"files": ["a", "b"], "fine": True}),
    ("check --not-fine a", "fine", {"files": ["a"], "fine": False}),
    ("missing", "missing", {"library": "{lib}", "output": None, "live": False, "fingerprint": True, "keep": None}),
    ("missing {lib} --live --keep clean --no-fingerprint -o {tmp}/m.m3u", "missing",
     {"output": "{tmp}/m.m3u", "live": True, "fingerprint": False, "keep": "clean"}),
    ("missing --output {tmp}/m.csv", "missing", {"output": "{tmp}/m.csv"}),
    ("download {csv}", "download", {"again": False, "songs": ["Muse - Fillip (Showbiz)", "Muse - Falling (Showbiz)"]}),
    ("download {csv} {lib}", "download", {"again": False}),
    ("download {csv} --only=Muse_/_Showbiz_/_Fillip", "download", {"again": True, "songs": ["Muse - Fillip (Showbiz)"]}),
    ("download {lib} --only=Muse_/_Showbiz_/_Mine", "download", {"songs": ["Muse - Mine (Showbiz)"]}),
    ("download --only=Muse_/_Showbiz_/_Mine", "download", {"songs": ["Muse - Mine (Showbiz)"]}),
    ("download --suspects", "download", {"songs": []}),
    ("download --suspects {lib}", "download", {"songs": []}),
    ("download --hide {ID} --hide a", "hide download", {"library": "{lib}", "names": ["{ID}", "a"], "wanted": True}),
    ("download {lib} --show a", "hide download", {"library": "{lib}", "wanted": False}),
    ("discography Muse", "discography", {"artist": "Muse", "chosen": [], "library": "{lib}"}),
    ("discography Muse {tmp}/new", "discography", {"library": "{tmp}/new"}),
    ("discography Muse --download {ID} --download albums", "discography", {"chosen": ["{ID}", "albums"]}),
    ("better {album}", "better", {"folder": "{album}", "library": "{lib}"}),
    ("better {album} {lib}", "better", {"folder": "{album}"}),
    ("repair", "repair", {"library": "{lib}"}),
    ("repair {lib}", "repair", {"library": "{lib}"}),
    ("repair --album {ID}", "repair one", {"groups": ["{ID}"]}),
    ("dedupe", "dedupe", {"library": "{lib}", "dry_run": False, "force": False, "yes": False, "keep": None, "prefer": "deluxe",
                          "fingerprints": True}),
    ("dedupe {lib} --dry-run --force -y --keep radio --prefer standard --no-fingerprint", "dedupe",
     {"dry_run": True, "force": True, "yes": True, "keep": "radio", "prefer": "standard", "fingerprints": False}),
    ("dedupe --yes", "dedupe", {"yes": True}),
    ("remove {album}", "remove", {"folder": "{album}", "yes": False}),
    ("remove {album} {lib} -y", "remove", {"yes": True}),
    ("remove {album} --yes", "remove", {"yes": True}),
    ("rematch {album} --release {ID}", "rematch", {"folder": "{album}", "release": "{ID}", "lyrics_jobs": 4}),
    ("rematch {album} {lib} --release {ID} --lyrics-jobs 1", "rematch", {"lyrics_jobs": 1}),
    ("replaced", "replaced", {"restore": [], "delete": [], "yes": False}),
    ("replaced {lib} --restore a --restore b", "replaced", {"restore": ["a", "b"]}),
    ("replaced --delete a -y", "replaced", {"delete": ["a"], "yes": True}),
    ("replaced --delete a --yes", "replaced", {"yes": True}),
    ("backup", "backup", {"library": "{lib}", "output": None, "restored": None}),
    ("backup {lib} -o {tmp}/b.zip", "backup", {"output": "{tmp}/b.zip"}),
    ("backup --output {tmp}/b.zip", "backup", {"output": "{tmp}/b.zip"}),
    ("backup --restore {tmp}/b.zip", "backup", {"restored": "{tmp}/b.zip"}),
    ("remove {album} --dry-run", "remove", {"yes": False, "dry_run": True}),
    ("rematch {album} --release {ID} --dry-run", "rematch", {"dry_run": True}),
    ("replaced --restore a --dry-run", "replaced", {"restore": ["a"], "dry_run": True}),
    ("backup --restore {tmp}/b.zip --dry-run", "backup", {"dry_run": True}),
    ("lyrics --dry-run", "lyrics", {"dry_run": True}),
    ("playlist {csv} --dry-run", "playlist", {"dry_run": True}),
    ("lyrics", "lyrics", {"jobs": 4, "force": False}),
    ("lyrics {lib} --force --lyrics-jobs 3", "lyrics", {"jobs": 3, "force": True}),
    ("hi-res", "hi-res", {"library": "{lib}", "open_links": False, "include_recorded": False}),
    ("hi-res {lib} --open --all", "hi-res", {"open_links": True, "include_recorded": True}),
    ("hi-res --hide Muse_/_x --hide b", "hide album", {"names": ["Muse / x", "b"], "hidden": True}),
    ("hi-res {lib} --show b", "hide album", {"hidden": False}),
    ("dedupe --only {album} --only {other} --yes", "dedupe", {"only": ["{album}", "{other}"]}),
    ("album matches {in}", "matches", {"library": "{lib}", "folders": ["{in}"], "artist": "", "album": "", "release": ""}),
    ("album matches {in} {album} --library {other} --artist=-a --album b --release {ID}", "matches",
     {"library": "{other}", "folders": ["{in}", "{album}"], "artist": "-a", "album": "b", "release": "{ID}"}),
    ("inbox", "inbox", {"library": "{lib}", "sources": ["{in}"]}),
    ("inbox --library {other} --source {tmp}/x --source {tmp}/y", "inbox", {"library": "{other}", "sources": ["{tmp}/x", "{tmp}/y"]}),
    ("inbox --hide a --hide b", "hide folder", {"folders": ["a", "b"], "wanted": True}),
    ("inbox --show a", "hide folder", {"wanted": False}),
    ("inbox --trash a --trash b -y", "trash", {"folders": ["a", "b"], "yes": True, "dry_run": False}),
    ("inbox --trash a --dry-run", "trash", {"yes": False, "dry_run": True}),
    ("config", "config", {"words": []}),
    ("config keep=clean source=a source=b", "config", {"words": ["keep=clean", "source=a", "source=b"]}),
    ("playlist {csv}", "playlist", {"csv_path": "{csv}", "library": "{lib}", "output": None, "name": None, "assume_yes": False}),
    ("playlist {csv} {lib} -o {tmp}/p.m3u8 -n Mine -y", "playlist", {"output": "{tmp}/p.m3u8", "name": "Mine", "assume_yes": True}),
    ("playlist {csv} --output {tmp}/p.m3u8 --name Mine --yes", "playlist", {"name": "Mine", "assume_yes": True}),
    ("playlist", "playlist", {"csv_path": None}),
    ("playlist {lib}", "playlist", {"csv_path": None, "library": "{lib}"}),
    ("diff {other}", "diff", {"a": "{lib}", "b": "{other}"}),
    ("diff {other} {lib}", "diff", {"a": "{other}", "b": "{lib}"}),
    ("auto", "auto", {"auto": True, "destination": "{lib}", "sources": ["{in}"]}),
    ("auto --on", "switch", {"on": True}),
    ("auto --off", "switch", {"on": False}),
    ("ui --port 0", "ui", {"library": "{lib}", "sources": ["{in}"], "old": None, "port": 0, "open_browser": True}),
    ("ui {lib} --source {other} --source {tmp}/third --old {in} --port 0 --no-browser", "ui",
     {"sources": ["{other}", "{tmp}/third"], "old": "{in}", "open_browser": False}),
]


def run(monkeypatch, *arguments) -> int:
    monkeypatch.setattr(sys, "argv", ["tunedex", *map(str, arguments)])
    try:
        return cli.main() or 0
    except SystemExit as exc:
        return exc.code or 0


def words(form: str, places: dict[str, str]) -> list[str]:
    """`_` stands for a space in a value."""
    return [word.format(**places).replace("_/_", " / ") for word in form.split()]


@pytest.mark.parametrize(("form", "function", "expected"), FORMS, ids=[form for form, *_ in FORMS])
def test_every_form_of_a_command(places, ran, monkeypatch, capsys, form, function, expected):
    log = config.organizer_library_db(Path(places["lib"])).with_suffix(".import.log")
    log.write_text(f"skip {places['in']}/Muse/Drones\n")
    ours = config.missing_list(config.organizer_library_db(Path(places["lib"])))
    ours.parent.mkdir()
    ours.write_text('"Track Name","Artist Name(s)","Album Name"\n"Mine","Muse","Showbiz"\n')
    assert run(monkeypatch, *words(form, places)) == 0, capsys.readouterr().err

    def filled(value):
        return value.format(**places) if isinstance(value, str) else [filled(one) for one in value] if isinstance(value, list) else value

    def plain(value):
        return [plain(one) for one in value] if isinstance(value, (list, tuple)) else value if value is None or isinstance(value, (bool, int)) else str(value)
    if function is None:
        assert not ran and filled(expected) in capsys.readouterr().out
    else:
        [(name, values)] = ran
        assert name == function
        assert {key: plain(values[key]) for key in expected} == {key: filled(value) for key, value in expected.items()}


# Refused before anything runs, with code 2.
@pytest.mark.parametrize("form", [
    "", "nothing", "import", "import {tmp}/gone", "import {lib}", "import {in} --release {ID}", "import {in}/Muse/Drones --release {ID} --dry-run",
    "import {in}/Muse/Drones --release {ID} --as-is", "import {in} --only {other}", "import {in} --lyrics-jobs 0", "retry --auto", "check --fas",
    "check {tmp}/gone", "missing --keep loud", "dedupe --prefer small", "replaced --restore a --delete b",
    "backup --output a --restore b", "auto --on --off", "download {tmp}/gone.csv", "rematch {album}", "check a b", "lyrics --lyrics-jobs no",
    "check --fast --new-audio", "check --fine a --not-fine b", "download --hide a --show b", "download",
    "hi-res --hide a --open", "album", "album matches", "album matches {tmp}/gone", "inbox --hide a --trash b",
    "inbox --yes", "replaced --dry-run", "backup --dry-run"])
def test_wrong_use(places, ran, monkeypatch, capsys, form):
    assert run(monkeypatch, *words(form, places)) == 2
    assert not ran and capsys.readouterr().err


@pytest.mark.parametrize("form", [
    "check --fine a", "download --hide nothing", "download --show nothing", "hi-res --hide nobody", "hi-res --show nobody", "inbox --hide {tmp}/gone",
    "config nothing", "config keep=loud", "config slskd_key=visible", "config keep=clean library"])
def test_wrong_names(places, monkeypatch, capsys, form):
    assert run(monkeypatch, *words(form, places)) == 2 and capsys.readouterr().err


def test_a_real_process_without_a_terminal(places):
    result = tunedex("check", places["other"])
    assert result.returncode == 0 and "Checked 0 track(s)" in result.stdout
    result = tunedex("check", places["other"] + "/gone")
    assert result.returncode == 2 and "does not exist" in result.stderr and "Traceback" not in result.stderr


# Questions (contracts/commands.md): what asks, what answers it instead, and what must not have run before.

@pytest.mark.parametrize(("form", "instead"), [
    ("import {in}", "--auto"), ("import {in} --dry-run", "--auto"), ("retry", "--list"), ("remove {album}", "--yes"),
    ("dedupe", "--yes"), ("inbox --trash {in}/Muse/Drones", "--yes"), ("replaced --delete a", "--yes"), ("playlist", "CSV")])
@pytest.mark.parametrize("json", [False, True])
def test_a_question_that_nobody_can_answer_is_refused_first(places, monkeypatch, capfd, form, instead, json):
    monkeypatch.setattr(ask, "possible", POSSIBLE)
    config.organizer_library_db(Path(places["lib"])).with_suffix(".import.log").write_text(f"skip {places['in']}/Muse/Drones\n")
    for module, name in ((albums, "lock_library"), (dedupe, "lock_library"), (importer, "lock_library"), (importer, "run_beets"),
                         (playlist, "wait_for_export")):
        monkeypatch.setattr(module, name, lambda *_, **__: pytest.fail("this is work"))
    if json:  # Also in a terminal.
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    assert run(monkeypatch, *words(form, places), *["--json"] * json) == 2
    out, err = capfd.readouterr()
    assert out == "" and instead in err


@pytest.mark.parametrize(("answer", "code"), [("y", 0), ("", 1), ("n", 1), (None, 1)])
def test_an_answer(places, monkeypatch, capsys, answer, code):
    def asked(prompt):
        if answer is None:
            raise EOFError
        return answer
    monkeypatch.setattr("builtins.input", asked)
    assert run(monkeypatch, "remove", places["album"]) == code
    assert Path(places["album"]).exists() == bool(code) and ("Nothing removed." in capsys.readouterr().out) == bool(code)


def test_declined_is_an_outcome(places, monkeypatch, capfd):
    def no(*_, **__):
        raise ask.Declined("Nothing removed.")
    monkeypatch.setattr(albums, "remove", no)
    assert run(monkeypatch, "remove", places["album"], "--json") == 1
    [result] = map(json.loads, capfd.readouterr().out.splitlines())
    assert (result["outcome"], result["command"], result["problems"]) == ("declined", "album remove", 0)


def test_a_playlist_that_would_change(places, monkeypatch, capsys):
    path = Path(places["lib"], "list.m3u8")
    assert run(monkeypatch, "playlist", places["csv"]) == 0
    text = path.read_text()
    monkeypatch.setattr(ask, "possible", lambda: False)
    assert run(monkeypatch, "playlist", places["csv"]) == 0  # Nothing to ask.
    path.write_text("#EXTM3U\nmine.flac\n")
    assert run(monkeypatch, "playlist", places["csv"]) == 2 and "--yes" in capsys.readouterr().err
    assert path.read_text() == "#EXTM3U\nmine.flac\n"
    assert run(monkeypatch, "playlist", places["csv"], "--yes") == 0 and path.read_text() == text
    assert run(monkeypatch, "playlist", places["csv"], "-o", Path(places["csv"], "no/folder.m3u8")) == 1  # Right, but it fails.
    assert run(monkeypatch, "playlist", places["in"] + "/Muse/Drones/1.flac") == 2


def test_every_command_but_ui_has_json(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    for name in {" ".join(form.split()[:2 if form.startswith("album ") else 1]) for form, *_ in FORMS}:
        run(monkeypatch, *name.split(), "-h")
        assert ("--json" in capsys.readouterr().out) == (name != "ui"), name
