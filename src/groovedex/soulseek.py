"""`groovedex download`: get missing songs from Soulseek, through the API of a running slskd.

slskd puts the files where it puts all its downloads; whatever checks them there comes before
groovedex, which imports them from its source folders like any other song.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path, PureWindowsPath
from typing import NamedTuple

from beetsplug.quality_upgrade import VINYL

from . import records
from .config import Failed, user_setting
from .playlist import Wanted, read_exportify, search_words, song_id, title_key
from .strays import LENGTH_GAP
from .text import LIVE_WORD, is_live, norm_match, strip_edition, version_kind

DEFAULT_URL = "http://127.0.0.1:5030"
SEARCH_INTERVAL = 8.0  # Seconds: the Soulseek server bans for a while who searches too often.
SEARCH_LIMIT = 90.0  # Seconds until a search that does not end is given up.
LIVE_MARK = re.compile(r"\s*[(\[]live\b.*", re.IGNORECASE)
SHORT_QUEUE = 10
PATIENCE = 24 * 60 * 60  # Seconds in the queue of another person until someone else is asked.
HOPELESS = (0, 401, 403, 409)  # No answer, no access or not connected: nothing else will work either.


class SlskdError(Failed):
    """What slskd refused, in words for the user."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(records.clean(message))
        self.status = status


class Copy(NamedTuple):
    """A file that someone shares."""
    user: str
    filename: str  # As the other computer writes it: "music\\Album\\01 Song.flac".
    size: int
    bits: int
    rate: int
    seconds: int | None
    ready: bool  # Starts soon: a free slot or a short queue.
    speed: int


class Slskd:
    def __init__(self, url: str, key: str) -> None:
        self.url, self.key = url.rstrip("/"), key
        self.last_search = 0.0
        self.blocked: set[str] = set()  # Artists whose names Soulseek gives nothing for.

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 30):
        request = urllib.request.Request(
            f"{self.url}/api/v0/{path}", method=method, data=None if body is None else json.dumps(body).encode(),
            headers={"X-API-Key": self.key, "Content-Type": "application/json"})
        for _ in range(5):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    text = response.read()
                    return json.loads(text) if text else None
            except urllib.error.HTTPError as exc:
                message = exc.read(500).decode(errors="replace").strip('" \n')
                if exc.code == 429:  # Another request of the same kind is running.
                    time.sleep(1)
                    continue
                if exc.code in (401, 403):
                    message = "slskd refused the API key: it must be the one slskd has, with the role ReadWrite"
                raise SlskdError(message or f"slskd answered {exc.code}", exc.code) from exc
            except (OSError, http.client.HTTPException, ValueError) as exc:
                raise SlskdError(f"slskd does not answer at {self.url}: {exc}") from exc
        raise SlskdError("slskd is busy", 429)

    def search(self, text: str) -> list[Copy]:
        time.sleep(max(0.0, self.last_search + SEARCH_INTERVAL - time.monotonic()))
        self.last_search = time.monotonic()
        path = f"searches/{self.call('POST', 'searches', {'searchText': text})['id']}"
        try:
            # Not `isComplete`: slskd sets that before it saves the results.
            while not self.call("GET", path).get("endedAt"):
                if time.monotonic() - self.last_search > SEARCH_LIMIT:
                    raise SlskdError("the search did not end", 408)
                time.sleep(1)
            return copies(self.call("GET", f"{path}/responses") or [])
        finally:
            try:
                self.call("DELETE", path)  # Not left in the list of the slskd page.
            except SlskdError:
                pass

    def find(self, artist: str, words: str) -> list[Copy]:
        """Search for an artist's `words`. Soulseek gives nothing at all for some names ("Deftones"):
        then with wildcards ("*eftones")."""
        name, rest = search_words(artist), search_words(words)
        wild = " ".join(f"*{word[1:]}" if len(word) > 3 else word for word in name.split())
        found = [] if name in self.blocked else self.search(f"{name} {rest}")
        if not found and wild != name and (found := self.search(f"{wild} {rest}")):
            self.blocked.add(name)
        return found

    def transfers(self, timeout: float = 30) -> list[dict]:
        """The downloads that slskd lists, oldest first."""
        found = [file for user in self.call("GET", "transfers/downloads", timeout=timeout) or []
                 for directory in user["directories"] for file in directory["files"]]
        return sorted(found, key=lambda file: file.get("requestedAt") or "")

    def cancel(self, files: list[dict], remove: bool = False) -> None:
        """Leave the queues of other people, once someone else was asked: or both copies would arrive.
        `remove`: take the files off slskd's list too. What was downloaded stays on the disk."""
        for file in files:
            try:
                self.call("DELETE", f"transfers/downloads/{urllib.parse.quote(file['username'], safe='')}/{file['id']}{'?remove=true' if remove else ''}")
            except SlskdError as exc:  # It may have ended since.
                print(f"    could not {'take off the list' if remove else 'cancel'} the copy from {printable(file['username'])}: {printable(str(exc))}")

    def download(self, copies: list[Copy], folder: str, batch: str | None = None) -> None:
        """Queue files of one person. Raises if slskd took none of them."""
        answer = self.call("POST", "transfers/downloads/batches", {
            "id": batch, "username": copies[0].user, "files": [{"filename": copy.filename, "size": copy.size} for copy in copies],
            "options": {"destination": folder}}, timeout=120)  # It connects to the other person first.
        failures = answer.get("failures") or []  # Also with a status that means success.
        if len(failures) == len(copies):
            raise SlskdError(failures[0].get("message") or "the download was refused", 400)


def connect(url: str = "", key: str = "") -> Slskd:
    """slskd, as in the settings or as given."""
    if not (key := key or user_setting("slskd_key")):
        raise SlskdError("set `slskd_key` first: an API key of slskd (see docs/soulseek.md)")
    records.secrets.add(key)
    if not (key.isascii() and key.isprintable()):  # The error of the request would show it.
        raise SlskdError("`slskd_key` has a character that no key of slskd has: set it again")
    return Slskd(url or user_setting("slskd_url") or DEFAULT_URL, key.strip())


def copies(responses: list[dict]) -> list[Copy]:
    # `lockedFiles` are left out: their owner does not give them to everyone.
    return [Copy(answer["username"], file["filename"], file["size"], file.get("bitDepth") or 0, file.get("sampleRate") or 0,
                 file.get("length"), bool(answer.get("hasFreeUploadSlot")) or answer.get("queueLength", 0) < SHORT_QUEUE,
                 answer.get("uploadSpeed") or 0)
            for answer in responses for file in answer.get("files") or []]


def names(song: Wanted, filename: str, live: bool = False) -> bool:
    """`_names`, remembered: the page asks for every song and transfer every few seconds."""
    return _names(song.title, song.album, tuple(song.artists), filename, live)


@lru_cache(maxsize=100_000)
def _names(song_title: str, album: str, artists: tuple[str, ...], filename: str, live: bool) -> bool:
    """Whether a file of this name is that version of the song: "Artist - Album - 09 - Title (2011 Remaster).flac".
    `live`: for a live album, whose files say so or not."""
    path = PureWindowsPath(filename.replace("/", "\\"))
    title, folder = path.stem, path.parent.name
    plain = (lambda value: title_key(LIVE_MARK.sub("", value))) if live else title_key
    wanted = plain(song_title)
    around = norm_match(str(path.parent) + title)
    return (path.suffix.lower() == ".flac" and bool(wanted) and plain(title).endswith(wanted)
            and any(name and norm_match(name) in around for name in (*artists, album))
            and version_kind(title) == version_kind(song_title)
            and (live or (is_live(title) or bool(LIVE_WORD.search(folder)))
                 == (is_live(song_title) or bool(LIVE_WORD.search(album)))))


GUESTS = re.compile(r"[\s_]+(?:feat|ft|featuring)\b\.?.*?(?=[\s_]-[\s_]|$)", re.IGNORECASE)


@lru_cache(maxsize=100_000)
def _only_the_title(title: str, album: str, artists: tuple[str, ...], filename: str) -> bool:
    """Whether nothing but number, artist and album stands before the title: "Thinking of You" also ends in "You"."""
    path = PureWindowsPath(filename.replace("/", "\\"))
    stem = GUESTS.sub("", path.stem)
    before = title_key(stem).removesuffix(title_key(title))
    around = {norm_match(name) for name in (*artists, *(GUESTS.sub("", artist) for artist in artists), album, strip_edition(album)) if name}
    # A set of two albums in one folder: "Renegades + The Battle of Los Angeles".
    parts = {norm_match(part) for folder in path.parts[:-1] for part in re.split(r"\s-\s|[_()\[\]]", folder)}
    around |= {part for part in parts if any(name in part for name in around)}
    around |= {f"the{name}" for name in around} | {name.removeprefix("the") for name in around} - {""}
    # "02", "1-02", "CD1-02", "A2" (a side of a record).
    return bool(re.fullmatch(rf"(?:{'|'.join(map(re.escape, sorted(around, key=len, reverse=True)))}|(?:cd|disc|disk|[a-h])?\d)*+", before))


def is_song(song: Wanted, filename: str) -> bool:
    """Whether a file is that song for sure, by its name alone. In an album's folder `names` is enough: the other songs are there too."""
    return names(song, filename) and _only_the_title(song.title, song.album, tuple(song.artists), filename)


def is_vinyl(filename: str) -> bool:
    return bool(VINYL.search(filename.replace("\\", "\n")))


def choose(song: Wanted, found: list[Copy], tried: set[tuple[str, str]]) -> list[Copy]:
    """The lossless copies that are `song` for sure, best first. No guess: without a length nothing is sure."""
    album = title_key(song.album)
    fitting = [copy for copy in found
               if (copy.user, copy.filename) not in tried and is_song(song, copy.filename)
               and copy.seconds and song.duration and abs(copy.seconds - song.duration) <= LENGTH_GAP + 1]  # Whole seconds.
    return sorted(fitting, reverse=True, key=lambda copy: (
        # The same fake is often shared by many: another format first.
        not is_vinyl(copy.filename), (copy.bits, copy.rate) != song.suspect, bool(album) and album in norm_match(copy.filename), copy.ready,
        copy.bits, copy.rate, copy.speed))


def when(file: dict, event: str) -> float:
    """The time of "requestedAt" or "endedAt" of a transfer, by slskd's clock (UTC); 0 if unknown."""
    try:
        moment = datetime.fromisoformat(file[event])
    except (KeyError, TypeError, ValueError):
        return 0
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp()


def stuck(file: dict) -> bool:
    """Whether a transfer has waited too long in the queue of another person, and never started."""
    asked = when(file, "requestedAt")
    return {"Queued", "Remotely"} <= set(file["state"].split(", ")) and 0 < asked < time.time() - PATIENCE


def coming(file: dict) -> bool:
    """Whether a transfer is on its way."""
    return "Completed" not in file["state"] and not stuck(file)


def progress(song: Wanted, transfers: list[dict]) -> dict | None:
    """The newest download of `song`: {"state": "active" | "done" | "failed", "percent", "file": the one that is done}."""
    mine = [file for file in transfers if is_song(song, file["filename"]) and when(file, "requestedAt") >= song.since]
    if not mine:
        return None
    if active := [file for file in mine if coming(file)]:
        return {"state": "active", "percent": int(max(file.get("percentComplete") or 0 for file in active))}
    return {"state": "done", "percent": 0, "file": mine[-1]} if "Succeeded" in mine[-1]["state"] else {"state": "failed", "percent": 0}


def folder_for(song: Wanted, copy: Copy) -> str:
    """A folder of its own for the song, so that a wrong file cannot spoil others. The name of the
    other person's folder is lost, so it says "vinyl" if that did: imports go by it."""
    # Letters, digits and spaces only, and short: a file name takes 255 bytes at most.
    name = search_words(next(iter(song.artists), ""), song.album, song.title) or "song"
    if len(name) > 60:  # Cut, songs of one album could end up with the same name.
        name = f"{name[:51].strip()} {hashlib.sha1(name.encode()).hexdigest()[:8]}"
    return f"{name} vinyl" if is_vinyl(copy.filename) else name


def printable(text: str) -> str:
    """Names chosen by strangers, for the terminal."""
    return "".join(char if char.isprintable() else "?" for char in text)


def fetch(slskd: Slskd, song: Wanted, transfers: list[dict]) -> tuple[Copy, str] | None:
    """Queue the best copy of `song` that was not tried before. Returns it and its slskd batch."""
    found = slskd.find(next(iter(song.artists), ""), song.title)
    good = choose(song, found, {(file["username"], file["filename"]) for file in transfers})
    for copy in good[:5]:
        name, batch = printable(re.split(r"[\\/]", copy.filename)[-1]), str(uuid.uuid4())
        try:
            slskd.download([copy], folder_for(song, copy), batch)
        except SlskdError as exc:
            if exc.status in HOPELESS:
                raise
            print(f"    {name} from {printable(copy.user)}: {printable(str(exc))}")
            continue
        print(f"    asked {printable(copy.user)} for {name} ({copy.bits}/{copy.rate / 1000:g})", flush=True)
        return copy, batch
    if not good:
        print(f"    no sure lossless copy among {len(found)} file(s)")
    return None


def ask(slskd: Slskd, song: Wanted, transfers: list[dict]) -> bool:
    """Queue the best copy of a song, and leave the queue where an older one is stuck."""
    if not fetch(slskd, song, transfers):
        return False
    slskd.cancel([file for file in transfers if stuck(file) and is_song(song, file["filename"])])
    return True


def run(songs: list[Wanted], again: bool = False, record: Callable[[Wanted, bool], None] = lambda song, found: None) -> int:
    """Ask for the best copy of each song. `again`: also for songs that slskd has downloaded before.
    `record` is told of each song whether someone shares it."""
    slskd = connect()
    transfers = slskd.transfers()
    asked = missed = 0
    for i, song in enumerate(songs, 1):
        print(f"[{i}/{len(songs)}] {song}", flush=True)
        records.progress("song", song_id(song), i, len(songs))
        state = progress(song, transfers)
        if state and (state["state"] == "active" or state["state"] == "done" and not again):
            print("    already downloading" if state["state"] == "active" else "    already downloaded: import it")
            continue
        reason = "nobody shares a lossless copy that is this song for sure"
        try:
            got = ask(slskd, song, transfers)
        except SlskdError as exc:
            if exc.status in HOPELESS:
                raise
            print(f"    {exc}", file=sys.stderr)
            got, reason = False, str(exc)
        if got:
            records.data(asked=[song_id(song)])
        else:
            records.data(not_found=[song_id(song)])
            records.problem("not downloaded", song_id(song), reason)
        record(song, got)
        asked, missed = asked + got, missed + (not got)
    print(f"\nAsked for {asked} song(s), nothing for {missed}. slskd downloads them now.")
    return int(missed > 0)


def by_artist(song: Wanted, item) -> bool:
    """Whether a library track is by an artist of `song`: "Muse" also made what is by "Muse feat. X"."""
    mine, its = [norm_match(name) for name in song.artists if name], [norm_match(name) for name in (item.artist, item.albumartist) if name]
    return not mine or any(one in other or other in one for one in mine for other in its)


def lacking(songs: list[Wanted], items, other_albums: bool = False) -> list[Wanted]:
    """The songs that the library does not have. `other_albums`: one of the same length counts on any album."""
    by_title: dict[str, list] = {}
    for item in items:
        by_title.setdefault(title_key(item.title), []).append(item)

    def has(song: Wanted) -> bool:
        return any(by_artist(song, item) and (norm_match(item.album) == norm_match(song.album) or other_albums and song.duration
                                              and abs(item.length - song.duration) <= LENGTH_GAP)
                   for item in by_title.get(title_key(song.title), []))
    return [song for song in songs if not has(song)]


def songs_of(csv: Path, items) -> list[Wanted]:
    """The songs of a CSV like that of `groovedex download --list` that the library still lacks."""
    return lacking(read_exportify(csv), items)


def suspect_song(item) -> Wanted:
    """What to look for in place of a suspect library track."""
    return Wanted(item.title, [item.artist if item.comp else item.albumartist or item.artist], item.album, item.length, "",
                  since=item.added or 0, suspect=(item.bitdepth, item.samplerate))


def suspects_of(items, verdicts: dict[str, dict]) -> list[Wanted]:
    """The library tracks of suspect quality that the user has not marked as fine."""
    return [suspect_song(item) for item in items
            if (entry := verdicts.get(str(item.filepath))) and entry["notes"] and not entry["ok"]]
