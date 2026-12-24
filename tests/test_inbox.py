"""`tunedex inbox`: the folders that wait, those taken off the list, and the trash."""

import json
import os
import sys
from pathlib import Path

import pytest

from tunedex import cli, config, discography, importer, inbox


@pytest.fixture
def places(tmp_path):
    """(library, database, source) with the album folders A, B, C and D/CD 1, D/CD 2."""
    source = tmp_path / "in"
    for name in ("A", "B", "C", "D/CD 1", "D/CD 2"):
        (source / name).mkdir(parents=True)
        (source / name / "1.flac").touch()
    config.save_user_settings({"library": str(tmp_path / "lib"), "source": str(source)})
    return tmp_path / "lib", config.organizer_library_db(tmp_path / "lib"), source


@pytest.fixture
def tunedex(monkeypatch, capfd):
    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["tunedex", "inbox", *map(str, arguments), "--json"])
        code = cli.main()
        out, err = capfd.readouterr()
        found = [json.loads(line) for line in out.splitlines()]
        return code, found[-1] if found else None, err
    return run


def test_folders_and_their_state(places, tunedex, tmp_path):
    _, db, source = places
    (source / "B/2.flac.part").touch()
    db.with_suffix(".import.log").write_text(f"skip {source}/C\n")
    code, result, _ = tunedex("--hide", source / "A", "--hide", str(source / "D") + "/")
    assert code == 0 and result["command"] == "inbox" and result["data"] == {"changed": [str(source / "A"), str(source / "D")]}
    assert tunedex("--hide", source / "A")[1]["data"] == {"changed": []}  # Already.
    states = {Path(row["path"]).name: row["state"] for row in tunedex()[1]["data"]["folders"]}
    assert states == {"A": "hidden", "B": "downloading", "C": "skipped", "D": "hidden"}
    assert tunedex("--show", source / "A")[1]["data"] == {"changed": [str(source / "A")]}
    assert (source / "A/1.flac").exists() and [folder.name for folder in inbox.hidden_folders(db)] == ["D"]
    (tmp_path / "other/E").mkdir(parents=True)
    (tmp_path / "other/E/1.flac").touch()
    paths = [row["path"] for row in tunedex("--source", tmp_path / "other")[1]["data"]["folders"] if row["state"] == "new"]
    assert paths == [str(tmp_path / "other/E")]


def test_wrong_use_changes_nothing(places, tunedex):
    _, db, source = places
    for words in (("--hide", source / "gone"), ("--hide", source), ("--show", source / "A"), ("--hide", source / "A", "--show", source / "A"),
                  ("--trash", source / "A"), ("--yes",), ("--trash", source.parent, "--yes")):
        code, result, err = tunedex(*words)
        assert (code, result) == (2, None) and err, words
    assert inbox.hidden_folders(db) == [] and (source / "A/1.flac").exists()


def test_trash(places, tunedex, monkeypatch):
    library, db, source = places
    monkeypatch.setattr(discography, "downloads_of", lambda folders, db: {folder.path: f"group {folder.path.name}" for folder in folders})
    trashed = Path(os.environ["XDG_DATA_HOME"], "Trash/files")
    monkeypatch.setattr(inbox, "send2trash", lambda path: (trashed.mkdir(parents=True, exist_ok=True), path.rename(trashed / path.name)))
    code, result, _ = tunedex("--trash", source / "A", "--dry-run")
    assert code == 0 and result["data"] == {"removed": [str(source / "A")], "dry_run": True} and (source / "A").exists()
    with importer.wait_for_lock(config.organizer_data_dir()):  # An import runs: this need not wait for it.
        code, result, _ = tunedex("--trash", source / "A", "--trash", source / "D", "--yes")
    assert code == 0 and result["data"] == {"removed": [str(source / "A"), str(source / "D")], "dry_run": False}
    assert (trashed / "D/CD 1/1.flac").exists() and not (source / "D").exists()
    assert discography.read_hidden(db) == {"group A", "group D"}  # tunedex does not get them again.


@pytest.mark.parametrize("why", ["still downloading", "queue of imports", "other albums"])
def test_what_the_trash_refuses(places, tunedex, why):
    _, db, source = places
    folder = source / "A"
    if why == "still downloading":
        (folder / "2.flac.part").touch()
    elif why == "queue of imports":
        inbox.queue_path(db).write_text(json.dumps([{"tool": "repair", "albums": ["x"]}, {"tool": "import", "folders": [str(source / "B"), str(folder)]}]))
    else:
        (folder / "Inside").mkdir()
        (folder / "Inside/1.flac").touch()
        config.save_user_settings({"source": [str(source), str(folder / "Inside")]})
    code, result, err = tunedex("--trash", folder, "--trash", source / "C", "--yes")
    # Sources in one another are refused before that.
    assert code != 0 and (result is None or why in result["error"]) and (folder / "1.flac").exists() and (source / "C").exists(), err
