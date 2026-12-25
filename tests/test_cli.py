"""The command line: what each command takes, asks and answers."""

import inspect
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer
from beets.library import Item, Library
from test_same import world as world_of_a_person

from groovedex import (
    albums,
    ask,
    auto,
    backup,
    cli,
    config,
    dedupe,
    diff,
    discography,
    facts,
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
MAIN = "import sys; from groovedex.cli import main; sys.exit(main())"


def groovedex(*arguments, **options) -> subprocess.CompletedProcess:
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
            (albums, "update_tags", "tags"), (albums, "manage_replaced", "replaced"), (backup, "run", "backup"), (cli, "lyrics_pass", "lyrics"),
            (hires, "run", "hi-res"), (playlist, "run", "playlist"), (diff, "run", "diff"), (auto, "run", "auto"),
            (auto, "switch", "switch"), (ui, "run", "ui"), (cli, "analyze_new", "analyze"), (cli, "mark_fine", "fine"),
            (discography, "hide", "hide download"), (hires, "hide", "hide album"), (matches, "run", "matches"), (inbox, "show_list", "inbox"),
            (inbox, "hide", "hide folder"), (inbox, "trash", "trash"), (config, "run", "config"),
            (status, "run", "status"), (facts, "search", "search"), (facts, "show_stats", "stats"), (facts, "show_album", "info")):
        watch(module, name, shown)
    return found


# What must run, and with what. {names}: see `places`.
IMPORT = {"auto": False, "dry_run": False, "force": False, "fingerprint": False, "partial": False, "move": False,
          "no_lyrics": False, "no_check": False, "lyrics_jobs": 4}
# Every form of 0.4.0: the command, the function that it runs, what that must get, and the command's new form if it has one (SC-009).
OLD_FORMS = [
    ("import {in}", "import", IMPORT | {"destination": "{lib}", "sources": ["{in}"], "albums": ["{in}/Muse/Drones", "{in}/Muse/Showbiz"]}, None),
    ("import {in} {tmp}/new", "import", {"destination": "{tmp}/new"}, "import {in} --library {tmp}/new"),
    ("import {in} --auto", "import", {"auto": True}, None),
    ("import {in} --auto --notify", "notify", {"auto": True, "destination": "{lib}"}, None),
    ("import {in} --auto --notify --dry-run", "import", {"dry_run": True}, None),
    ("import {in} --dry-run", "import", {"dry_run": True}, None),
    ("import {in} --force --fingerprint --partial --move --no-lyrics --no-check --lyrics-jobs 2", "import",
     {"force": True, "fingerprint": True, "partial": True, "move": True, "no_lyrics": True, "no_check": True, "lyrics_jobs": 2},
     "import {in} --force --fingerprint --partial --move --no-lyrics --no-check --jobs 2"),
    ("import {in} --also {other}", "import", {"sources": ["{in}", "{other}"]}, None),
    ("import {in} --only {in}/Muse/Drones --only {in}/Muse/Showbiz", "import", {"albums": ["{in}/Muse/Drones", "{in}/Muse/Showbiz"]}, None),
    ("import {in}/Muse/Drones --release {ID}", "import", {"release": "{ID}"}, None),
    ("import {in} --only {in}/Muse/Drones --release {ID}", "import", {"release": "{ID}", "albums": ["{in}/Muse/Drones"]}, None),
    ("import {in}/Muse/Drones --as-is", "import", {"as_is": True}, None),
    ("retry", "import", IMPORT | {"destination": "{lib}", "albums": ["{in}/Muse/Drones"]}, "import --skipped"),
    ("retry {lib}", "import", {"destination": "{lib}"}, "import --skipped --library {lib}"),
    ("retry --dry-run --force --fingerprint --partial --move --no-lyrics --no-check --lyrics-jobs 2", "import",
     {"dry_run": True, "force": True, "fingerprint": True, "partial": True, "move": True, "no_lyrics": True, "no_check": True,
      "lyrics_jobs": 2},
     "import --skipped --dry-run --force --fingerprint --partial --move --no-lyrics --no-check --jobs 2"),
    ("retry --list", None, "{in}/Muse/Drones", "import --skipped --list"),
    ("retry {lib} --list", None, "1 skipped album(s)", "import --skipped --list --library {lib}"),
    ("check", "check", {"library": "{lib}", "decode": True}, None),
    ("check {other}", "check", {"library": "{other}"}, "check --library {other}"),
    ("check --fast", "check", {"decode": False}, None),
    ("missing", "missing", {"library": "{lib}", "output": None, "live": False, "fingerprint": True, "keep": None}, "download --list"),
    ("missing {lib} --live --keep clean --no-fingerprint -o {tmp}/m.m3u", "missing",
     {"output": "{tmp}/m.m3u", "live": True, "fingerprint": False, "keep": "clean"},
     "download --list --live --keep clean --no-fingerprint -o {tmp}/m.m3u --library {lib}"),
    ("missing --output {tmp}/m.csv", "missing", {"output": "{tmp}/m.csv"}, "download --list --output {tmp}/m.csv"),
    ("download {csv}", "download", {"again": False, "songs": ["Muse - Fillip (Showbiz)", "Muse - Falling (Showbiz)"]}, "download --from {csv}"),
    ("download {csv} {lib}", "download", {"again": False}, "download --from {csv} --library {lib}"),
    ("download {csv} --only=Muse_/_Showbiz_/_Fillip", "download", {"again": True, "songs": ["Muse - Fillip (Showbiz)"]},
     "download --from {csv} --only Muse_/_Showbiz_/_Fillip"),
    ("download {lib} --only=Muse_/_Showbiz_/_Mine", "download", {"songs": ["Muse - Mine (Showbiz)"]}, "download --only Muse_/_Showbiz_/_Mine --library {lib}"),
    ("download --only=Muse_/_Showbiz_/_Mine", "download", {"songs": ["Muse - Mine (Showbiz)"]}, None),
    ("download --suspects", "download", {"songs": []}, None),
    ("download --suspects {lib}", "download", {"songs": []}, "download --suspects --library {lib}"),
    ("discography Muse", "discography", {"artist": "Muse", "chosen": [], "library": "{lib}"}, None),
    ("discography Muse {tmp}/new", "discography", {"library": "{tmp}/new"}, "discography Muse --library {tmp}/new"),
    ("discography Muse --download {ID} --download albums", "discography", {"chosen": ["{ID}", "albums"]}, None),
    ("better {album}", "better", {"folder": "{album}", "library": "{lib}"}, "album better {album}"),
    ("better {album} {lib}", "better", {"folder": "{album}"}, "album better {album} --library {lib}"),
    ("repair", "repair", {"library": "{lib}"}, "download --repair"),
    ("repair {lib}", "repair", {"library": "{lib}"}, "download --repair --library {lib}"),
    ("repair --album {ID}", "repair one", {"groups": ["{ID}"]}, "download --repair --only {ID}"),
    ("dedupe", "dedupe", {"library": "{lib}", "dry_run": False, "force": False, "yes": False, "keep": None, "prefer": "deluxe",
                          "fingerprints": True}, None),
    ("dedupe {lib} --dry-run --force -y --keep radio --prefer standard --no-fingerprint", "dedupe",
     {"dry_run": True, "force": True, "yes": True, "keep": "radio", "prefer": "standard", "fingerprints": False},
     "dedupe --dry-run --force -y --keep radio --prefer standard --no-fingerprint --library {lib}"),
    ("dedupe --yes", "dedupe", {"yes": True}, None),
    ("remove {album}", "remove", {"folder": "{album}", "yes": False}, "album remove {album}"),
    ("remove {album} {lib} -y", "remove", {"yes": True}, "album remove {album} -y --library {lib}"),
    ("remove {album} --yes", "remove", {"yes": True}, "album remove {album} --yes"),
    ("rematch {album} --release {ID}", "rematch", {"folder": "{album}", "release": "{ID}", "lyrics_jobs": 4}, "album rematch {album} --release {ID}"),
    ("rematch {album} {lib} --release {ID} --lyrics-jobs 1", "rematch", {"lyrics_jobs": 1}, "album rematch {album} --release {ID} --jobs 1 --library {lib}"),
    ("replaced", "replaced", {"restore": [], "delete": [], "yes": False}, None),
    ("replaced {lib} --restore a --restore b", "replaced", {"restore": ["a", "b"]}, "replaced --restore a --restore b --library {lib}"),
    ("replaced --delete a -y", "replaced", {"delete": ["a"], "yes": True}, None),
    ("replaced --delete a --yes", "replaced", {"yes": True}, None),
    ("backup", "backup", {"library": "{lib}", "output": None, "restored": None}, None),
    ("backup {lib} -o {tmp}/b.zip", "backup", {"output": "{tmp}/b.zip"}, "backup -o {tmp}/b.zip --library {lib}"),
    ("backup --output {tmp}/b.zip", "backup", {"output": "{tmp}/b.zip"}, None),
    ("backup --restore {tmp}/b.zip", "backup", {"restored": "{tmp}/b.zip"}, None),
    ("lyrics", "lyrics", {"jobs": 4, "force": False}, None),
    ("lyrics {lib} --force --lyrics-jobs 3", "lyrics", {"jobs": 3, "force": True}, "lyrics --force --jobs 3 --library {lib}"),
    ("hi-res", "hi-res", {"library": "{lib}", "open_links": False, "include_recorded": False}, None),
    ("hi-res {lib} --open --all", "hi-res", {"open_links": True, "include_recorded": True}, "hi-res --open --all --library {lib}"),
    ("playlist {csv}", "playlist", {"csv_path": "{csv}", "library": "{lib}", "output": None, "name": None, "assume_yes": False}, None),
    ("playlist {csv} {lib} -o {tmp}/p.m3u8 -n Mine -y", "playlist", {"output": "{tmp}/p.m3u8", "name": "Mine", "assume_yes": True},
     "playlist {csv} -o {tmp}/p.m3u8 --name Mine -y --library {lib}"),
    ("playlist {csv} --output {tmp}/p.m3u8 --name Mine --yes", "playlist", {"name": "Mine", "assume_yes": True}, None),
    ("playlist", "playlist", {"csv_path": None}, None),
    ("playlist {lib}", "playlist", {"csv_path": None, "library": "{lib}"}, "playlist --library {lib}"),
    ("diff {other}", "diff", {"a": "{lib}", "b": "{other}"}, None),
    ("diff {other} {lib}", "diff", {"a": "{other}", "b": "{lib}"}, "diff {lib} --library {other}"),
    ("auto", "auto", {"auto": True, "destination": "{lib}", "sources": ["{in}"]}, None),
    ("auto --on", "switch", {"on": True}, None),
    ("auto --off", "switch", {"on": False}, None),
    ("ui --port 0", "ui", {"library": "{lib}", "sources": ["{in}"], "old": None, "port": 0, "open_browser": True}, None),
    ("ui {lib} --source {other} --source {tmp}/third --old {in} --port 0 --no-browser", "ui",
     {"sources": ["{other}", "{tmp}/third"], "old": "{in}", "open_browser": False},
     "ui --source {other} --source {tmp}/third --old {in} --port 0 --no-browser --library {lib}"),
    ("check --fas", "check", {"decode": False}, "check --fast"),
    ("import {in} --auto --fing --no-l", "import", {"fingerprint": True, "no_lyrics": True}, "import {in} --auto --fingerprint --no-lyrics"),
    ("dedupe --dry --pref=standard", "dedupe", {"dry_run": True, "prefer": "standard"}, "dedupe --dry-run --prefer standard"),
    ("missing --no-f --out={tmp}/m.csv", "missing", {"fingerprint": False, "output": "{tmp}/m.csv"}, "download --list --no-fingerprint --output {tmp}/m.csv"),
    ("playlist {csv} --nam=-x -yo{tmp}/p.m3u8", "playlist", {"name": "-x", "assume_yes": True, "output": "{tmp}/p.m3u8"}, "playlist {csv} --name=-x -yo {tmp}/p.m3u8"),
    ("playlist -n Mine", "playlist", {"csv_path": None, "name": "Mine"}, "playlist --name Mine"),
    ("backup {lib} -o{tmp}/b.zip", "backup", {"output": "{tmp}/b.zip"}, "backup -o {tmp}/b.zip --library {lib}"),
    ("diff -- {other}", "diff", {"b": "{other}"}, None),
]
FORMS = [
    ("status", "status", {"library": "{lib}", "sources": ["{in}"]}),
    ("status --library {other}", "status", {"library": "{other}"}),
    ("check --new-audio", "analyze", {"library": "{lib}"}),
    ("check --library {lib} --fine a --fine b", "fine", {"files": ["a", "b"], "fine": True}),
    ("check --not-fine a", "fine", {"files": ["a"], "fine": False}),
    ("download --hide {ID} --hide a", "hide download", {"library": "{lib}", "names": ["{ID}", "a"], "wanted": True}),
    ("download --library {lib} --show a", "hide download", {"library": "{lib}", "wanted": False}),
    ("album remove {album} --dry-run", "remove", {"yes": False, "dry_run": True}),
    ("album rematch {album} --release {ID} --dry-run", "rematch", {"dry_run": True}),
    ("replaced --restore a --dry-run", "replaced", {"restore": ["a"], "dry_run": True}),
    ("backup --restore {tmp}/b.zip --dry-run", "backup", {"dry_run": True}),
    ("lyrics --dry-run", "lyrics", {"dry_run": True}),
    ("tags", "tags", {"folder": None, "dry_run": False}),
    ("tags {album} --dry-run", "tags", {"folder": "{album}", "dry_run": True}),
    ("playlist {csv} --dry-run", "playlist", {"dry_run": True}),
    ("hi-res --hide Muse_/_x --hide b", "hide album", {"names": ["Muse / x", "b"], "hidden": True}),
    ("hi-res --library {lib} --show b", "hide album", {"hidden": False}),
    ("dedupe --only {album} --only {other} --yes", "dedupe", {"only": ["{album}", "{other}"]}),
    ("album matches {in}", "matches", {"library": "{lib}", "folders": ["{in}"], "artist": "", "album": "", "release": "", "only_songs": False}),
    ("album matches {in} --song-list", "matches", {"folders": ["{in}"], "only_songs": True}),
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
    ("import {in}/Muse/Drones --release {ID} --dry-run", "import", {"release": "{ID}", "dry_run": True}),
    ("import {in} --library {tmp}/new -n -f -j 2", "import", {"destination": "{tmp}/new", "dry_run": True, "force": True, "lyrics_jobs": 2}),
    ("import --skipped", "import", IMPORT | {"destination": "{lib}", "albums": ["{in}/Muse/Drones"]}),
    ("import --skipped -l", None, "1 skipped album(s)"),
    ("download -l -o {tmp}/m.csv", "missing", {"library": "{lib}", "output": "{tmp}/m.csv"}),
    ("download --from {csv}", "download", {"again": False, "songs": ["Muse - Fillip (Showbiz)", "Muse - Falling (Showbiz)"]}),
    ("download --suspects --only a", "download", {"again": True, "songs": []}),
    ("playlist {csv} -n", "playlist", {"csv_path": "{csv}", "dry_run": True, "name": None}),
    ("playlist -n {csv}", "playlist", {"csv_path": "{csv}", "dry_run": True, "name": None}),
    ("playlist {csv} -ny", "playlist", {"dry_run": True, "assume_yes": True}),
    ("hi-res -a", "hi-res", {"include_recorded": True}),
    ("ui -p 0", "ui", {"port": 0}),
    ("search year:1999", "search", {"text": "year:1999", "only_albums": False, "output": None, "save": None}),
    ("search Art --save Mine", "search", {"text": "Art", "only_albums": False, "output": None, "save": "Mine"}),
    ("search --albums -o {tmp}/l.csv -- -year:1999", "search", {"text": "-year:1999", "only_albums": True, "output": "{tmp}/l.csv", "save": None}),
    ("stats", "stats", {"text": ""}),
    ("stats year:1999 --library {lib}", "stats", {"text": "year:1999"}),
    ("album info {album}", "info", {"folder": "{album}"}),
]


def run(monkeypatch, *arguments) -> int:
    monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, arguments)])
    try:
        return cli.main() or 0
    except SystemExit as exc:
        return exc.code or 0


def words(form: str, places: dict[str, str]) -> list[str]:
    """`_` stands for a space in a value."""
    return [word.format(**places).replace("_/_", " / ") for word in form.split()]


@pytest.mark.parametrize(("form", "function", "expected", "new"), [*OLD_FORMS, *((*row, None) for row in FORMS)],
                         ids=[form for form, *_ in (*OLD_FORMS, *FORMS)])
def test_every_form_of_a_command(places, ran, monkeypatch, capsys, form, function, expected, new):
    log = config.organizer_library_db(Path(places["lib"])).with_suffix(".import.log")
    log.write_text(f"skip {places['in']}/Muse/Drones\n")
    ours = config.missing_list(config.organizer_library_db(Path(places["lib"])))
    ours.parent.mkdir()
    ours.write_text('"Track Name","Artist Name(s)","Album Name"\n"Mine","Muse","Showbiz"\n')
    typed = words(form, places)
    if new:  # It does nothing, and what it prints does what it did.
        assert run(monkeypatch, *typed) == 2 and not ran
        out, err = capsys.readouterr()
        said = shlex.split(err.partition("new form: ")[2])
        assert out == "" and said == ["groovedex", *words(new, places)], err
        typed = said[1:]
    assert run(monkeypatch, *typed) == 0, capsys.readouterr().err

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
    "nothing", "import", "import {tmp}/gone", "import {lib}", "import {in} --release {ID}",
    "import {in}/Muse/Drones --release {ID} --as-is", "import {in} --only {other}", "import {in} --jobs 0", "import {in} --lyrics-jobs 0", "retry --auto",
    "import --skipped {in}", "import --skipped --auto", "import --skipped --only {in}", "import --skipped --as-is", "import {in} --list",
    "check --library {tmp}/gone", "download --list --keep loud", "dedupe --prefer small", "replaced --restore a --delete b",
    "backup --output a --restore b", "auto --on --off", "download --from {tmp}/gone.csv", "album rematch {album}", "check a b", "lyrics --jobs no",
    "download --list --from {csv}", "download --suspects --repair", "download --only a --list", "download --only a --hide b",
    "download --from {csv} --output a", "download --only a --live", "diff", "check --jobs 2", "check --port 1", "check -x", "-x", "better", "remove",
    "check --fast --new-audio", "check --fine a --not-fine b", "download --hide a --show b", "download --only a",
    "hi-res --hide a --open", "album", "album matches", "album matches {tmp}/gone", "inbox --hide a --trash b",
    "inbox --yes", "replaced --dry-run", "backup --dry-run", "search", "search a -o {tmp}/a.txt", "album info"])
def test_wrong_use(places, ran, monkeypatch, capsys, form):
    assert run(monkeypatch, *words(form, places)) == 2
    assert not ran and capsys.readouterr().err


@pytest.mark.parametrize("form", [
    "check --fine a", "download --hide nothing", "download --show nothing", "hi-res --hide nobody", "hi-res --show nobody", "inbox --hide {tmp}/gone",
    "config nothing", "config keep=loud", "config slskd_key=visible", "config keep=clean library", "search yera:1999", "search year:abc", "stats yera:1999", "album info {in}"])
def test_wrong_names(places, monkeypatch, capsys, form):
    assert run(monkeypatch, *words(form, places)) == 2 and capsys.readouterr().err


# The structure, against contracts/commands.md.
CONTRACT = (Path(__file__).parents[1] / "specs/001-cli-engine/contracts/commands.md").read_text()


def commands_of(group, before="") -> dict:
    found = {}
    for name, command in group.commands.items():
        found |= commands_of(command, f"{name} ") if hasattr(command, "commands") else {before + name: command}
    return found


COMMANDS = commands_of(typer.main.get_command(cli.app))


def options_of(command) -> set[str]:
    return {option for param in command.params if param.param_type_name == "option" for option in (*param.opts, *param.secondary_opts)}


def test_each_command_has_the_options_of_the_contract():
    # Those that only the table of the old forms names.
    listed = {"status": set(), "album better": set(), "diff": set(), "config": set(), "import": {"--skipped", "--list"}, "auto": {"--on", "--off"},
              "ui": {"--source", "--old", "--port", "--no-browser"}}
    tables = CONTRACT.split("## Options that stay")[1].split("## Names")[0]
    for names, options in re.findall(r"^\| (`.+?) \| (.+) \|$", tables, re.MULTILINE):
        for name in re.findall(r"`([^`]+)`", names):
            listed.setdefault(name.partition(" --")[0], set()).update(re.findall(r"`(--[a-z-]+)", options))
    listed["setup"] = set()
    listed["config"] = set()  # Its table names those of other commands.
    found = {name: {option for option in options_of(command) if option.startswith("--")} for name, command in COMMANDS.items()}
    assert found.keys() == listed.keys()
    for name, options in listed.items():
        general = ({"--json"} if name not in ("ui", "setup") else set()) | ({"--library"} if name not in ("auto", "config", "setup", "server") else set())
        assert found[name] == options | general, name


def test_short_flags_have_one_meaning():
    listed = dict(re.findall(r"`(-\w)`\s+`(--[a-z-]+)`", CONTRACT.split("## Short flags")[1].split("##")[0]))
    assert len(listed) == 8
    for name, command in COMMANDS.items():
        for param in command.params:
            long = next((option for option in param.opts if option.startswith("--")), None)
            assert [option for option in param.opts if not option.startswith("--") and param.param_type_name == "option"] == [
                short for short, option in listed.items() if option == long], (name, param.opts)
            assert param.param_type_name == "option" or "library" not in param.name


def test_the_help(monkeypatch, capsys):
    monkeypatch.setenv("COLUMNS", "80")
    assert run(monkeypatch, "-h") == 0
    text = capsys.readouterr().out
    assert len(text.rstrip().splitlines()) <= 50 and "Exit codes" in text  # SC-003
    everyday, album, library = (text.index(f" {name} ─") for name in ("Everyday", "One album", "Library"))
    assert everyday < album < library
    shown = [re.findall(r"^│ ([a-z-]+) ", part, re.MULTILINE) for part in (text[everyday:album], text[album:library], text[library:])]
    assert len(shown[0]) <= 8 and shown == [list(names) for names in cli.GROUPS.values()]
    assert {name.split()[0] for name in COMMANDS} == {name for names in shown for name in names}
    assert all(name.split()[1] in text[album:library] for name in COMMANDS if name.startswith("album "))
    assert run(monkeypatch, "-V") == 0 and re.fullmatch(r"groovedex \d+\.\d+\.\d+\n", capsys.readouterr().out)


def test_no_text_names_a_command_that_is_not_there():
    root = Path(__file__).parents[1]
    texts = {path: path.read_text() for folder in ("src/groovedex", "src/beetsplug") for path in (root / folder).rglob("*")
             if path.suffix in (".py", ".js", ".html") and "vendor" not in path.parts and path.name != "moved.py"}
    texts |= {root / name: (root / name).read_text() for name in ("README.md", "UI-LEDGER.md", "qbittorrent-hook.sh", "install.sh")}
    texts |= {path: path.read_text() for path in (root / "docs").glob("*.md")}
    seen = 0
    for path, text in texts.items():
        # In code marks or quotes, or typed in an example. The rest is prose about groovedex.
        for typed in re.findall(r"“groovedex ([^”\n]+)”" if path.suffix == ".js" else r"[`“]groovedex ([^`”\n]+)[`”]", text) + (
                [line for block in re.findall(r"^```\w*\n(.*?)^```", text, re.MULTILINE | re.DOTALL)
                 for line in re.findall(r"^groovedex ([^\n]+)$", block, re.MULTILINE)] if path.suffix == ".md" else []):
            first, _, rest = typed.partition(" ")
            if first.isupper() or first.startswith(("-", "[")):  # `groovedex COMMAND -h`
                continue
            name = f"{first} {rest.split()[0]}" if first == "album" else first
            assert name in COMMANDS, f"{path.name}: groovedex {typed}"
            unknown = set(re.findall(r"(?<!\S)-{1,2}[a-zA-Z][a-z-]*", rest.partition("#")[0].partition("|")[0])) - options_of(COMMANDS[name]) - {"-h"}
            assert not unknown, f"{path.name}: groovedex {typed}"
            seen += 1
    assert seen > 50


def test_skipped_albums(places, ran, monkeypatch, capsys):
    log = config.organizer_library_db(Path(places["lib"])).with_suffix(".import.log")
    assert run(monkeypatch, "import", "--skipped") == 0 and "No skipped album" in capsys.readouterr().out
    log.write_text(f"skip {places['in']}/Muse/Drones\nskip {places['tmp']}/gone\n")
    assert run(monkeypatch, "import", "--skipped", "--list") == 0
    out = capsys.readouterr().out
    assert f"{places['in']}/Muse/Drones\n" in out and "gone" not in out and "1 skipped" in out and not ran
    assert run(monkeypatch, "import", "--skipped") == 0 and [Path(album).name for album in ran.pop()[1]["albums"]] == ["Drones"]


def test_a_real_process_without_a_terminal(places):
    result = groovedex("check", "--library", places["other"])
    assert result.returncode == 0 and "Checked 0 track(s)" in result.stdout
    result = groovedex("check", "--library", places["other"] + "/gone")
    assert result.returncode == 2 and "does not exist" in result.stderr and "Traceback" not in result.stderr


# Questions (contracts/commands.md): what asks, what answers it instead, and what must not have run before.

@pytest.mark.parametrize(("form", "instead"), [
    ("import {in}", "--auto"), ("import {in} --dry-run", "--auto"), ("import --skipped", "--list"), ("album remove {album}", "--yes"), ("download", "--yes"),
    ("dedupe", "--yes"), ("inbox --trash {in}/Muse/Drones", "--yes"), ("replaced --delete a", "--yes"), ("playlist", "CSV")])
@pytest.mark.parametrize("json", [False, True])
def test_a_question_that_nobody_can_answer_is_refused_first(places, monkeypatch, capfd, form, instead, json):
    monkeypatch.setattr(ask, "possible", POSSIBLE)
    config.organizer_library_db(Path(places["lib"])).with_suffix(".import.log").write_text(f"skip {places['in']}/Muse/Drones\n")
    for module, name in ((albums, "lock_library"), (dedupe, "lock_library"), (importer, "lock_library"), (importer, "run_beets"),
                         (playlist, "wait_for_export"), (missing, "print_missing_tracks")):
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
    assert run(monkeypatch, "album", "remove", places["album"]) == code
    assert Path(places["album"]).exists() == bool(code) and ("Nothing removed." in capsys.readouterr().out) == bool(code)


def test_declined_is_an_outcome(places, monkeypatch, capfd):
    def no(*_, **__):
        raise ask.Declined("Nothing removed.")
    monkeypatch.setattr(albums, "remove", no)
    assert run(monkeypatch, "album", "remove", places["album"], "--json") == 1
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


def test_every_command_but_ui_and_setup_has_json(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    for name in COMMANDS:
        run(monkeypatch, *name.split(), "-h")
        assert ("--json" in capsys.readouterr().out) == (name not in ("ui", "setup")), name


# SC-006: real processes, without a terminal and without a network. {names}: see `world` of test_same.py. The code comes from contracts/commands.md:
# 1 where a service must answer or a check finds problems, 2 where a person must. The albums have no release, so none misses a song.
ALONE = {
    "status": 0, "status --library {more}": 0,
    "import {in}": 2, "import {in} --dry-run": 2, "import {in} --auto": 1, "import {in} --auto --dry-run": 1, "import {in} --auto --notify": 1,
    "import {in} --as-is --no-lyrics --no-check": 0, "import {in} --as-is --no-lyrics": 1, "import {in} --as-is --dry-run": 0, "import {in} --only {in}/New --release {ID} --dry-run": 1, "import {in} --only {in}/New --release {ID}": 1, "import {in}/gone --auto": 2,
    "import --skipped": 2, "import --skipped --list": 0,
    "check --fast": 1, "check --new-audio": 0, "check --fine {lib}/Art/Alb/1.flac": 0, "check --not-fine {lib}/Art/Deluxe/1.flac": 0, "check --fine gone": 2,
    "download": 2, "download --yes": 0, "download --list": 0, "download --from {files}/missing.csv": 1, "download --suspects": 1, "download --repair": 0,
    "download --only Art_/_Alb_/_Lost": 1, "download --hide Art_/_Alb_/_Lost": 0, "download --show gone": 2,
    "auto": 0, "auto --on": 0, "auto --off": 0,
    "album better {lib}/Art/Alb": 2, "album matches {in}/New": 1, "album matches {in}/New --song-list": 0, "album rematch {lib}/Art/Alb": 2, "album rematch {lib}/Art/Alb --release {ID}": 1,
    "album rematch {lib}/Art/Alb --release {ID} --dry-run": 1, "album remove {lib}/Art/Alb": 2, "album remove {lib}/Art/Alb --yes": 0,
    "album remove {lib}/Art/Alb --dry-run": 0, "album remove {lib}/gone --yes": 2,
    "album edit {lib}/Art/Alb": 2, "album edit {lib}/Art/Alb genres=Jazz --dry-run": 0, "album edit {lib}/Art/Alb genres=Jazz": 0,
    "album cover {lib}/Art/Alb --take 1": 2, "album cover {lib}/Art/Alb --from gone.jpg": 2, "covers": 0, "mark {lib}/Art/Alb --rating 5": 0, "mark {lib}/Art/Alb": 2,
    "tags --from-files": 0, "tags --from-files --yes": 0, "tags {lib}/Art/Alb --from-files": 2,
    "inbox": 0, "inbox --hide {in}/New": 0, "inbox --show {in}/Hidden": 0, "inbox --trash {in}/New": 2, "inbox --trash {in}/New --yes": 0,
    "inbox --trash {in}/New --dry-run": 0, "inbox --clear": 2, "inbox --clear --dry-run": 1,
    "discography Muse": 1, "discography": 2, "discography --all": 0, "discography --all --eps --singles": 0, "discography Muse --all": 2, "discography Muse --eps": 2, "discography {ID} --download {ID}": 1,
    "hi-res": 0, "hi-res --hide Art_-_Alb": 0, "hi-res --show Art_-_Old": 0,
    "dedupe": 2, "dedupe --dry-run --no-fingerprint": 0, "dedupe --yes --no-fingerprint": 0,
    "replaced": 0, "replaced --restore Art/Old/1.flac": 0, "replaced --delete Art/Old/1.flac": 2, "replaced --delete Art/Old/1.flac --yes": 0,
    "replaced --delete Art/Old/1.flac --dry-run": 0,
    "lyrics": 0, "lyrics --dry-run": 0, "tags": 0, "tags --dry-run": 0, "tags {lib}/Art/Alb": 1, "tags {lib}/gone": 2, "diff {more}": 0, "diff {more}/gone": 2,
    "new": 0, "new --notify": 0, "new --hidden": 0, "new --hide {ID}": 2, "new --show {ID}": 2,
    "discover": 0, "discover --hidden": 0, "discover --hide {ID}": 2, "discover --show {ID}": 2,
    "discover --saved": 0, "discover --save {ID}": 2, "discover --unsave {ID}": 2, "discover --save {ID} --saved": 2,
    "playlist": 2, "playlist {files}/Mine.csv": 0, "playlist {files}/Mine.csv --dry-run": 0, "playlist --smart": 0, "playlist --smart --dry-run": 0, "playlist --smart --name x": 2, "playlist --concert https://www.setlist.fm/setlist/a/2007/b-63de4613.html": 2, "playlist --mix 5": 0, "playlist --mix 5 --rule yera:1": 2, "playlist --rule x": 2, "playlist --listenbrainz": 1, "playlist --listenbrainz --smart": 2,
    "phone": 0, "phone --dry-run": 0, "phone --push": 2, "phone --push --yes": 1,
    "backup": 0, "backup --restore {files}/groovedex-backup-1.zip": 0, "backup --restore {files}/groovedex-backup-1.zip --dry-run": 0, "backup --restore {files}/gone": 2,
    "search": 2, "search Art": 0, "search yera:1": 2, "search nobody --albums": 0, "search Art --save Mine": 0, "search Art --save Mine --output x.csv": 2, "listens": 1, "stats": 0, "stats yera:1": 2, "album info {lib}/Art/Alb": 0, "album info {lib}/gone": 2,
    "server": 2, "share acoustid": 2, "share musicbrainz --yes": 2, "share acoustid --yes": 2, "share nowhere": 2,
    "config": 0, "config keep=clean": 0, "config keep=loud": 2, "config slskd_key=x": 2, "setup": 2, "nothing": 2,
}


world = world_of_a_person


def test_every_command_runs_alone():
    # The page runs until it is stopped: tests/test_page.py.
    assert {name for name in COMMANDS if any(f"{form} ".startswith(f"{name} ") for form in ALONE)} == COMMANDS.keys() - {"ui"}


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
@pytest.mark.parametrize("form", ALONE)
def test_a_command_ends_by_itself(world, form):
    _, names, again = world
    for json_too in ([], ["--json"]):
        db = again()
        db.with_suffix(".import.log").write_text(f"skip {names['in']}/New\n")
        typed = [word.format(**names, ID="0" * 8 + "-0000-4000-8000-" + "0" * 12).replace("_/_", " / ").replace("_-_", " - ") for word in form.split()]
        # Its input stays open, and nobody ever writes to it. It has no terminal to turn to either.
        with subprocess.Popen([sys.executable, "-c", MAIN, *typed, *json_too], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, start_new_session=True) as one:
            alarm = threading.Timer(50, lambda: os.killpg(one.pid, signal.SIGKILL))
            alarm.start()
            with ThreadPoolExecutor(2) as pool:
                out, err = pool.map(lambda stream: stream.read(), (one.stdout, one.stderr))
            code = one.wait()
            alarm.cancel()
        assert code == ALONE[form] and "Traceback" not in out + err and (code != 2 or err), (code, out, err)
        if json_too:
            records = [json.loads(line) for line in out.splitlines()]
            assert [record["type"] for record in records].count("result") == (code != 2), out
            if records:
                assert records[-1]["type"] == "result" and records[-1]["code"] == code and records[-1]["outcome"] == ("ok" if code == 0 else records[-1]["outcome"])
                assert code == 0 or records[-1]["outcome"] in ("failed", "problems")


def test_a_preview_of_a_chosen_release_asks_nothing(places, monkeypatch, capsys):
    """As the import: the person has chosen already."""
    seen = []
    monkeypatch.setattr(importer, "run_beets", lambda command: seen.append((command, Path(command[command.index("-c") + 1]).read_text())) or 0)
    assert run(monkeypatch, "import", places["in"] + "/Muse/Drones", "--release", places["ID"], "--dry-run", "--damaged") == 0  # Its files are empty.
    (command, settings), (move, _) = seen
    assert places["ID"] in command and places["in"] + "/Muse/Drones" in command and "--pretend" in move
    assert "quiet: yes" in settings and "strong_rec_thresh: 1.0" in settings and "copy: no" in settings and "write: no" in settings
    assert not list(Path(places["lib"]).rglob("*Drones*"))
