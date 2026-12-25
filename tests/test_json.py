"""Each command with --json: the keys of its `data`, its steps and its problems, as contracts/records.md lists them."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from beets.library import Library
from test_groovedex import noise

from groovedex import cli, config, discography, hires, importer, lyrics, missing, records, replaced, soulseek
from groovedex.fields import open_library

CONTRACT = Path(__file__).parents[1] / "specs/001-cli-engine/contracts/records.md"
pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
GROUP = "1c9f1380-2516-4fc9-a3e6-f9f61941d090"


@pytest.fixture
def groovedex(tmp_path, monkeypatch, capfd):
    """Runs a command with --json. Returns its result, its problems and its steps."""
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    monkeypatch.setattr(cli, "CONFIG_PATH", tmp_path / "config.toml")
    config.save_user_settings({"library": str(tmp_path / "lib"), "slskd_key": "k"})

    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, arguments), "--json"])
        code = cli.main()
        out, err = capfd.readouterr()
        *found, result = map(json.loads, out.splitlines())
        assert result["type"] == "result" and result["code"] == code and "result" not in {one["type"] for one in found}, err
        problems = [one for one in found if one["type"] == "problem"]
        assert len(problems) == result["problems"]
        steps = [one for one in found if one["type"] == "progress"]
        assert all(one["step"] in records.STEPS and (one["done"] is None or 0 <= one["done"] <= one["total"]) for one in steps)
        return result, problems, steps
    return run


def fill(tmp_path, *albums) -> dict[str, Path]:
    """Albums (name, titles, bits) in the library, with files."""
    root = tmp_path / "lib"
    library = Library(str(config.organizer_library_db(root)), directory=str(root))
    from beets.library import Item
    folders = {}
    for name, titles, bits in albums:
        folders[name] = folder = root / f"Art/2001 - {name}"
        for number, title in enumerate(titles, 1):
            noise(folder / f"01-0{number} - {title}.flac", bits, title=title, track=number, album=name)
        added = library.add_album([Item.from_path(os.fsencode(path)) for path in sorted(folder.glob("*.flac"))])
        added.mb_releasegroupid = GROUP
        added.store()
    return folders


def test_the_table_is_that_of_the_contract():
    listed = {}
    for forms, keys in re.findall(r"^\| ((?:`[^`]+`(?:, )?)+) \| (.+) \|$", CONTRACT.read_text().split("## `data` of the result")[1], re.MULTILINE):
        for form in re.findall(r"`([^`]+)`", forms):
            listed[form] = {key for key in re.findall(r"`([^`]+)`", keys) if key.isidentifier()} - {"new"}
    assert listed.keys() <= records.DATA.keys()
    listed["replaced"], listed["replaced --restore"], listed["replaced --delete"] = {"files", "covers", "extras"}, {"restored"}, {"deleted"}
    listed["auto"], listed["album better"] = listed["import"], listed["download"]
    for form, keys in records.DATA.items():
        if form.endswith((" --hide", " --show", " --save", " --unsave", " --fine", " --not-fine")):
            listed[form] = {"changed"}  # The contract says it once for all of them.
        assert set(keys) - {"dry_run"} == listed[form], form


def test_import(tmp_path, groovedex):
    source = tmp_path / "in"
    noise(source / "Art/Good/1.flac", title="One", track=1, album="Good")
    noise(source / "Art/Late/1.flac", title="Two", track=1, album="Late")
    (source / "Art/Late/2.flac.part").touch()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=1:s=64x64", "-c:v", "mpeg4", "-f", "mp4",
                    str(source / "Art/Good/2.m4a")], check=True)
    new = str(tmp_path / "lib/Art/2001 - Good")
    preview, problems, steps = groovedex("import", source, "--as-is", "--dry-run")
    assert preview["data"]["dry_run"] is True and preview["data"]["added"] == [{"artist": "Art", "album": "Good", "folder": new}]
    assert not (tmp_path / "lib").exists() and steps[-1]["step"] == "unchanged" and "found" in {one["step"] for one in steps}

    result, problems, steps = groovedex("import", source, "--as-is", "--no-lyrics")
    assert result["command"] == "import" and result["data"] == {
        "added": [{"artist": "Art", "album": "Good", "folder": new}], "dry_run": False,
        "skipped": [{"folder": str(source / "Art/Late"), "reason": "downloading"}], "videos": [str(source / "Art/Good/2.m4a")]}
    # A made-up song has no cover. The network is not there.
    assert {one["problem"] for one in problems} == {"no cover"} and result["outcome"] == "problems"
    assert problems[0]["path"].startswith("Art/2001 - Good/") and Path(new).is_dir()
    [song] = open_library(tmp_path / "lib", config.organizer_library_db(tmp_path / "lib")).items()
    assert os.fsdecode(song.source_path) == str(source / "Art/Good/1.flac")
    good = [one["step"] for one in steps if one["path"] == str(source / "Art/Good")]
    assert [step for step in good if step in records.ENDS] == ["done", "unchanged"] and {"gain", "cover", "files"} <= set(good)
    assert [one["step"] for one in steps if one["path"] is None] == ["check"]

    result, problems, steps = groovedex("import", source, "--as-is", "--no-lyrics")  # Nothing new.
    assert (result["outcome"], result["data"]["added"], [one["step"] for one in steps]) == ("ok", [], ["unchanged"])


def test_what_an_import_leaves(tmp_path, groovedex, monkeypatch):
    """Without a sure match: no problem. A full disk and an error of beets: problems, for each folder."""
    source = tmp_path / "in"
    for name in ("A", "B"):
        noise(source / f"Art/{name}/1.flac", title=name, track=1, album=name)
    config_db = config.organizer_library_db(tmp_path / "lib")

    def skipping(command, **_):
        if "import" in command:
            log = Path(command[command.index("-l") + 1])
            log.write_text((log.read_text() if log.exists() else "") + f"skip {source}/Art/A\n")
        return int("import" in command)
    monkeypatch.setattr(importer, "run_beets", skipping)
    result, problems, _ = groovedex("import", source, "--auto")
    assert result["data"]["skipped"] == [{"folder": str(source / "Art/A"), "reason": "no sure match"}]
    assert [(one["problem"], one["path"]) for one in problems] == [("not imported", str(source / "Art/B"))] and "beets" in problems[0]["text"]
    assert config_db.with_suffix(".import.log").exists()

    monkeypatch.setattr(importer, "lacks_space", lambda *_: "Not enough space")
    result, problems, steps = groovedex("import", source, "--auto")
    assert [(one["problem"], one["path"], one["text"]) for one in problems] == [
        ("not imported", str(source / "Art" / name), "Not enough space") for name in "AB"]
    assert result["outcome"] == "problems" and [one["step"] for one in steps] == ["failed", "failed"]


def test_check_and_lyrics(tmp_path, groovedex, monkeypatch):
    fill(tmp_path, ("Alb", ["One", "Two"], 16))
    (tmp_path / "lib/extra.flac").write_bytes(b"no music")
    result, problems, steps = groovedex("check")
    assert result["data"]["checked"] == 3 and result["data"]["lyrics"] == {"word": 0, "line": 0, "plain": 0, "none": 2}
    assert {(one["kind"], one["path"]) for one in result["data"]["warnings"]} >= {("no synced lyrics", "Art/2001 - Alb/01-01 - One.flac")}
    assert {(one["problem"], one["path"]) for one in problems} >= {
        ("unreadable", "extra.flac"), ("not in the beets database", "extra.flac"), ("no cover", "Art/2001 - Alb/01-01 - One.flac")}
    assert [(one["step"], one["done"], one["total"]) for one in steps] == [("song", number, 3) for number in (1, 2, 3)]

    monkeypatch.setattr(lyrics, "upgrade_track_lyrics", lambda path, *_: ("line" if "One" in path.name else "none", []))
    result, problems, steps = groovedex("lyrics")
    assert result["data"] == {"word": 0, "line": 1, "plain": 0, "none": 2, "kept": 0, "dry_run": False} and result["outcome"] == "ok" and len(steps) == 3
    monkeypatch.setattr(lyrics, "run_beets", lambda *_, **__: 1)
    result, problems, _ = groovedex("lyrics")
    assert [one["problem"] for one in problems] == ["step failed"] and result["code"] == 1


def test_missing_and_download(tmp_path, groovedex, monkeypatch):
    fill(tmp_path, ("Alb", ["One"], 16))
    row = "Art - Alb\t2\tTwo\tArt\tAlb\t3:20\trec\tArt\t\t"
    monkeypatch.setattr(missing.subprocess, "run", lambda *_, **__: subprocess.CompletedProcess([], 0, row, ""))
    song = {"id": "Art / Alb / Two", "artist": "Art", "album": "Alb", "title": "Two", "seconds": 200}
    result, *_ = groovedex("download", "--list", "--no-fingerprint", "-o", tmp_path / "m.csv")
    assert (result["command"], result["data"]) == ("download", {"songs": [song]})
    monkeypatch.setattr(missing.subprocess, "run", lambda *_, **__: subprocess.CompletedProcess([], 0, "", "Error: no answer"))
    result, *_ = groovedex("download", "--list", "-o", tmp_path / "m.csv")
    assert (result["outcome"], result["data"]) == ("failed", {"songs": []}) and "no answer" in result["error"]

    class Fake(soulseek.Slskd):
        transfers = staticmethod(lambda timeout=0: [])
    monkeypatch.setattr(soulseek, "connect", lambda: Fake("", ""))
    monkeypatch.setattr(soulseek, "ask", lambda slskd, song, transfers: True)
    result, problems, steps = groovedex("download", "--from", tmp_path / "m.csv")
    assert result["data"] == {"asked": [song["id"]], "not_found": []} and (steps[0]["done"], steps[0]["total"]) == (1, 1)
    monkeypatch.setattr(soulseek, "ask", lambda slskd, song, transfers: False)
    result, problems, _ = groovedex("download", "--from", tmp_path / "m.csv")
    assert result["data"] == {"asked": [], "not_found": [song["id"]]}
    assert [(one["problem"], one["path"]) for one in problems] == [("not downloaded", song["id"])]


def test_discography_better_and_repair(tmp_path, groovedex, monkeypatch):
    folder = fill(tmp_path, ("Alb", ["One"], 16))["Alb"]
    found = {"id": GROUP, "title": "Alb", "kind": "Albums", "date": "2001-02-03", "other": 1}
    artist = {"id": GROUP, "name": "Art", "details": ["GB"], "exact": True}
    monkeypatch.setattr(discography, "find_artists", lambda name: [artist] if name == "Art" else [artist, artist])
    monkeypatch.setattr(discography, "albums_by", lambda *_: [found])
    monkeypatch.setattr(soulseek, "connect", lambda: None)
    monkeypatch.setattr(discography.Downloads, "look_later", lambda *_: None)
    result, *_ = groovedex("discography", "Art")
    [album] = result["data"]["albums"]
    assert album == {"id": GROUP, "title": "Alb", "kind": "Albums", "date": "2001-02-03", "mark": album["mark"]} and result["data"]["artists"] == []
    result, *_ = groovedex("discography", "Ar")
    assert result["outcome"] == "failed" and result["data"]["artists"] == [{"id": GROUP, "name": "Art", "details": ["GB"]}] * 2

    monkeypatch.setattr(discography.Downloads, "album", lambda *_: True)
    for command in (("discography", "Art", "--download", GROUP), ("album", "better", folder)):
        result, *_ = groovedex(*command)
        assert result["data"] == {"asked": [GROUP], "not_found": []} and result["outcome"] == "ok"
    assert result["command"] == "album better"
    monkeypatch.setattr(discography.Downloads, "album", lambda *_: False)
    result, [problem], _ = groovedex("discography", "Art", "--download", GROUP)
    assert (problem["problem"], problem["path"], result["data"]) == ("not downloaded", GROUP, {"asked": [], "not_found": [GROUP]})

    def busy(*_):
        raise config.Failed("MusicBrainz did not answer")
    monkeypatch.setattr(discography.Downloads, "album", busy)
    result, [problem], _ = groovedex("discography", "Art", "--download", GROUP)
    assert problem["problem"] == "service" and "MusicBrainz" in problem["text"]
    result, *_ = groovedex("download", "--repair")
    assert (result["command"], result["outcome"], result["data"]) == ("download", "ok", {"asked": [], "not_found": []})


def test_dedupe_remove_and_replaced(tmp_path, groovedex, monkeypatch):
    folders = fill(tmp_path, ("Alb", ["One"], 16), ("Deluxe", ["One", "Two"], 16), ("Else", ["Three"], 24))
    small, large = str(folders["Alb"]), str(folders["Deluxe"])
    result, problems, steps = groovedex("dedupe", "--dry-run", "--no-fingerprint")
    [row] = result["data"]["albums"]
    assert (row["folder"], row["kept"]["folder"], row["reasons"], row["lost"]) == (small, large, [], [])
    assert row["songs"] == [{"title": "One", "quality": "16/44.1", "kept": "16/44.1"}]
    assert result["data"]["removed"] == [small] and result["data"]["dry_run"] is True and Path(small).exists()
    assert {(one["step"], one["path"], one["total"]) for one in steps} == {("album", small, 1)}
    result, *_ = groovedex("dedupe", "--yes", "--no-fingerprint")
    assert result["data"]["removed"] == [small] and result["data"]["dry_run"] is False and not Path(small).exists()
    result, *_ = groovedex("dedupe", "--yes")
    assert (result["outcome"], result["data"]) == ("ok", {"albums": [], "removed": [], "dry_run": False})

    result, *_ = groovedex("replaced")
    [file] = result["data"]["files"]
    result, *_ = groovedex("replaced", "--restore", file)
    assert result["data"] == {"restored": [file], "dry_run": False} and Path(small).exists()
    result, *_ = groovedex("album", "remove", small, "--yes")
    assert (result["command"], result["data"]) == ("album remove", {"removed": [small], "dry_run": False})
    result, *_ = groovedex("replaced", "--delete", file, "--yes")
    assert result["data"] == {"deleted": [file], "dry_run": False} and groovedex("replaced")[0]["data"] == {"files": [], "covers": [], "extras": []}

    def full(*_):
        raise OSError("No space left")
    monkeypatch.setattr(replaced, "remove", full)
    result, [problem], _ = groovedex("album", "remove", folders["Else"], "--yes")
    assert (problem["problem"], problem["path"], problem["text"]) == ("not removed", str(folders["Else"]), "No space left")
    assert result["data"] == {"removed": [], "dry_run": False}


def test_a_dry_run_says_what_would_be(tmp_path, groovedex, monkeypatch):
    folder = fill(tmp_path, ("Alb", ["One"], 16))["Alb"]
    old = replaced.replaced_dir(config.organizer_library_db(tmp_path / "lib")) / "Art/Old/1.flac"
    noise(old, title="Old", track=1, album="Old")
    groovedex("backup", "-o", tmp_path / "b.zip")
    (tmp_path / "p.csv").write_text('"Track Name","Artist Name(s)","Album Name"\n"One","Art","Alb"\n')
    monkeypatch.setattr(lyrics, "upgrade_track_lyrics", lambda *_: ("line", []))
    other = {"artist": "Art", "album": "Other", "folder": "/x"}

    def beets(command, **_):
        Path(command[command.index("-c") + 1]).with_name("library.planned.json").write_text(json.dumps([other]))
        return 0
    monkeypatch.setattr(importer, "run_beets", beets)
    for words, data in (
            (("album", "remove", folder), {"removed": [str(folder)]}), (("album", "rematch", folder, "--release", GROUP), {"album": other}),
            (("replaced", "--restore", "Art/Old"), {"restored": ["Art/Old/1.flac"]}), (("replaced", "--delete", "Art/Old"), {"deleted": ["Art/Old/1.flac"]}),
            (("backup", "--restore", tmp_path / "b.zip"), {"file": str(tmp_path / "b.zip")}),
            (("playlist", tmp_path / "p.csv"), {"file": str(tmp_path / "lib/p.m3u8"), "change": "created", "missing": [], "found": [FOUND | {"seconds": None}]}),
            (("lyrics",), {"word": 0, "line": 1, "plain": 0, "none": 0, "kept": 0})):
        result, *_ = groovedex(*words, "--dry-run")
        assert (result["outcome"], result["data"]) == ("ok", data | {"dry_run": True}), words


FOUND = {"id": "Art / Alb / One", "artist": "Art", "album": "Alb", "title": "One", "seconds": 1, "item": 1, "how": "title"}


def test_backup_playlist_diff_and_hires(tmp_path, groovedex, monkeypatch):
    fill(tmp_path, ("Alb", ["One", "Two"], 16), ("Mine", ["Three"], 16))
    result, *_ = groovedex("backup", "-o", tmp_path / "b.zip")
    assert result["data"] == {"file": str(tmp_path / "b.zip"), "dry_run": False} and (tmp_path / "b.zip").exists()
    (tmp_path / "p.csv").write_text('"Track Name","Artist Name(s)","Album Name","Duration (ms)"\n"One","Art","Alb","1000"\n"Absent","Art","Alb","1000"\n')
    result, *_ = groovedex("playlist", tmp_path / "p.csv")
    data = {"dry_run": False, "file": str(tmp_path / "lib/p.m3u8"), "change": "created", "missing": [
        {"id": "Art / Alb / Absent", "artist": "Art", "album": "Alb", "title": "Absent", "seconds": 1}], "found": [FOUND]}
    assert result["data"] == data
    (tmp_path / "p.csv").write_text('"Track Name","Artist Name(s)","Album Name","Duration (ms)"\n"Three","Art","Mine","1000"\n"Ones","Art","Alb","1000"\n')
    result, *_ = groovedex("playlist", tmp_path / "p.csv", "--dry-run")
    assert result["data"]["change"] == "updated" and [(song["title"], song["item"], song["how"]) for song in result["data"]["found"]] == [("Three", 3, "title"), ("Ones", 1, "close title")]
    groovedex("playlist", tmp_path / "p.csv", "--yes")
    result, *_ = groovedex("playlist", tmp_path / "p.csv", "--dry-run")
    assert result["data"]["change"] == "same"
    noise(tmp_path / "old/Art/Alb/1.flac", 24, title="One", track=1, album="Alb")
    noise(tmp_path / "old/Art/Theirs/1.flac", 16, title="Four", track=1, album="Theirs")
    result, *_ = groovedex("diff", tmp_path / "old")
    one = {"tracks": 1, "quality": "16-bit/44.1 kHz"}
    assert result["data"] == {
        "only_first": [{"name": "Art - Mine"} | one], "only_second": [{"name": "Art - Theirs"} | one],
        "missing": [{"name": "Art - Alb", "first": [], "second": ["Two"]}],
        "better": [{"name": "Art - Alb", "first": "16-bit/44.1 kHz", "second": "24-bit/44.1 kHz", "best": "second"}]}
    monkeypatch.setattr(hires, "NO_HIRES_PATH", tmp_path / "no.txt")
    result, *_ = groovedex("hi-res")
    assert [(album["artist"], album["album"]) for album in result["data"]["albums"]] == [("Art", "Alb"), ("Art", "Mine")]
    assert all(album["link"].startswith("https://") for album in result["data"]["albums"])


def test_marks_and_settings(tmp_path, groovedex, monkeypatch):
    folders = fill(tmp_path, ("Alb", ["One"], 16))
    db, song = config.organizer_library_db(tmp_path / "lib"), folders["Alb"] / "01-01 - One.flac"
    result, problems, steps = groovedex("check", "--new-audio")
    assert result["data"] == {"checked": 1, "lyrics": {}, "warnings": []} and [(one["step"], one["total"]) for one in steps] == [("song", 1)]
    config.verdicts_path(db).write_text(json.dumps({str(song): {"stamp": "", "notes": ["bad"], "ok": False}}))
    discography.set_hidden(db, {GROUP}, True)
    for words, back, name in ((("check", "--fine", song), "--not-fine", str(song)), (("hi-res", "--hide", "Art - Alb"), "--show", "Art - Alb"),
                              (("download", "--hide", "Art / Alb / One"), "--show", "Art / Alb / One")):
        for option, changed in ((words[1], [name]), (words[1], []), (back, [name])):
            result, problems, _ = groovedex(words[0], option, words[2])
            assert result["command"] == words[0] and result["data"] == {"changed": changed} and result["outcome"] == "ok", (words, option)
    result, *_ = groovedex("config", "library")
    assert result["data"] == {"settings": {"library": str(tmp_path / "lib")}}
    result, *_ = groovedex("config", "keep=clean")
    assert result["data"] == {"settings": {"keep": "clean"}}
    settings = groovedex("config")[0]["data"]["settings"]
    assert set(settings) == set(config.SETTINGS) and settings["slskd_key"] is True and settings["source"] == []


def test_an_error_nobody_expected_is_a_result_too(tmp_path, groovedex, monkeypatch, capfd):
    (tmp_path / "lib").mkdir()

    def broken(*_, **__):
        raise RuntimeError("a bug")
    monkeypatch.setattr(cli, "run_check", broken)
    with pytest.raises(RuntimeError):
        groovedex("check")
    [result] = map(json.loads, capfd.readouterr().out.splitlines())
    assert (result["outcome"], result["code"], result["error"]) == ("failed", 1, "RuntimeError: a bug")


def test_search_stats_and_album_info(tmp_path, groovedex):
    folders = fill(tmp_path, ("Alb", ["One", "Two"], 16), ("Else", ["Three"], 24))
    result, *_ = groovedex("search", "title:one")
    [song] = result["data"]["songs"]
    assert song == {"id": song["id"], "artist": "Art", "album": "Alb", "title": "One", "seconds": 1, "path": str(folders["Alb"] / "01-01 - One.flac")}
    result, *_ = groovedex("search", "--albums", "-o", tmp_path / "list.csv", " -bitdepth:24")
    [album] = result["data"]["albums"]
    assert album == {"id": album["id"], "artist": "Art", "album": "Alb", "year": 2001, "tracks": 2, "quality": "16/44.1", "genres": [], "folder": str(folders["Alb"])}
    assert result["data"]["file"] == str(tmp_path / "list.csv") and (tmp_path / "list.csv").read_text().splitlines()[1] == f"{album['id']},Art,Alb,2001,2,16/44.1,,{folders['Alb']}"
    result, *_ = groovedex("search", "title:nobody")
    assert result["outcome"] == "ok" and result["data"] == {"songs": [], "file": None}

    result, *_ = groovedex("stats")
    size = sum(path.stat().st_size for folder in folders.values() for path in folder.iterdir())
    assert result["data"] == {"songs": 3, "seconds": 3, "bytes": size, "by": {"decade": {"2000s": 2}, "format": {"FLAC": 2}, "genre": {"": 2}, "broad genre": {"": 2}, "country": {"": 2}}}
    result, *_ = groovedex("stats", "bitdepth:24")
    assert result["data"]["songs"] == 1

    result, *_ = groovedex("album", "info", folders["Alb"])
    assert (result["command"], result["data"]["album"]["album"], [song["title"] for song in result["data"]["songs"]]) == ("album info", "Alb", ["One", "Two"])
