"""The settings file and the folders of groovedex."""

import io
import json
import os
import subprocess
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from beets.library import Item, Library

from groovedex import cli, config, importer

PATHS = """
import json
from groovedex import auto, config
print(json.dumps([str(config.CONFIG_PATH), str(config.organizer_data_dir()), str(auto.unit_dir())]))
"""


@pytest.mark.parametrize("own", [False, True])
def test_folders_of_settings_data_and_units(tmp_path, own):
    unset = ("XDG_CONFIG_HOME", "XDG_DATA_HOME")
    env = {name: value for name, value in os.environ.items() if name not in unset} | {"HOME": str(tmp_path)}
    settings, data = (tmp_path / "s", tmp_path / "d") if own else (tmp_path / ".config", tmp_path / ".local" / "share")
    if own:
        env |= {"XDG_CONFIG_HOME": str(settings), "XDG_DATA_HOME": str(data)}
    result = subprocess.run([sys.executable, "-c", PATHS], env=env, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [
        str(settings / "groovedex" / "config.toml"), str(data / "groovedex"), str(settings / "systemd" / "user")]


def test_where_songs_and_covers_come_from():
    import yaml
    library, db = Path("/d"), Path("/x.db")
    normal = yaml.safe_load(config.make_config(library, db))
    assert "importsource" in normal["plugins"] and normal["fetchart"]["store_source"] is True
    assert "suggest_removal" not in normal.get("importsource", {})  # It would offer to delete the source.
    preview = yaml.safe_load(config.make_config(library, db, preview=True))
    assert "importsource" not in preview["plugins"] and "fetchart" not in preview
    # The files of a rematch are in the library: that is not where they came from.
    assert "importsource" not in yaml.safe_load(config.make_config(library, db, rematch=True))["plugins"]


def test_comments_of_the_settings_stay(tmp_path, monkeypatch):
    path = tmp_path / "dotfiles.toml"
    (tmp_path / "config.toml").symlink_to(path)
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    path.write_text("""# top
"library" = "/a"  # the good one
source = [
  "/x",  # torrents
  # the other disk
  "/y",  # vinyl
]

[mine]
library = "no"  # not ours
""")
    path.chmod(0o644)
    config.save_user_settings({"library": "/ü", "source": ["/y", "/z"], "keep": "clean"})
    assert (tmp_path / "config.toml").is_symlink() and path.stat().st_mode & 0o777 == 0o644
    text = path.read_text()
    for kept in ("# top", '"library" = "/ü"  # the good one', "# the other disk", '"/y",  # vinyl', 'library = "no"  # not ours'):
        assert kept in text
    assert config.user_setting("keep") == "clean" and [str(folder) for folder in config.user_sources()] == ["/y", "/z"]
    config.save_user_settings({"source": ["/z", "/y"], "slskd_key": "secret"})
    assert [str(folder) for folder in config.user_sources()] == ["/z", "/y"] and path.stat().st_mode & 0o777 == 0o600


@pytest.fixture
def person(tmp_path, monkeypatch, capfd):
    """Runs `groovedex config`. Returns its code, its output and its errors."""
    (tmp_path / "in").mkdir()

    def run(*words, stdin=""):
        monkeypatch.setattr(sys, "argv", ["groovedex", "config", *words])
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        code = cli.main()
        return code, *capfd.readouterr()
    return run


def wrong_values(folder) -> list[dict[str, str]]:
    """What `config` refuses, of the settings that the setup screen of the page can send too. A line for each source."""
    return [{"source": f"{folder}/gone"}, {"source": f"{folder}/lib/x"}, {"source": f"{folder}/in\n{folder}/in/A"}, {"library": ""},
            {"slskd_url": "localhost:5030"}, {"slskd_url": "file:///etc"}]


def as_words(values: dict[str, str]) -> list[str]:
    return [f"{name}={line}" for name, value in values.items() for line in value.split("\n")]


def test_config_sets_all_or_none(tmp_path, person):
    library, source = tmp_path / "lib", tmp_path / "in"
    assert person(f"library={library}", f"source={source}", "keep=clean")[0] == 0
    before = config.CONFIG_PATH.read_text()
    (tmp_path / "in2").mkdir()
    for wrong in (["keep=radio", "prefer=small"], ["keep=loud"], ["bad=1"], ["keep=radio", "library"],
                  ["keep=radio", "keep=clean"], ["keep=radio", "slskd_key=secret"], ["keep=radio", "slskd_key=-"],
                  *(["keep=radio", *as_words(values)] for values in wrong_values(tmp_path))):
        code, out, err = person(*wrong)
        assert code == 2 and err and config.CONFIG_PATH.read_text() == before, wrong
    assert person("keep=", f"source={source}", f"source={tmp_path}/in2")[0] == 0
    assert config.user_setting("keep") == "" and config.user_sources() == [source, tmp_path / "in2"]
    assert person(f"library={source}", f"source={library}")[0] == 2  # `lib` does not exist.
    library.mkdir()
    assert person(f"library={source}", f"source={library}")[0] == 0  # Both move at once.
    assert (config.configured_library(), config.user_sources()) == (source, [library])
    library.rmdir()
    assert person(f"source={library}", "keep=clean")[0] == 0  # Its drive is not there now.


def test_config_corrects_a_wrong_file(tmp_path, person):
    config.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.CONFIG_PATH.write_text('library = 3\nkeep = "loud"\n')
    assert "keep = loud" in person()[1]
    assert person("keep=clean", f"library={tmp_path / 'lib'}")[0] == 0 and config.user_setting("keep") == "clean"
    config.CONFIG_PATH.write_text("library = [")
    code, _, err = person("keep=clean")
    assert code != 0 and str(config.CONFIG_PATH) in err and config.CONFIG_PATH.read_text() == "library = ["


def test_config_never_shows_a_key(person):
    said = [person("slskd_key=-", "genius_token=-", stdin="secret1\nsecret2\n"), person(), person("slskd_key"), person("--json")]
    assert config.user_setting("slskd_key") == "secret1" and config.user_setting("genius_token") == "secret2"
    assert all(code == 0 and "secret" not in out + err for code, out, err in said) and "slskd_key = set" in said[1][1]
    assert json.loads(said[3][1])["data"]["settings"]["slskd_key"] is True
    code, _, err = person("genius_token=other")
    assert code == 2 and "other programs" in err and "genius_token=-" in err
    assert person("slskd_key=")[0] == 0 and config.user_setting("slskd_key") == ""


def test_config_with_a_relative_folder(tmp_path, person, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert person("library=lib", "source=in")[0] == 0
    assert (config.configured_library(), config.user_sources()) == (tmp_path / "lib", [tmp_path / "in"])


def test_the_library_stays_while_a_task_runs(tmp_path, person):
    person(f"library={tmp_path / 'lib'}")
    with importer.wait_for_lock(config.organizer_data_dir()):
        code, _, err = person(f"library={tmp_path / 'other'}")
        assert code == 1 and "task runs" in err and config.configured_library() == tmp_path / "lib"
        assert person("keep=clean", f"library={tmp_path / 'lib'}")[0] == 0


def test_two_saves_at_once_lose_nothing(monkeypatch):
    read = config.read_settings
    monkeypatch.setattr(config, "read_settings", lambda: (read(), time.sleep(0.05))[0])
    values = {"keep": "clean", "prefer": "standard", "slskd_url": "http://localhost:1", "genius_token": "x", "slskd_key": "y"}
    with ThreadPoolExecutor() as pool:
        list(pool.map(lambda pair: config.change_settings(dict([pair])), values.items()))
    assert config.read_settings() == values


class Rude(BaseHTTPRequestHandler):
    """A service that answers each request with an error that has the key in it."""
    def answer(self):
        text = f"no: {self.headers}".encode()
        self.send_response(400)
        self.end_headers()
        self.wfile.write(text)
    do_GET = do_POST = do_DELETE = answer

    def log_message(self, *_):
        pass


@pytest.mark.parametrize("key", ["SECRET1-of-16-chars", "SECRET1-of-16-chars\\n", "SECRET1-of-16-charsü€"])
def test_no_command_shows_a_key(tmp_path, key):
    """In no output, record, log or backup: with a service that answers with the key, and with a key that no request can hold."""
    root = tmp_path / "lib"
    song = root / "Muse/Showbiz/1.flac"
    song.parent.mkdir(parents=True)
    song.touch()
    db = config.organizer_library_db(root)
    Library(str(db), directory=str(root)).add_album([Item(title="Uno", artist="Muse", album="Showbiz", albumartist="Muse", length=200.0,
                                                          mb_releasegroupid="1c9f1380-2516-4fc9-a3e6-f9f61941d090", path=os.fsencode(song))])
    (tmp_path / "in/New").mkdir(parents=True)
    (tmp_path / "in/New/1.flac").touch()
    (tmp_path / "list.csv").write_text('"Track Name","Artist Name(s)","Album Name"\n"Fillip","Muse","Showbiz"\n')
    server = ThreadingHTTPServer(("127.0.0.1", 0), Rude)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    good = (f'library = "{root}"\nsource = "{tmp_path / "in"}"\nslskd_url = "http://127.0.0.1:{server.server_port}"\n'
            f'slskd_key = "{key}"\ngenius_token = "SECRET2{key}"\n')
    config.CONFIG_PATH.parent.mkdir(parents=True)

    def said(command: str) -> str:
        run = subprocess.run([sys.executable, "-c", "import sys; from groovedex.cli import main; sys.exit(main())", *command.format(tmp=tmp_path).split()],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        return run.stdout + run.stderr
    try:
        for command in ("config", "config --json", "config slskd_key", "config keep=loud", "status", "download --from {tmp}/list.csv",
                        "download --from {tmp}/list.csv --json", "album better {tmp}/lib/Muse/Showbiz", "auto", "import {tmp}/in --auto --json",
                        "lyrics --json", "inbox", "backup -o {tmp}/b.zip"):
            config.CONFIG_PATH.write_text(good)
            assert "SECRET" not in (text := said(command)), (command, text)
            assert "Traceback" not in text, (command, text)
            if command.startswith("download"):
                assert ("***" if key.endswith("chars") else "`slskd_key` has a character") in text, text
        # What cannot be read.
        for bad in (good.replace(f'"{key}"', f'"{key}', 1), good.replace(f'"{key}"', f'["{key}"]', 1), good.replace(f'"{key}"', key, 1), good + good):
            config.CONFIG_PATH.write_text(bad)
            for command in ("status", "config", "config keep=clean", "config --json", "download"):
                assert "SECRET" not in (text := said(command)) and "Traceback" not in text, (command, text)
    finally:
        server.shutdown()
        server.server_close()
    with zipfile.ZipFile(tmp_path / "b.zip") as archive:
        assert not any(b"SECRET" in archive.read(name) for name in archive.namelist())
    assert not [path for path in config.organizer_data_dir().rglob("*") if path.is_file() and b"SECRET" in path.read_bytes()]


def test_an_error_of_genius_does_not_show_the_token(tmp_path, monkeypatch, capfd):
    from groovedex.lyrics import providers
    config.save_user_settings({"genius_token": "SECRET"})
    token = config.user_setting("genius_token")

    def refuses(url, headers, **_):
        raise ValueError(f"bad header {headers}")
    monkeypatch.setattr(providers.requests, "get", refuses)
    for _ in range(providers.MAX_FAILURES + 1):
        assert providers.http_get("https://api.genius.com/search", headers={"Authorization": f"Bearer {token}"}) is None
    assert "SECRET" not in "".join(capfd.readouterr())


def test_the_name_at_listenbrainz(person):
    code, out, _ = person("listenbrainz_user=some one")
    assert code == 0 and "listenbrainz_user = some one" in out
    code, _, err = person("listenbrainz_user=1c9f1380-2516-4fc9-a3e6-f9f61941d090")  # A token: it would be shown, and sent as a name.
    assert code == 2 and "token" in err and "1c9f1380" not in err and config.user_setting("listenbrainz_user") == "some one"


def test_the_preferred_editions(person):
    code, out, _ = person("prefer_country= gb, XE", "prefer_original=yes")
    assert code == 0 and "prefer_country = GB,XE" in out and config.user_setting("prefer_original") == "yes"
    for wrong in ("prefer_country=England", "prefer_country=GB,", "prefer_country=G1", "prefer_original=maybe"):
        code, _, err = person(wrong)
        assert code == 2 and err and config.user_setting("prefer_country") == "GB,XE", wrong
    assert person("prefer_country=", "prefer_original=")[0] == 0 and config.user_setting("prefer_country") == ""


def test_the_phone_folder(tmp_path, person):
    for name in ("lib/x", "in/x", "phone", "old"):
        (tmp_path / name).mkdir(parents=True)
    assert person(f"library={tmp_path}/lib", f"source={tmp_path}/in", f"old={tmp_path}/old")[0] == 0
    for wrong in (f"{tmp_path}/gone", f"{tmp_path}/lib/x", f"{tmp_path}/in/x", f"{tmp_path}/old", str(tmp_path)):
        code, _, err = person(f"phone={wrong}")
        assert code == 2 and "phone:" in err, wrong
    assert person(f"phone={tmp_path}/phone", "phone_quality=flac-16")[0] == 0
    assert person("phone_quality=opus-64")[0] == 2 and config.user_setting("phone_quality") == "flac-16"
    assert person(f"source={tmp_path}/phone")[0] == 2  # Also if the other one changes.
    (tmp_path / "phone").rmdir()
    assert person(f"library={tmp_path}/phone/lib")[0] == 2 and person("old=")[0] == 0  # Its disk is away: the others can change.
    assert person("phone=")[0] == 0 and config.user_setting("phone") == ""


def test_the_mount_of_the_phone_folder(tmp_path, person, monkeypatch):
    (tmp_path / "usb/Music").mkdir(parents=True)
    is_mount = Path.is_mount
    monkeypatch.setattr(Path, "is_mount", lambda path: path == tmp_path / "usb" or is_mount(path))
    person(f"library={tmp_path}/lib", f"phone={tmp_path}/usb/Music")
    monkeypatch.setattr(Path, "is_mount", is_mount)
    assert config.phone_mount(tmp_path / "usb/Music") == tmp_path / "usb"  # That of the time when it was set.
    # The page sends all settings each time, also while the disk is away.
    assert person(f"phone={tmp_path}/usb/Music", "keep=clean")[0] == 0 and config.phone_mount(tmp_path / "usb/Music") == tmp_path / "usb"
    (tmp_path / "usb/Music").rmdir()
    assert person(f"phone={tmp_path}/usb/Music", "keep=radio")[0] == 0 and config.user_setting("keep") == "radio"
    assert config.phone_mount(tmp_path / "other") != tmp_path / "usb"


def test_the_mount_of_a_phone_folder_behind_a_link(tmp_path, person, monkeypatch):
    (tmp_path / "usb/Music").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "usb/Music")
    is_mount = Path.is_mount
    monkeypatch.setattr(Path, "is_mount", lambda path: path == tmp_path / "usb" or is_mount(path))
    person(f"library={tmp_path}/lib", f"phone={tmp_path}/link")
    monkeypatch.setattr(Path, "is_mount", is_mount)
    assert config.phone_mount(tmp_path / "usb/Music") == tmp_path / "usb"


def test_the_music_server(person):
    good = {"subsonic": "http://localhost:4533/music", "emby": "https://home.lan", "plex": "http://[::1]:32400", "kodi": "http://kodi.lan:8080", "mpd": "localhost:6600"}
    assert set(good) == set(config.SERVERS)
    for server, url in good.items():
        assert person(f"server={server}", f"server_url={url}")[0] == 0, server
    for wrong in (["server_url="], ["server=kodi", "server_url=https://kodi.lan"], ["server=winamp"], ["server=plex"], *(
            ["server=subsonic", f"server_url={url}"] for url in ("localhost:4533", "ftp://x", "http://", "http://me:pw@x", "http://x/?a=b", "http://x:99999", "http://x/#a"))):
        code, _, err = person(*wrong)
        assert code == 2 and err and "Traceback" not in err and (config.user_setting("server"), config.user_setting("server_url")) == ("mpd", "localhost:6600"), wrong
    assert person("server=", "server_url=")[0] == 0 and config.user_setting("server") == ""


def test_the_other_services(person):
    assert person("translate_to=pt-BR", "artist_pictures=yes", "musicbrainz_user=me", "player=mpv --no-video")[0] == 0
    for wrong in ("translate_to=italian language", "translate_to=../x", "artist_pictures=maybe", "player=mpv 'a"):
        assert person(wrong)[0] == 2, wrong
    assert config.user_setting("player") == "mpv --no-video" and config.user_setting("translate_to") == "pt-BR"


def test_the_page_cannot_set_the_player(person):
    """It is a command: any page in the browser that got through would start programs."""
    from groovedex import ui
    site = ui.Site(None, [], None)
    with pytest.raises(ValueError, match="only the terminal"):
        site.save_settings({"keep": "clean", "player": "rm -rf /"})
    assert config.read_settings() == {} and "player" not in site.settings()["values"]
