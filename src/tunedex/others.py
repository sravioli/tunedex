"""Other programs and services, each only if the settings name it or the person asks: the music servers, the player,
AcoustID, setlist.fm, a translation and the collection at MusicBrainz."""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import urllib.parse
import xml.etree.ElementTree
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import acoustid
import beets
import beets.exceptions
import requests
from beetsplug._utils.musicbrainz import UnauthorizedMBError
from beetsplug.chroma import API_KEY
from beetsplug.mbcollection import MusicBrainzCollectionPlugin

from . import ask, records
from .config import Failed, check_server, configured_library, organizer_library_db, user_setting, write_whole
from .discography import UUID
from .fields import open_library
from .fingerprint import fingerprint
from .playlist import Track, Wanted, file_name, m3u8_text

PATIENCE = 10  # Seconds that a service has to answer.
AT_ONCE = 64  # Fingerprints in one request, as beets sends them.
NAMES = {"subsonic": "Subsonic", "emby": "Emby or Jellyfin", "plex": "Plex", "kodi": "Kodi", "mpd": "MPD"}
# These commands leave the files as they are, or are about the server themselves.
NO_NEWS = ("ui", "setup", "config", "mark", "listens", "server")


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


# ---- The player

def open_album(library: Path, library_db: Path, number: int) -> None:
    """Start `player` of the settings with the songs of an album, without a shell. As a playlist: with a folder, `xdg-open` would start a file manager."""
    album = open_library(library, library_db).get_album(number) if library_db.exists() else None
    items = sorted(album.items(), key=lambda item: (item.disc, item.track)) if album else []
    songs = [(Wanted(item.title, [item.artist], item.album, item.length, ""), Track(item.title, item.artist, item.album, item.length, set(), item.filepath, (0, 0)))
             for item in items if item.filepath.is_file() and item.filepath.resolve().is_relative_to(library.resolve())]
    if not songs:
        raise ValueError("no song of this album is there")
    playlist = library_db.with_suffix(".play.m3u8")
    write_whole(playlist, os.fsencode(m3u8_text(playlist, album.album, songs)))
    command = shlex.split(user_setting("player")) or ["xdg-open"]
    try:
        process = subprocess.Popen([os.path.expanduser(command[0]), *command[1:], str(playlist)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        raise ValueError(f"cannot start the player {command[0]}: {exc.strerror}. Set another one with: tunedex config player=COMMAND") from exc
    try:
        code = process.wait(timeout=1)
    except subprocess.TimeoutExpired:  # It plays. The thread takes note of its end, or a dead process would stay.
        threading.Thread(target=process.wait, daemon=True).start()
        return
    if code:
        raise ValueError(f"the player {command[0]} ended at once, with code {code}. Set another one with: tunedex config player=COMMAND")


# ---- AcoustID

def shared_path(library_db: Path) -> Path:
    """The recordings that AcoustID got already: a list of MusicBrainz IDs."""
    return library_db.with_suffix(".shared.json")


def share_acoustid(library: Path, library_db: Path, yes: bool) -> int:
    """Give AcoustID the fingerprints of the songs whose recording is known. No file and no database is changed."""
    if not (key := user_setting("acoustid_key")):
        raise ValueError("AcoustID wants your key, from https://acoustid.org/api-key. Save it with: tunedex config acoustid_key=-")
    path = shared_path(library_db)
    sent = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    items = {item.mb_trackid: item for item in open_library(library, library_db).items()
             if UUID.fullmatch(item.mb_trackid or "") and item.mb_trackid not in sent and item.filepath.is_file()}
    if not items:
        print("AcoustID has all songs whose recording is known.")
        return 0
    print(f"{len(items)} song(s) that AcoustID did not get from you yet. It gets the fingerprint, the length and the MusicBrainz ID of each, with your key.")
    if not yes:
        ask.confirm("Send them?", "use --yes to send them", "Nothing sent.")
    acoustid.set_base_url("https://api.acoustid.org/v2")  # Its library uses http, and the key goes along.
    songs, count, unread = list(items.items()), 0, 0
    for start in range(0, len(songs), AT_ONCE):
        some = songs[start:start + AT_ONCE]
        with ThreadPoolExecutor(4) as pool:
            prints = list(pool.map(lambda song: fingerprint(song[1].filepath), some))
        data = [{"duration": int(found[0]), "fingerprint": found[1], "mbid": recording} for (recording, _), found in zip(some, prints, strict=True) if found]
        unread += len(some) - len(data)
        if data:
            try:
                acoustid.submit(API_KEY, key, data, timeout=30)
            except acoustid.AcoustidError as exc:
                records.problem("service", text=f"AcoustID: {without_keys(str(exc))}")
                print(f"AcoustID did not take them: {without_keys(str(exc))}", file=sys.stderr)
                break
            sent += [one["mbid"] for one in data]
            write_whole(path, json.dumps(sent))  # Now, so that a stop loses nothing.
            count += len(data)
            records.data(sent=count)
        records.progress("song", None, start + len(some), len(songs))
    print(f"{count} song(s) sent." + (f" {unread} have no fingerprint: is fpcalc installed?" if unread else ""))
    return int(count + unread < len(songs) or not count)


# ---- The collection at MusicBrainz

def share_musicbrainz(library: Path, library_db: Path, yes: bool) -> int:
    """Add the albums of the library to the first collection of releases that the person has there. None is taken out."""
    user, token = user_setting("musicbrainz_user"), user_setting("musicbrainz_token")
    if not user or not token:
        raise ValueError("MusicBrainz wants your name and a token, from https://musicbrainz.org/account/applications. "
                         "Save them with: tunedex config musicbrainz_user=NAME musicbrainz_token=-")
    releases = sorted({album.mb_albumid for album in open_library(library, library_db).albums() if UUID.fullmatch(album.mb_albumid or "")})
    if not releases:
        print("No album of the library is from MusicBrainz.")
        return 0
    print(f"{len(releases)} album(s) for your collection at MusicBrainz. It gets their IDs, with your name and token. Those that are in it stay.")
    if not yes:
        ask.confirm("Send them?", "use --yes to send them", "Nothing sent.")
    # beets knows only this login, and MusicBrainz ends it in August 2027. The token stands for the password.
    beets.config["musicbrainz"].set({"user": user, "pass": token})
    count = 0
    try:
        collection = MusicBrainzCollectionPlugin().collection
        for some in collection.get_id_chunks(releases):
            collection.add_releases(some)
            records.data(sent=(count := count + len(some)))
            records.progress("album", None, count, len(releases))
    except beets.exceptions.UserError as exc:
        raise Failed("you have no collection of releases at MusicBrainz yet. Make one at https://musicbrainz.org/collection/create") from exc
    except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
        code = getattr(getattr(exc, "response", None), "status_code", 0)
        text = "MusicBrainz does not take the name and the token" if code in (401, 403) or isinstance(exc, UnauthorizedMBError) else "MusicBrainz did not answer as it should. Try again later"
        records.problem("service", text=text)
        print(text, file=sys.stderr)
        return 1
    print(f"{count} album(s) sent.")
    return 0


# ---- A concert

SETLISTS = "https://api.setlist.fm/rest/1.0/setlist/"
SETLIST_LINK = re.compile(r"(?:https?://)?(?:www\.)?setlist\.fm/setlist/[^\s?#]*-([0-9a-f]{5,12})\.html(?:[?#]\S*)?", re.IGNORECASE)


def concert(link: str) -> tuple[str, list[Wanted]]:
    """The name for the playlist of a concert at setlist.fm, and the songs that were played. It gets the ID in the link, and the key."""
    if not (found := SETLIST_LINK.fullmatch(link.strip())):
        raise ValueError("not a link of a concert at setlist.fm, such as https://www.setlist.fm/setlist/ARTIST/2007/PLACE-63de4613.html")
    if not (key := user_setting("setlist_key")):
        raise ValueError("setlist.fm wants your key, from https://www.setlist.fm/settings/api. Save it with: tunedex config setlist_key=-")
    try:
        answer = json.loads(_asked("GET", SETLISTS + found[1].lower(), {"x-api-key": key, "Accept": "application/json"}))
        artist, sets = answer["artist"]["name"], answer.get("sets") or answer  # Its document shows the list at both places.
        songs = [song for one in sets.get("set") or [] for song in one.get("song") or [] if song.get("name") and not song.get("tape")]  # Played from a tape: not by them.
        place = answer.get("venue") or {}
        day = "-".join(reversed(str(answer.get("eventDate") or "").split("-")))
        name = file_name(" - ".join(filter(None, (artist, day, place.get("name")))))
        # Of a cover, the library may have the one of the first artist.
        return name, [Wanted(song["name"], [artist, *filter(None, [(song.get("cover") or {}).get("name")])], "", None, "") for song in songs]
    except Failed as exc:
        raise Failed(f"setlist.fm: {exc}") from exc
    except requests.RequestException as exc:
        raise Failed("setlist.fm did not answer. Is this computer online?") from exc
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Failed("setlist.fm did not answer as it should") from exc


# ---- A translation of the lyrics

TRANSLATOR = "https://api.cognitive.microsofttranslator.com/translate"


def translate(lines: list[str]) -> list[str]:
    """The lines in the language of the settings, as many as before. It gets the lyrics and the key. The answer is in no file."""
    key, language = user_setting("translator_key"), user_setting("translate_to")
    if not key or not language:
        raise ValueError("add the key and the language for translations in Settings first")
    texts = tuple(dict.fromkeys(line.strip() for line in lines if line.strip()))
    if len(texts) > 1000 or sum(map(len, texts)) > 50_000:  # What it takes at once.
        raise ValueError("these lyrics are too long to translate")
    found = dict(zip(texts, _translated(texts, language, key), strict=True)) if texts else {}
    return [found.get(line.strip(), "") for line in lines]


@lru_cache(maxsize=100)  # For the person who plays a song again: each letter counts at the service.
def _translated(texts: tuple[str, ...], language: str, key: str) -> list[str]:
    """Not with beets: it sends all lines as one text, and the marks between them may get lost."""
    try:
        answer = requests.post(TRANSLATOR, params={"api-version": "3.0", "to": language}, headers={"Ocp-Apim-Subscription-Key": key},
                               json=[{"Text": text} for text in texts], timeout=PATIENCE, allow_redirects=False)
        if answer.status_code != 200:
            raise Failed("the translator does not take the key" if answer.status_code in (401, 403) else f"the translator answered {answer.status_code}")
        found = [one["translations"][0]["text"] for one in answer.json()]
    except requests.JSONDecodeError as exc:
        raise Failed("the translator did not answer as it should") from exc
    except requests.RequestException as exc:
        raise Failed("the translator did not answer. Is this computer online?") from exc
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise exc if isinstance(exc, Failed) else Failed("the translator did not answer as it should") from exc
    if len(found) != len(texts):
        raise Failed("the translator did not answer as it should")
    return found
