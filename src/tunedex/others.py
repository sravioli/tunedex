"""Other programs and services, each only if the settings name it or the person asks: the music servers, the player,
AcoustID, setlist.fm, a translation and the collection at MusicBrainz."""

from __future__ import annotations

import logging
import re
import socket
import urllib.parse
import xml.etree.ElementTree
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import beets
import requests

from . import records
from .config import Failed, check_server, configured_library, organizer_library_db, user_setting

PATIENCE = 10  # Seconds that a service has to answer.
NAMES = {"subsonic": "Subsonic", "emby": "Emby or Jellyfin", "plex": "Plex", "kodi": "Kodi", "mpd": "MPD"}
# These commands leave the files as they are, or are about the server themselves.
NO_NEWS = ("ui", "setup", "config", "mark", "server")


class Said(logging.Handler):
    """The warnings and errors of a plugin of beets: it only logs what went wrong."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        text = record.getMessage()
        if record.exc_info and record.exc_info[1]:
            text = f"{text}: {record.exc_info[1]}"
        self.lines.append(text)


@contextmanager
def listening() -> Iterator[list[str]]:
    """What the plugins of beets complain about in here."""
    log = logging.getLogger("beets")
    log.addHandler(said := Said())
    try:
        yield said.lines
    finally:
        log.removeHandler(said)


def without_keys(text: str) -> str:
    """An address may carry a name, and a password in another form."""
    return records.clean(re.sub(r"\?[^\s)'\"]+", "", text))


# ---- Music servers

def _quoted(password: str) -> str:
    """For MPD: beets puts it between quotes as it is."""
    if re.search(r"[\r\n]", password):
        raise Failed("the password of MPD cannot have a line break")
    return re.sub(r'(["\\])', r"\\\1", password)


def _ask_beets(server: str, url: str, user: str, key: str) -> None:
    """beets knows these three. Its plugin is used without loading it: only one set of plugins fits in a process, and the import has its own."""
    parts = urllib.parse.urlsplit(url if server != "mpd" else f"mpd://{url}")
    if server == "subsonic":
        from beetsplug.subsonicupdate import SubsonicUpdate
        beets.config["subsonic"].set({"url": url, "user": user, "pass": key, "auto": False})
        SubsonicUpdate().start_scan(None)
    elif server == "kodi":
        from beetsplug.kodiupdate import KodiUpdate
        beets.config["kodi"].set([{"host": parts.hostname, "port": parts.port or 80, "user": user, "pwd": key}])
        KodiUpdate().update(None)
    else:
        from beetsplug.mpdupdate import MPDUpdatePlugin
        beets.config["mpd"].set({"host": parts.hostname, "port": parts.port, "password": _quoted(key)})
        before = socket.getdefaulttimeout()
        socket.setdefaulttimeout(PATIENCE)  # beets gives this socket none.
        try:
            MPDUpdatePlugin().update(None)
        finally:
            socket.setdefaulttimeout(before)


def _asked(method: str, url: str, headers: dict) -> bytes:
    """Without redirects: they could take the key to another place."""
    answer = requests.request(method, url, headers=headers, timeout=PATIENCE, allow_redirects=False)
    if answer.status_code >= 300:
        raise Failed("it does not take the key" if answer.status_code in (401, 403) else f"it answered {answer.status_code} {answer.reason or ''}".strip())
    return answer.content


def _ask_emby(url: str, key: str) -> None:
    """Not with beets: Jellyfin 12 no longer takes the form of login that its plugin uses. Emby reads the first header, Jellyfin the second."""
    _asked("POST", f"{url}/Library/Refresh", {"X-Emby-Token": key, "Authorization": f'MediaBrowser Token="{urllib.parse.quote(key)}"'})


def _ask_plex(url: str, key: str) -> None:
    """Not with beets: its plugin only knows a library called "Music"."""
    def ask(path: str) -> bytes:
        return _asked("GET", f"{url}{path}", {"X-Plex-Token": key})
    try:
        sections = [one.get("key", "") for one in xml.etree.ElementTree.fromstring(ask("/library/sections")).iter("Directory") if one.get("type") == "artist"]
    except xml.etree.ElementTree.ParseError as exc:
        raise Failed("this is no answer of Plex") from exc
    if not sections:
        raise Failed("Plex has no music library")
    for section in sections:
        ask(f"/library/sections/{urllib.parse.quote(section, safe='')}/refresh")


def tell_server() -> str:
    """Ask the music server of the settings to look for new files. Returns what went wrong, "" for nothing."""
    key = ""
    try:
        server, url = user_setting("server"), user_setting("server_url").rstrip("/")
        user, key = user_setting("server_user"), user_setting("server_key")
        check_server(server, url)
        with listening() as said:
            if server == "emby":
                _ask_emby(url, key)
            elif server == "plex":
                _ask_plex(url, key)
            else:
                _ask_beets(server, url, user, key)
        wrong = "; ".join(said)
    except Exception as exc:  # A plugin may fail in any way. The files are in the library already.
        wrong = str(exc) or type(exc).__name__
    if reason := re.search(r"\[Errno -?\d+\] ([^\"')]+)", wrong):  # The rest is about the insides of the library.
        wrong = f"it does not answer ({reason[1]})"
    if key:  # Also a short one, which records.clean passes over.
        wrong = wrong.replace(key, "***")
    return without_keys(wrong)


def run_server() -> int:
    server = user_setting("server")
    if not server:
        raise ValueError(f"no music server is set: tunedex config server=NAME server_url=ADDRESS. NAME is one of {', '.join(NAMES)}")
    wrong = tell_server()
    records.data(answered=not wrong)
    if wrong:
        print(f"{NAMES[server]} did not do it: {wrong}")
        records.problem("service", text=f"{NAMES[server]}: {wrong}")
        return 1
    print(f"{NAMES[server]} looks for new files now.")
    return 0


def _state(library: Path | None) -> tuple[int, int] | None:
    try:
        database = organizer_library_db((library or configured_library()).expanduser().resolve()).stat()
    except (AttributeError, OSError, ValueError):  # No library yet.
        return None
    return database.st_size, database.st_mtime_ns


@contextmanager
def news_for_the_server(command: str, library: Path | None) -> Iterator[None]:
    """If the command in here changed the library, tell the music server, once. If it is off, that is only a note."""
    if command in NO_NEWS or not user_setting("server"):
        yield
        return
    before = _state(library)
    yield
    if _state(library) != before and (wrong := tell_server()):
        records.note("server", f"The music server does not know of the change ({NAMES[user_setting('server')]}: {wrong}). Later: tunedex server")
