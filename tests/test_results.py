"""What a command says about its result: exit codes, notifications and the lists it writes."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest
from beets.library import Item, Library
from requests.exceptions import ConnectionError as NoConnection

from groovedex import albums, cli, config, discography, importer, notify, playlist, soulseek, ui
from groovedex.playlist import Wanted


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "lib"
    root.mkdir()
    db = config.organizer_library_db(root)
    db.parent.mkdir(parents=True, exist_ok=True)
    (root / "o.flac").touch()
    Library(str(db), directory=str(root)).add_album([Item(title="Other", album="Showbiz", artist="Muse", albumartist="Muse", length=200.0,
                                                          path=os.fsencode(root / "o.flac"))])
    return root, db


def run(monkeypatch, *arguments) -> int:
    monkeypatch.setattr(sys, "argv", ["groovedex", *map(str, arguments)])
    try:
        return cli.main()
    except SystemExit as exc:
        return exc.code


def test_a_server_that_is_off_is_no_wrong_use(library, tmp_path, monkeypatch, capsys):
    root, _ = library
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    config.save_user_settings({"slskd_key": "k", "slskd_url": "http://127.0.0.1:9"})
    (tmp_path / "m.csv").write_text('"Track Name","Artist Name(s)"\n"Uno","Muse"\n')
    assert run(monkeypatch, "download", "--from", tmp_path / "m.csv", "--library", root) == 1
    assert "slskd does not answer" in capsys.readouterr().err

    monkeypatch.setattr(discography._api().__class__, "get_json", lambda *_, **__: (_ for _ in ()).throw(NoConnection("down")))
    assert run(monkeypatch, "discography", "Muse", "--library", root) == 1
    err = capsys.readouterr().err
    assert "MusicBrainz did not answer" in err and "usage:" not in err
    assert run(monkeypatch, "download", "--from", tmp_path / "nothing.csv", "--library", root) == 2  # This one is wrong use.


def test_a_download_that_nobody_shares_is_a_problem(monkeypatch):
    class Fake(soulseek.Slskd):
        find = staticmethod(lambda artist, words: [])
        transfers = staticmethod(lambda timeout=0: [])
    monkeypatch.setattr(soulseek, "connect", lambda: Fake("", ""))
    assert soulseek.run([Wanted("Uno", ["Muse"], "Showbiz", 200.0, "")]) == 1
    assert soulseek.run([]) == 0


@pytest.mark.parametrize("step", ["move", "replaygain", "write"])
def test_last_steps_of_an_import_report_a_failure(library, tmp_path, monkeypatch, step):
    root, db = library
    folder = tmp_path / "src/Muse/Showbiz"
    folder.mkdir(parents=True)
    (folder / "1.flac").touch()
    ran = []

    def beets(command, **_):
        ran.append(step_ := next((word for word in ("import", "move", "replaygain", "write") if word in command), ""))
        if step_ == "import":
            lib = Library(str(db), directory=str(root))
            new = [Item(title=str(n), album="New", albumartist="Muse", path=os.fsencode(root / f"{n}/{n}.flac"), rg_track_gain=-1.0) for n in (1, 2)]
            for item in new:
                item.filepath.parent.mkdir(exist_ok=True)
                item.filepath.touch()
            lib.add_album(new)
        return int(step_ == step)
    monkeypatch.setattr(importer, "run_beets", beets)
    monkeypatch.setattr(importer, "not_imported", lambda folders, state: folders)
    monkeypatch.setattr(importer.Item, "from_path", classmethod(lambda cls, path: Item()))
    args = importer.Options(dry_run=False, force=False, auto=True, move=False, fingerprint=False, partial=False, no_lyrics=True, no_check=True, damaged=True)
    assert importer.run([tmp_path / "src"], root, [folder], args, config.organizer_data_dir()) == 1
    assert {"import", "move", "replaygain", "write"} <= set(ran)


def test_lyrics_that_failed_are_a_problem_of_the_import(library, monkeypatch):
    root, db = library
    monkeypatch.setattr(importer, "lyrics_pass", lambda *_, **__: False)
    args = importer.Options(no_lyrics=False, no_check=True, partial=False, force=False, lyrics_jobs=1)
    assert importer.finish_new_tracks(args, root, db, root, root, 0.0, interrupted=False, failed=False) == 1


@pytest.mark.parametrize("bad", ["", "fetchart", "replaygain", "lyrics"])
def test_rematch_reports_a_failure(library, monkeypatch, bad):
    root, db = library
    release = "1c9f1380-2516-4fc9-a3e6-f9f61941d090"

    def beets(command, **_):
        if "import" in command:
            [album] = Library(str(db), directory=str(root)).albums()
            album.mb_albumid = release
            album.store()
        return int(bool(bad) and bad in command)
    for module in (albums, importer):
        monkeypatch.setattr(module, "run_beets", beets)
    monkeypatch.setattr(albums, "lyrics_pass", lambda *_, **__: bad != "lyrics")
    monkeypatch.setattr(albums, "run_check", lambda *_, **__: 0)
    assert albums.rematch(root, db, config.organizer_data_dir(), root, release, 1) == int(bool(bad))


def test_a_preview_sends_no_notification(library, tmp_path, monkeypatch):
    root, _ = library
    (tmp_path / "src/A/B").mkdir(parents=True)
    (tmp_path / "src/A/B/1.flac").touch()
    sent = []
    monkeypatch.setattr(notify, "send", sent.append)
    monkeypatch.setattr(importer, "preview_albums", lambda *_: 0)
    assert run(monkeypatch, "import", tmp_path / "src", "--library", root, "--auto", "--dry-run", "--notify") == 0
    assert sent == []


def test_a_notification_counts_only_its_own_albums(library, monkeypatch):
    root, db = library
    sent = []
    monkeypatch.setattr(notify, "send", sent.append)

    def add(name):
        (root / name).touch()
        Library(str(db), directory=str(root)).add_album([Item(title=name, album=name, albumartist="Muse", path=os.fsencode(root / name))])

    def waits_and_imports(sources, destination, folders, args, data_dir):
        add("by another run.flac")  # While this one waits for the lock.
        time.sleep(0.01)
        args.started = time.time()
        add("mine.flac")
        return 0
    monkeypatch.setattr(notify, "run_import", waits_and_imports)
    notify.import_and_notify([], root, [], importer.Options(), root)
    monkeypatch.setattr(notify, "run_import", lambda *_: add("again another.flac") or 0)  # It had nothing to import.
    notify.import_and_notify([], root, [], importer.Options(), root)
    assert sent == ["Added music to 1 album", ""]


@pytest.mark.parametrize(("name", "text"), [
    ("a.csv", "Track URI,Track Name,Artist Name(s),Album Name\nspotify:track:1,Uno,Muse,Showbiz\n"), ("a.csv", "my notes\n"),
    ("a.m3u8", "#EXTM3U\n#EXTINF:1,Muse - Uno\n../Muse/01 Uno.flac\n"), ("a.csv", "")])
def test_a_list_that_groovedex_did_not_write_stays(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    assert not playlist.write_missing(path, []) and path.read_text() == text
    assert not playlist.write_missing_links(path, []) and path.read_text() == text


def test_a_trash_that_fails_deletes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    for name in ("Good", "Bad"):
        (tmp_path / "in" / name).mkdir(parents=True)
        (tmp_path / "in" / name / "1.flac").write_text(name)
    site = ui.Site(tmp_path / "lib", [tmp_path / "in"], None)
    good, bad = tmp_path / "in/Good", tmp_path / "in/Bad"
    bad.chmod(0o500)
    with pytest.raises(ValueError, match="Bad: cannot be moved to the trash: .*Permission denied"):
        site.trash([str(bad), str(good)])
    assert (bad / "1.flac").read_text() == "Bad" and not good.exists()
    assert Path(os.environ["XDG_DATA_HOME"], "Trash/files/Good/1.flac").read_text() == "Good"  # The real trash, in a folder of the tests.
    bad.chmod(0o700)
