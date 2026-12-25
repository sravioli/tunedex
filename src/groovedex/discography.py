"""`groovedex discography`: the albums of an artist, by MusicBrainz, and their download from Soulseek.

An album is searched once and taken whole from one person: one version, one quality.
"""

from __future__ import annotations

import fcntl
import json
import re
import sqlite3
import sys
import threading
import time
import urllib.parse
import uuid
from contextlib import closing, contextmanager
from functools import cached_property, lru_cache
from importlib.metadata import version
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from typing import NamedTuple

from beets.library import Library
from beetsplug._utils.musicbrainz import MusicBrainzAPI
from requests.exceptions import ConnectionError as NoConnection
from requests.exceptions import HTTPError, RequestException, Timeout

from beetsplug.quality_upgrade import quality

from . import records, soulseek, strays
from .config import (
    WAITING,
    Failed,
    missing_list,
    organizer_data_dir,
    playlist_songs,
    user_setting,
    verdicts_path,
    write_whole,
)
from .playlist import Wanted, search_words, song_id, title_key
from .scan import DISC_FOLDER, albums_of, audio_files
from .soulseek import Copy, SlskdError, is_vinyl, names, printable
from .spectrum import Verdicts
from .strays import LENGTH_GAP
from .text import norm_match

KINDS = ("Albums", "EPs", "Singles", "Live", "Compilations", "Other")
FAILED = ("held", "partial", "failed")  # The states of a download that needs another copy.
FEW = 2  # Songs that a shared folder may lack: they are then searched one by one.
CHECK_TIME = 60 * 60  # Seconds that a virus check between slskd and the sources may take.
REPAIR_INTERVAL = 60 * 60
MAX_REPAIRS = 3  # In a row. Then once a day: other people are online by then.
DAY = 24 * 60 * 60
KEEP_ANSWERS = 30 * 24 * 60 * 60  # Seconds until MusicBrainz is asked again.
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_lock = threading.Lock()  # MusicBrainz takes one request per second.


class Track(NamedTuple):
    disc: int
    number: int
    title: str
    seconds: float | None


class Edition(NamedTuple):
    """One tracklist of an album, and how many releases have it."""
    album: str
    artist: str
    year: str
    media: str
    releases: int
    tracks: tuple[Track, ...]
    release: str = ""  # The MusicBrainz ID of one of them.


@lru_cache(maxsize=1)
def _api() -> MusicBrainzAPI:
    api = MusicBrainzAPI()
    api.session.headers["User-Agent"] = f"groovedex/{version('groovedex')}"  # beets puts its own name there.
    return api


@contextmanager
def _database():
    """The answers of MusicBrainz and the artists looked at, kept between runs. Safe to delete."""
    path = organizer_data_dir() / "musicbrainz.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as database, database:
        database.execute("CREATE TABLE IF NOT EXISTS answers (question TEXT PRIMARY KEY, answer TEXT, time REAL)")
        database.execute("CREATE TABLE IF NOT EXISTS artists (id TEXT PRIMARY KEY, artist TEXT, time REAL)")
        yield database


def saved(question: str) -> tuple[object, bool] | None:
    """The saved answer, and whether it is too old."""
    with _database() as database:
        found = database.execute("SELECT answer, time FROM answers WHERE question = ?", (question,)).fetchone()
    return found and (json.loads(found[0]), time.time() - found[1] >= KEEP_ANSWERS)


def save(question: str, answer) -> None:
    with _database() as database:
        database.execute("REPLACE INTO answers VALUES (?, ?, ?)", (question, json.dumps(answer, ensure_ascii=False), time.time()))


def _remembered(question: str, ask, fresh: bool = False):
    """The saved answer, or a new one if that is old, or `fresh` is wanted. An old one is better than none."""
    known = saved(question)
    if known and not fresh and not known[1]:
        return known[0]
    try:
        answer = ask()
    except RequestException as exc:
        if known and not fresh:
            return known[0]
        raise Failed("MusicBrainz did not answer (it may be busy). Try again in a minute.") from exc
    save(question, answer)
    return answer


def ask_now(path: str, **params) -> dict:
    """An answer of MusicBrainz that is not saved."""
    with _lock:
        # A copy: the client adds to the parameters.
        return _api().get_json(f"{_api().api_root}/{path}", params=dict(params))


def _get(path: str, fresh: bool = False, **params) -> dict:
    return _remembered(f"{path}?{urllib.parse.urlencode(sorted(params.items()))}", lambda: ask_now(path, **params), fresh)


def outdate(artist: str) -> None:
    """The artist has a new album: ask for the list of albums again. The old one stays, for when MusicBrainz does not answer."""
    with _database() as database:
        database.execute("UPDATE answers SET time = MIN(time, ?) WHERE question LIKE 'release-group?%' AND question LIKE ?",
                         (time.time() - KEEP_ANSWERS, f"%artist={check_id(artist)}%"))


def remember_artist(artist: dict) -> None:
    with _database() as database:
        database.execute("REPLACE INTO artists VALUES (?, ?, ?)", (check_id(artist["id"]), json.dumps(artist, ensure_ascii=False), time.time()))


def recent_artists() -> list[dict]:
    with _database() as database:
        return [json.loads(artist) for artist, in database.execute("SELECT artist FROM artists ORDER BY time DESC LIMIT 30")]


def albums_time(artist: str) -> float:
    """When the list of albums of an artist came from MusicBrainz."""
    with _database() as database:
        return database.execute("SELECT MIN(time) FROM answers WHERE question LIKE 'release-group?%' AND question LIKE ?",
                                (f"%artist={check_id(artist)}%",)).fetchone()[0] or 0


def _pages(path: str, key: str, count: str, **params) -> list[dict]:
    """All results. MusicBrainz may give fewer than `limit` at a time."""
    found: list[dict] = []
    while True:
        answer = _get(path, limit=100, offset=len(found), **params)
        found += answer[key]
        if not answer[key] or len(found) >= answer[count]:
            return found


def check_id(value: str) -> str:
    if not UUID.fullmatch(value):
        raise ValueError(f"not a MusicBrainz ID: {value}")
    return value


def _artist(answer: dict) -> dict:
    return {"id": answer["id"], "name": answer["name"],
            "details": [str(value) for value in (answer.get("disambiguation"), answer.get("type"), answer.get("country")) if value]}


def find_artists(name: str) -> list[dict]:
    words = re.sub(r'(["\\])', r"\\\1", name.strip().casefold())
    if not words:
        raise ValueError("type the name of an artist")
    return [_artist(artist) | {"exact": norm_match(artist["name"]) == norm_match(name)}
            for artist in _get("artist", query=f'artist:"{words}" OR alias:"{words}"', limit=8)["artists"]]


def kind_of(group: dict) -> str:
    secondary = set(group.get("secondary_types") or ()) - {"Soundtrack"}
    if "Live" in secondary:
        return "Live"
    if secondary:
        return "Compilations" if secondary == {"Compilation"} else "Other"
    return {"Album": "Albums", "EP": "EPs", "Single": "Singles"}.get(group.get("primary_type") or "", "Other")


def albums_by(artist: str, fresh: bool = False) -> list[dict]:
    """The albums, EPs, singles… of an artist: by kind, then by date."""
    groups = _pages("release-group", "release_groups", "release_group_count", artist=check_id(artist), fresh=fresh,
                    **{"release-group-status": "website-default"})
    return sorted(({"id": group["id"], "title": group["title"], "date": group.get("first_release_date") or "",
                    "kind": kind_of(group)} for group in groups),
                  key=lambda group: (KINDS.index(group["kind"]), group["date"] or "9999"))


def editions(group: str) -> tuple[Edition, ...]:
    """The tracklists of an album, the usual one first."""
    query = {"release-group": check_id(group), "inc": "recordings+media+artist-credits"}
    releases = (_pages("release", "releases", "release_count", status="official", **query)
                or _pages("release", "releases", "release_count", **query))
    found: dict[tuple[str, ...], list[Edition]] = {}
    for release in releases:
        media = [medium for medium in release["media"]
                 if medium.get("tracks") and not re.search(r"DVD|Blu-ray|VHS", medium.get("format") or "")]
        tracks = tuple(
            Track(disc, track["position"], track["title"], track["length"] / 1000 if track.get("length") else None)
            for disc, medium in enumerate(media, 1) for track in medium["tracks"]
            if not track["recording"].get("video"))
        if tracks:
            edition = Edition(release["title"], release["artist_credit"][0]["name"], (release.get("date") or "")[:4],
                              " + ".join(dict.fromkeys(medium.get("format") or "?" for medium in media)), 1, tracks, release["id"])
            found.setdefault(tuple(norm_match(track.title) for track in tracks), []).append(edition)
    # A record has its songs on more discs than the CD: the one with the fewest gives the discs.
    same = [min(group, key=lambda edition: (edition.tracks[-1].disc, edition.year or "9999"))._replace(releases=len(group))
            for group in found.values()]
    longest = user_setting("prefer") == "deluxe"
    return tuple(sorted(same, key=lambda edition: (-len(edition.tracks) if longest else 0, -edition.releases, len(edition.tracks))))


class Owned(NamedTuple):
    """The albums of the library, the release group of each by its ID there, and the folders of the sources."""
    albums: list[strays.Album]
    groups: dict[int, str]
    folders: list[strays.Album]


def owned(library: Path, library_db: Path, sources: list[Path]) -> Owned:
    albums = Library(str(library_db), directory=str(library)).albums() if library_db.exists() else []
    return Owned(strays.library_albums(library_db, library), {album.id: album.mb_releasegroupid for album in albums},
                 [strays.known_folder(path) for path in albums_of(sources)])


def marks(groups: list[dict], artist: str, have: Owned) -> dict[str, str]:
    """What the user has of these albums of one artist: "have", "incomplete" (in the library) or "waiting" (in a source)."""
    found: dict[str, str] = {}
    wanted = norm_match(artist)
    # shortcut: by name, a folder goes to the first album of that name (albums before singles); compare the songs if that misleads.
    by_name: dict[str, str] = {}
    for group in groups:
        by_name.setdefault(strays.Album(artist, group["title"], []).key[1], group["id"])
    for album in have.albums:
        group = have.groups.get(album.id) or (by_name.get(album.key[1]) if album.key[0] == wanted else None)
        if group and found.get(group) != "have":
            found[group] = "incomplete" if album.holes() else "have"
    for folder in have.folders:
        if folder.key[0] == wanted and (group := by_name.get(folder.key[1])):
            found.setdefault(group, "waiting")
    return found


def links(artist: str) -> list[dict]:
    """The links that MusicBrainz has for the artist."""
    return _get(f"artist/{check_id(artist)}", inc="url-rels").get("url_relations") or []


def picture(artist: str) -> str:
    """The address of the artist's picture on Wikimedia Commons, by MusicBrainz' links; "" without one."""
    found = {link["type"]: link["url"]["resource"] for link in links(artist)}
    name = found.get("image", "").partition("commons.wikimedia.org/wiki/File:")[2]
    if not name and (entity := re.search(r"/(Q\d+)$", found.get("wikidata", ""))):
        try:
            answer = _remembered(f"wikidata {entity[1]}", lambda: _api().session.get("https://www.wikidata.org/w/api.php", params={
                "action": "wbgetclaims", "entity": entity[1], "property": "P18", "format": "json"}).json())
            name = urllib.parse.quote(answer["claims"]["P18"][0]["mainsnak"]["datavalue"]["value"])
        except (KeyError, ValueError):
            pass  # No picture there.
    return f"https://commons.wikimedia.org/wiki/Special:FilePath/{name}?width=240" if name else ""


def scans(release: str) -> list[dict]:
    """The pictures of a release at the Cover Art Archive but for its front: what each one is, a small one and a large one."""
    def ask() -> list[dict]:
        try:
            images = _api().session.get(f"https://coverartarchive.org/release/{check_id(release)}/").json()["images"]
        except HTTPError as exc:
            if exc.response is None or exc.response.status_code != 404:
                raise
            return []  # It has none.
        except (KeyError, TypeError, ValueError) as exc:
            raise RequestException("no answer of the Cover Art Archive") from exc
        found = []
        for image in images:
            sizes = image.get("thumbnails") or {}
            small, large = sizes.get("250") or sizes.get("small"), sizes.get("1200") or sizes.get("large") or image.get("image")
            if small and large and not image.get("front"):
                found.append({"what": ", ".join(image.get("types") or []) or "Other", "note": image.get("comment") or "",
                              "small": re.sub("^http:", "https:", small), "large": re.sub("^http:", "https:", large)})
        return sorted(found, key=lambda one: "Back" not in one["what"])
    try:
        return _remembered(f"scans {release}", ask)
    except Failed as exc:
        raise Failed("The Cover Art Archive did not answer. Try again in a minute.") from exc


class Found(NamedTuple):
    """The files of one person for an album."""
    edition: Edition
    files: dict[Track, Copy]

    def lacks(self) -> list[Track]:
        return [track for track in self.edition.tracks if track not in self.files]


def album_folder(filename: str) -> str:
    folder = PureWindowsPath(filename.replace("/", "\\")).parent
    return str(folder.parent if DISC_FOLDER.match(folder.name) else folder)


def fit(edition: Edition, files: list[Copy], live: bool) -> Found:
    """Which file is which track. Long titles first: "Wires" also ends "Hearts/Wires"."""
    left, mapping = list(files), {}
    for track in sorted(edition.tracks, key=lambda track: -len(track.title)):
        song = wanted(edition, track)
        fitting = [copy for copy in left if copy.seconds and names(song, copy.filename, live)
                   and abs(copy.seconds - (track.seconds or copy.seconds)) <= LENGTH_GAP + 1]
        if fitting:
            mapping[track] = min(fitting, key=lambda copy: abs(copy.seconds - (track.seconds or copy.seconds)))
            left.remove(mapping[track])
    return Found(edition, mapping)


def wanted(edition: Edition, track: Track) -> Wanted:
    return Wanted(track.title, [edition.artist], edition.album, track.seconds, "")


def choose(versions: tuple[Edition, ...], copies: list[Copy], tried: set[tuple[str, str]], live: bool = False) -> list[Found]:
    """The shared folders with the album, best first: complete ones, then those that lack a few songs."""
    folders: dict[tuple[str, str], list[Copy]] = {}
    for copy in copies:
        folders.setdefault((copy.user, album_folder(copy.filename)), []).append(copy)
    ranked = []
    for files in folders.values():
        if any((copy.user, copy.filename) in tried for copy in files):
            continue
        fits = [fit(edition, files, live) for edition in versions]
        found = next((found for found in fits if not found.lacks()), fits[0])
        if found.files and len(found.lacks()) <= FEW and len(found.lacks()) < len(found.files):
            chosen = found.files.values()
            ranked.append((
                (-len(found.lacks()), -versions.index(found.edition), not any(is_vinyl(copy.filename) for copy in chosen),
                 files[0].ready, min(copy.bits for copy in chosen), min(copy.rate for copy in chosen), files[0].speed), found))
    return [found for _, found in sorted(ranked, key=lambda pair: pair[0], reverse=True)]


def record_path(library_db: Path) -> Path:
    """The albums asked for, by release group: a list of attempts, see `Downloads.ask`."""
    return library_db.with_suffix(".downloads.json")


def read_record(library_db: Path) -> dict[str, list[dict]]:
    path = record_path(library_db)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def hidden_path(library_db: Path) -> Path:
    """The failed downloads that the person took off the page's list: release groups and `playlist.song_id`s."""
    return library_db.with_suffix(".hidden.json")


def read_hidden(library_db: Path) -> set[str]:
    path = hidden_path(library_db)
    return set(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else set()


def set_hidden(library_db: Path, names: set[str], hide: bool) -> None:
    path = hidden_path(library_db)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Not `locked`: a download holds that for minutes, and the page must not wait for it.
    with path.with_suffix(".hidden-lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = read_hidden(library_db)
        if (now := before | names if hide else before - names) != before:
            write_whole(path, json.dumps(sorted(now)))


def wanted_again(library_db: Path, names: set[str]) -> None:
    """The person asks for these: a try that fails is shown again."""
    if names & read_hidden(library_db):
        set_hidden(library_db, names, False)


def hide(library: Path, library_db: Path, names: list[str], wanted: bool) -> int:
    """Take downloads off the list and look for them no longer, or put them on it again."""
    hidden, looking = read_hidden(library_db), read_looking(library_db)
    known = hidden if not wanted else hidden | set(looking) | set(read_record(library_db)) | set(songs_known(library, library_db))
    if unknown := [name for name in names if name not in known or name.startswith("/")]:
        raise ValueError(f"{'not a download' if wanted else 'not hidden'}: {', '.join(unknown)}")
    changed = [name for name in dict.fromkeys(names) if (name in hidden) != wanted or wanted and name in looking]
    for name in names if wanted else ():
        keep_looking(library_db, name, None)
    set_hidden(library_db, set(names), wanted)
    records.data(changed=changed)
    print("\n".join(f"{'Hidden' if wanted else 'On the list again'}: {name}" for name in changed) or "Nothing to change.")
    return 0


def songs_known(library: Path, library_db: Path, items=None) -> dict[str, Wanted]:
    """The songs that a download may name, by ID: those that the last search found missing, those asked for from a playlist, and the suspect ones.
    `items`: the songs of the library, if they were read already."""
    if items is None:
        items = list(Library(str(library_db), directory=str(library)).items()) if library_db.exists() else []
    lists = [path for path in (missing_list(library_db), playlist_songs(library_db)) if items and path.exists()]
    songs = [song for path in lists for song in soulseek.songs_of(path, items)] + soulseek.suspects_of(
        items, Verdicts(verdicts_path(library_db)).entries)
    return {song_id(song): song for song in songs}


def states(library: Path, library_db: Path, sources: list[Path], items=None) -> dict[str, dict]:
    """How far slskd is with the missing songs, the copies of suspect tracks and the albums (by their MusicBrainz ID)."""
    songs = songs_known(library, library_db, items)
    if not songs and not read_record(library_db) or not user_setting("slskd_key"):
        return {}
    downloads = Downloads(library, library_db, sources)
    transfers = downloads.slskd.transfers(timeout=5)
    found = {name: state | {"title": song.title} for name, song in songs.items()
             if (state := downloads.song_status(soulseek.progress(song, transfers)))}
    found |= {group: downloads.status(group, transfers) for group in downloads.record}
    hidden = read_hidden(library_db)
    return {name: state for name, state in found.items()
            if state and not (name in hidden and state["state"] in (*FAILED, "checking"))}


def looking_path(library_db: Path) -> Path:
    """The albums and songs that nobody shared: {ID: {"title", "artist", "album" and "song" (songs only: what to
    search for), "live", "last": time}}."""
    return library_db.with_suffix(".looking.json")


def read_looking(library_db: Path) -> dict[str, dict]:
    path = looking_path(library_db)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def keep_looking(library_db: Path, name: str, wanted: dict | None) -> None:
    """Look for it again every day; with None, no longer."""
    path = looking_path(library_db)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".looking-lock").open("w") as lock:  # Not `locked`, as for the hidden ones.
        fcntl.flock(lock, fcntl.LOCK_EX)
        looking = read_looking(library_db)
        if looking.pop(name, None) is None and not wanted:
            return
        if wanted:
            looking[name] = wanted | {"last": time.time()}
        write_whole(path, json.dumps(looking, ensure_ascii=False))


def look_again(library_db: Path) -> dict[str, dict]:
    """What is due for another search."""
    return {name: one for name, one in read_looking(library_db).items() if time.time() - one["last"] >= DAY}


@contextmanager
def locked(library_db: Path, wait: bool = True):
    """One process at a time may ask for albums. Without `wait`, BlockingIOError if another one does."""
    path = record_path(library_db).with_suffix(".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not wait:
                raise
            print(WAITING, flush=True)
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def files_of(attempt: dict, transfers: list[dict]) -> dict[str, dict]:
    """The newest transfer of each file of an attempt. By batch: the same song may be asked for by itself too."""
    return {file["filename"]: file for file in transfers
            if file.get("batchId") in attempt["batches"] and file["filename"] in attempt["songs"]}


def stem_key(filename: str) -> str:
    """A file by its name, without folders: another computer may have written it."""
    return norm_match(PureWindowsPath(filename.replace("/", "\\")).stem)


def folder_names(path: Path) -> set[str]:
    """The names a download may have given to the folder `path`: it may be a disc folder in it."""
    return {path.name, path.parent.name}


def progress(attempts: list[dict], transfers: list[dict]) -> dict | None:
    """The last download of an album: {"state": "active" | "done" | "partial" | "failed", "percent", "left"}."""
    songs, files = attempts[-1]["songs"], files_of(attempts[-1], transfers)
    if not files:
        return None  # Cleared from slskd's list.
    done = {name for name, file in files.items() if "Succeeded" in file["state"]}
    if any(map(soulseek.coming, files.values())):
        percent = sum(100 if name in done else file.get("percentComplete") or 0 for name, file in files.items()) / len(songs)
        return {"state": "active", "percent": int(percent), "left": len(songs) - len(done)}
    return {"state": "done" if len(done) == len(songs) else "partial" if done else "failed", "percent": 0,
            "left": len(songs) - len(done)}


def copy_rank(copy: Copy) -> list[int]:
    return [1, 1, not is_vinyl(copy.filename), copy.bits, copy.rate]


def item_rank(item: SimpleNamespace, verdicts: dict[str, dict]) -> list[int]:
    """How good a track of `strays.library_songs` is, in the order of the quality_upgrade plugin: that decides at the import."""
    lossless, bits, rate, _ = quality(item)
    if not lossless:
        return [0, 0, 0, 0, 0]
    entry = verdicts.get(str(item.filepath)) or {}
    return [1, not entry.get("notes") or bool(entry.get("ok")), not item.vinyl, bits, rate]


_asking: set[str] = set()


def _answered(group: str, look: bool = True) -> bool:
    """Whether the editions of an album are saved. If not, `look` gets them in the background."""
    with _database() as database:
        if database.execute("SELECT 1 FROM answers WHERE question LIKE 'release?%' AND instr(question, ?) AND time > ?",
                            (group, time.time() - KEEP_ANSWERS)).fetchone():
            return True

    def ask() -> None:
        try:
            editions(group)
        except Exception as exc:  # The next look asks again.
            print(f"MusicBrainz: {exc}", file=sys.stderr)
        finally:
            _asking.discard(group)
    if look and group not in _asking:
        _asking.add(group)
        threading.Thread(target=ask, daemon=True).start()
    return False


def releases_of(folders: list[strays.Album], library_db: Path, wait: bool = True, look: bool = True) -> dict[Path, str]:
    """The release of each source folder that is an album downloaded here, or songs of it. Only if all its
    songs are there: a part of it, imported as that release, would count as the album.
    Without `wait`, MusicBrainz is asked in the background, and the next call knows more; without `look`, not at all."""
    releases: dict[Path, str] = {}
    record = read_record(library_db)
    files = {folder.path: {norm_match(file.stem) for file in audio_files(folder.path)} for folder in folders} if record else {}
    for group, attempts in record.items():
        for attempt in attempts:
            songs = {stem_key(name): tuple(track[:3])
                     for name, track in attempt["songs"].items()}
            mine = [folder for folder in folders if files[folder.path] and files[folder.path] <= songs.keys()]
            tracks = {tuple(track[:3]) for track in attempt["songs"].values()}
            if {songs[name] for folder in mine for name in files[folder.path]} != tracks:
                continue
            if not wait and not _answered(group, look):
                continue
            try:
                edition = next((one for one in editions(group) if {track[:3] for track in one.tracks} == tracks), None)
            except ValueError:  # MusicBrainz is busy: beets then looks for the match itself.
                continue
            if edition and all(folder.key[0] == norm_match(edition.artist)
                               or folder_names(folder.path) & set(attempt.get("folders", ())) for folder in mine):
                releases |= {folder.path: edition.release for folder in mine}
    return releases


def downloads_of(folders: list[strays.Album], library_db: Path) -> dict[Path, str]:
    """The download (its release group) that each source folder came from, also while it is only a part of it."""
    downloads: dict[Path, str] = {}
    record = read_record(library_db)
    for folder in folders if record else ():
        files = {norm_match(file.stem) for file in audio_files(folder.path)}
        for group, attempts in record.items():
            artist, own = attempts[-1].get("artist"), attempts[-1].get("folders")
            # The uploader may write the artist in another way. Records of older versions have no folder names.
            if own is not None and not folder_names(folder.path) & set(own):
                continue
            if files and (own or not artist or norm_match(artist) == folder.key[0]) and files <= {
                    stem_key(name) for name in attempts[-1]["songs"]}:
                downloads[folder.path] = group
    return downloads


def arriving(folders: list[strays.Album], library: Path, library_db: Path, sources: list[Path],
             patient: bool = False) -> set[Path]:
    """The source folders of albums that slskd still downloads, or that are still in the virus check.
    `patient`: also of those that lack songs which `repair` will ask for again."""
    if not (found := downloads_of(folders, library_db)):
        return set()
    downloads = Downloads(library, library_db, sources)
    transfers = downloads.slskd.transfers()
    coming = {group for group in set(found.values())
              if (state := downloads.status(group, transfers)) and (
                  state["state"] in ("active", "checking") or patient and state["state"] in FAILED and state["again"])}
    return {path for path, group in found.items() if group in coming}


def unsettled(folders: list[strays.Album], library_db: Path) -> set[Path]:
    """The source folders that may still get songs, when slskd cannot tell."""
    record = read_record(library_db)
    return {path for path, group in downloads_of(folders, library_db).items() if not record[group][-1].get("settled")}


class Downloads:
    """The albums asked for from Soulseek, and what became of them."""

    def __init__(self, library: Path, library_db: Path, sources: list[Path], ask: bool = True) -> None:
        """Without `ask`, only what the records tell."""
        self.library, self.library_db, self.sources = library, library_db, sources
        self.slskd = soulseek.connect() if ask else None
        self.record = read_record(library_db)

    def save(self) -> None:
        write_whole(record_path(self.library_db), json.dumps(self.record, ensure_ascii=False))

    @cached_property
    def arrived(self) -> dict[str, set[str]] | None:
        """The files in the sources, each with the names of its folders; None if they cannot tell what arrived."""
        if not self.sources or not all(source.is_dir() for source in self.sources):
            return None
        arrived: dict[str, set[str]] = {}
        for source in self.sources:
            for path in audio_files(source):
                arrived.setdefault(norm_match(path.stem), set()).update(folder_names(path.parent))
        return arrived

    def came(self, filename: str, attempt: dict | None = None) -> bool:
        """Whether a file is in the sources; with an attempt, in one of its folders: many albums have an "01 Intro"."""
        folders = (self.arrived or {}).get(stem_key(filename), set())
        own = attempt.get("folders") if attempt else None
        return bool(folders if own is None else folders & set(own))

    @cached_property
    def library_ranks(self) -> dict[str, dict[str, list[int]]]:
        """The songs of the library by release group, and how good they are. Read once: a list of downloads needs it often."""
        verdicts = Verdicts(verdicts_path(self.library_db)).entries
        ranks: dict[str, dict[str, list[int]]] = {}
        for item in strays.library_songs(self.library_db, self.library):
            if item.group:
                ranks.setdefault(item.group, {})[title_key(item.title)] = item_rank(item, verdicts)
        return ranks

    def in_library(self, group: str) -> dict[str, list[int]]:
        return self.library_ranks.get(group, {})

    def has(self, group: str, attempt: dict, title: str) -> bool:
        """Whether the library has a song of an attempt; if that was for a better copy, whether it has a better one."""
        rank = self.in_library(group).get(title_key(title))
        return bool(rank and rank > (attempt["better"] or []))

    def held(self, file: dict, attempt: dict | None = None) -> bool:
        """Whether a file is downloaded, but has not come to the sources: a virus check may stand between."""
        return "Succeeded" in file["state"] and self.arrived is not None and not self.came(file["filename"], attempt)

    def status(self, group: str, transfers: list[dict]) -> dict | None:
        """`progress`, but "done" only if the songs came to the sources. Before that "checking", and "held" if
        that takes too long. "checking" also counts the songs that are at it."""
        attempt = self.record[group][-1]
        state = progress(self.record[group], transfers)
        if not state:
            return None
        state |= {"title": attempt["title"], "artist": attempt.get("artist", ""), "songs": len(attempt["songs"]), "checking": 0, "again": attempt["repairs"] < MAX_REPAIRS}
        if attempt.get("settled") or self.arrived is None:
            return state
        have = self.in_library(group)
        state["checking"] = sum(self.held(file, attempt) and age(file) <= CHECK_TIME and title_key(attempt["songs"][name][2]) not in have
                                for name, file in files_of(attempt, transfers).items())
        if state["state"] != "active":
            lost = self.lost(group, attempt, transfers)
            state["left"] = len(lost)
            if not lost:
                state["state"] = "checking" if state["checking"] else "done"
            elif state["state"] == "done":
                state["state"] = "held"
        return state

    def song_status(self, state: dict | None) -> dict | None:
        """The same for the `soulseek.progress` of a single song."""
        file = state.pop("file", None) if state else None
        if file and self.held(file):
            state["state"] = "checking" if age(file) <= CHECK_TIME else "held"
        return state

    def lost(self, group: str, attempt: dict, transfers: list[dict]) -> list[str]:
        """The files that will not come: failed, stuck in a queue, not taken by slskd, or downloaded but held back by a check."""
        files = files_of(attempt, transfers)
        if not files:
            return []  # Cleared from slskd's list: nothing to tell.
        lost = []
        for name, (_, _, title, _) in attempt["songs"].items():
            if self.has(group, attempt, title):
                continue
            file = files.get(name)
            if file is None:  # Failed, or cleared from slskd's list after it came.
                if not self.came(name, attempt):
                    lost.append(name)
            elif not soulseek.coming(file) and "Succeeded" not in file["state"]:
                lost.append(name)
            elif self.held(file, attempt) and age(file) > CHECK_TIME:
                lost.append(name)
        return lost

    def to_repair(self, transfers: list[dict]) -> dict[str, list[str]]:
        """The albums that lack files and are due for another try. Marks the complete ones as settled."""
        due, hidden = {}, read_hidden(self.library_db)
        for group, attempts in self.record.items():
            attempt = attempts[-1]
            if group in hidden or attempt.get("settled"):
                continue
            if lost := self.lost(group, attempt, transfers):
                if time.time() - attempt["repaired"] >= (REPAIR_INTERVAL if attempt["repairs"] < MAX_REPAIRS else DAY):
                    due[group] = lost
            elif self.arrived is not None and (files := files_of(attempt, transfers)) and all(
                    "Succeeded" in file["state"] and age(file) > CHECK_TIME for file in files.values()):
                attempt["settled"] = True
        return due

    def repair(self, group: str, lost: list[str], transfers: list[dict]) -> bool:
        """Get another copy of the lost songs only; of the whole album if nothing of it came."""
        attempt = self.record[group][-1]
        attempt["repairs"], attempt["repaired"] = attempt["repairs"] + 1, time.time()
        if len(lost) == len(attempt["songs"]):
            return self.ask(group, attempt["title"], attempt["live"], attempt["better"], transfers)
        print(f"    {len(lost)} song(s) did not arrive: looking for another copy")
        first = editions(group)[0]
        try:
            return all([self.fetch(attempt, wanted(first, Track(*attempt["songs"][name])), name, transfers) for name in lost])
        finally:
            self.save()

    def fetch(self, attempt: dict, song: Wanted, name: str, transfers: list[dict]) -> bool:
        """Get one song by itself, in place of the file `name` of the attempt."""
        print(f"    {song.title}", flush=True)
        try:
            got = soulseek.fetch(self.slskd, song, transfers)
        except SlskdError as exc:
            if exc.status in soulseek.HOPELESS:
                raise
            print(f"    {printable(str(exc))}")
            return False
        if got:
            copy, batch = got
            if (old := files_of(attempt, transfers).get(name)) and soulseek.stuck(old):
                self.slskd.cancel([old])
            attempt["songs"][copy.filename] = attempt["songs"].pop(name)
            attempt["batches"].append(batch)
            if "folders" in attempt:
                attempt["folders"].append(soulseek.folder_for(song, copy))
        return bool(got)

    def album(self, group: str, title: str, live: bool, better: list[int] | None = None) -> bool:
        """Get an album, or what is still missing of it. `better`: only a copy that ranks above this."""
        set_hidden(self.library_db, {group}, False)  # Asked for again: its problems count again.
        transfers = self.slskd.transfers()
        if attempts := self.record.get(group):
            attempt, state = attempts[-1], progress(attempts, transfers)
            attempt["repairs"] = 0  # The tries of its own start again too.
            lost = self.lost(group, attempt, transfers)
            if lost and len(lost) < len(attempt["songs"]):
                return self.repair(group, lost, transfers)
            if state and state["state"] == "active":
                print("    already downloading")
                return True
            # A copy asked for as a better one still counts; one that the library now has as `better` does not.
            if state and not lost and not (better and (attempt["rank"] <= better or attempt["better"] != better)):
                print("    already downloaded: import it")
                return True
        return self.ask(group, title, live, better, transfers)

    def ask(self, group: str, title: str, live: bool, better: list[int] | None, transfers: list[dict]) -> bool:
        """Find the album and queue it from one person."""
        attempts = self.record.get(group, [])
        versions = editions(group)
        if not versions:
            print("    MusicBrainz has no tracklist for it")
            return False
        first = versions[0]
        if better:  # A shorter edition would leave the other songs as they are.
            size = len(self.in_library(group))
            versions = tuple(edition for edition in versions if len(edition.tracks) >= size) or versions
        # "Deftones Deftones" would find all that they made.
        same_name = norm_match(first.album) == norm_match(first.artist)
        found = self.slskd.find(first.artist, first.year if same_name else first.album)
        batches = {batch for attempt in attempts for batch in attempt["batches"]}
        tried = {(file["username"], file["filename"]) for file in transfers
                 if file.get("batchId") in batches or "Completed" in file["state"] and "Succeeded" not in file["state"]}
        good = choose(versions, found, tried, live)
        if better:
            good = [one for one in good if not one.lacks() and min(map(copy_rank, one.files.values())) > better]
        # A folder of its own for each attempt, and "vinyl" in its name as imports go by it.
        name = search_words(first.artist, first.album)[:60].strip() or "album"
        name = " ".join(filter(None, (name, first.year, f"copy {len(attempts) + 1}" if attempts else "")))
        used = {folder for group_attempts in self.record.values() for one in group_attempts for folder in one.get("folders", ())}
        if {name, f"{name} vinyl"} & used:  # An album and its title track as a single.
            name = f"{name} {group[:8]}"
        for choice in good[:5]:
            copy = min(choice.files.values(), key=copy_rank)
            vinyl = is_vinyl(copy.filename)
            folder = f"{name} vinyl" if vinyl else name
            attempt = {"title": title, "artist": first.artist, "live": live, "better": better, "rank": copy_rank(copy), "batches": [],
                       "folders": [folder], "songs": {copy.filename: list(track) for track, copy in choice.files.items()}
                       # Stays so, as a lost file, if there is no copy now.
                       | {f"missing: {track.title}": list(track) for track in choice.lacks()},
                       "repairs": attempts[-1]["repairs"] if attempts else 0, "repaired": attempts[-1]["repaired"] if attempts else 0}
            self.record[group] = [*attempts, attempt]
            try:
                self.queue(choice, folder, attempt)
            except SlskdError as exc:
                if exc.status:  # Refused. Without an answer slskd may have it: the record stays.
                    self.record[group] = attempts
                    if not attempts:
                        del self.record[group]
                    self.save()
                if exc.status in soulseek.HOPELESS:
                    raise
                print(f"    {printable(copy.user)}: {printable(str(exc))}")
                continue
            print(f"    asked {printable(copy.user)} for {len(choice.files)} of {len(choice.edition.tracks)} songs "
                  f"({copy.bits}/{copy.rate / 1000:g}{', vinyl rip' if vinyl else ''})", flush=True)
            if choice.edition != first:
                print(f"    this is another edition: {len(choice.edition.tracks)} songs instead of {len(first.tracks)}")
            for track in choice.lacks():
                self.fetch(attempt, wanted(choice.edition, track), f"missing: {track.title}", transfers)
            if attempts:
                self.slskd.cancel([file for file in files_of(attempts[-1], transfers).values() if soulseek.stuck(file)])
            self.save()
            return True
        if not good:
            print(f"    nobody shares {'a better copy' if better else 'it complete and lossless'} ({len(found)} file(s) found)")
        return False

    def look_later(self, group: str, title: str, live: bool) -> None:
        """Nobody shares it now. Not for one that came in part: `repair` goes on with that."""
        if group in self.record:
            return
        try:
            artist = next((edition.artist for edition in editions(group)), "")
        except ValueError:  # MusicBrainz is busy.
            artist = ""
        keep_looking(self.library_db, group, {"title": title, "artist": artist, "live": live})

    def queue(self, found: Found, folder: str, attempt: dict) -> None:
        """Queue the files, one batch per disc: slskd puts the files of a batch in one folder."""
        taken = False
        for disc in sorted({track.disc for track in found.files}):
            batch = str(uuid.uuid4())
            copies = [copy for track, copy in sorted(found.files.items()) if track.disc == disc]
            attempt["batches"].append(batch)
            self.save()  # Before slskd starts: without the record nobody would look after the download.
            try:
                self.slskd.download(copies, f"{folder}/CD{disc}" if found.edition.tracks[-1].disc > 1 else folder, batch)
            except SlskdError as exc:
                if not taken or not exc.status:
                    raise
                print(f"    disc {disc}: {printable(str(exc))}")  # Its songs count as lost.
                continue
            taken = True


def age(file: dict) -> float:
    """Seconds since a download ended; 0 if unknown."""
    ended = soulseek.when(file, "endedAt")
    return time.time() - ended if ended else 0


def go_on(exc: ValueError) -> None:
    """Say why one album failed, and go on with the next. Raises if that one would fail too."""
    if isinstance(exc, SlskdError) and exc.status in soulseek.HOPELESS:
        raise exc
    print(f"    {printable(str(exc))}")


def note(group: str, title: str, found: bool, exc: ValueError | None = None) -> bool:
    """Record whether an album that the person asked for is coming. Not for what `repair` tries by itself:
    that nobody shares it today is no problem, as it looks again."""
    records.data(**{"asked" if found else "not_found": [group]})
    if not found:
        records.problem("service" if exc else "not downloaded", group, f"{title}: {exc or 'nobody shares it complete and lossless'}")
    return found


def download(groups: list[dict], library: Path, library_db: Path, sources: list[Path]) -> int:
    """`groups`: {"id", "title", "kind"} of each album."""
    missed = []
    wanted_again(library_db, {group["id"] for group in groups})
    with locked(library_db):
        downloads = Downloads(library, library_db, sources)
        for i, group in enumerate(groups, 1):
            print(f"[{i}/{len(groups)}] {group['title']}", flush=True)
            try:
                if note(group["id"], group["title"], downloads.album(group["id"], group["title"], group["kind"] == "Live")):
                    keep_looking(library_db, group["id"], None)
                    continue
            except ValueError as exc:  # Also MusicBrainz, if it is busy.
                go_on(exc)
                note(group["id"], group["title"], False, exc)
            missed.append(group["title"])
            downloads.look_later(group["id"], group["title"], group["kind"] == "Live")
    print(f"\nAsked for {len(groups) - len(missed)} of {len(groups)} album(s)."
          + (f" Not found: {', '.join(missed)}. `groovedex auto` and the page look again every day." if missed else ""))
    return int(bool(missed))


def better(folder: Path, library: Path, library_db: Path, sources: list[Path]) -> int:
    """Look for a better copy of an album of the library."""
    from .albums import album_in  # Here: it needs the importer, which needs this module.
    album = album_in(Library(str(library_db), directory=str(library)), folder)
    if not album.mb_releasegroupid:
        raise ValueError("this album has no MusicBrainz release: choose its match first")
    wanted_again(library_db, {album.mb_releasegroupid})
    with locked(library_db):
        downloads = Downloads(library, library_db, sources)
        worst = min(downloads.in_library(album.mb_releasegroupid).values())
        print(album, flush=True)
        return int(not note(album.mb_releasegroupid, album.album, downloads.album(
            album.mb_releasegroupid, album.album, "live" in str(album.albumtypes).lower(), worst)))


def retry(groups: list[str], library: Path, library_db: Path, sources: list[Path]) -> int:
    """Look for another copy of what did not arrive of these albums, because the person asks for it."""
    failed = False
    wanted_again(library_db, set(groups))
    with locked(library_db):
        downloads = Downloads(library, library_db, sources)
        looking = read_looking(library_db)
        if unknown := set(groups) - set(downloads.record) - set(looking):
            raise ValueError(f"not downloaded before: {', '.join(sorted(unknown))}")
        for group in groups:
            attempt = downloads.record[group][-1] if group in downloads.record else looking[group] | {"better": None}
            print(attempt["title"], flush=True)
            try:
                found = note(group, attempt["title"], downloads.album(group, attempt["title"], attempt["live"], attempt["better"]))
            except ValueError as exc:
                go_on(exc)
                found = note(group, attempt["title"], False, exc)
            failed |= not found
            if found:
                keep_looking(library_db, group, None)
            elif group in looking:
                keep_looking(library_db, group, looking[group])
    return int(failed)


def still_wanted(looking: dict[str, dict], library: Path, library_db: Path, items) -> dict[str, Wanted]:
    """The songs of `read_looking` that the library still lacks, and all that `songs_known` gives. `items`: the songs of the library."""
    songs = songs_known(library, library_db, items)
    # Those of another list, as of `groovedex download --from`. A suspect song is in `suspects_of` for as long as it is one.
    others = [Wanted(**one["song"]) for name, one in looking.items() if name not in songs and "song" in one and not one["song"]["suspect"]]
    return songs | {song_id(song): song for song in soulseek.lacking(others, items, other_albums=True)}


def failed(library: Path, library_db: Path, sources: list[Path], items, hidden: bool = False) -> set[str]:
    """The downloads that did not work, by the records alone: what nobody shared, and the albums that had to be asked for
    again and still lack songs. `items`: the songs of the library.
    `hidden`: only those that the person took off the list, else only the others."""
    downloads, looking = Downloads(library, library_db, sources, ask=False), read_looking(library_db)
    songs = still_wanted(looking, library, library_db, items)
    found = {name for name in looking if (not downloads.in_library(name) if UUID.fullmatch(name) else name in songs)}
    for group, attempts in downloads.record.items():
        attempt = attempts[-1]
        if attempt["repairs"] and not attempt.get("settled") and any(
                not downloads.has(group, attempt, title) and not downloads.came(name, attempt) for name, (_, _, title, _) in attempt["songs"].items()):
            found.add(group)
    return found & read_hidden(library_db) if hidden else found - read_hidden(library_db)


def search_again(downloads: Downloads) -> None:
    """The daily search for what nobody shared before."""
    library_db, due = downloads.library_db, look_again(downloads.library_db)
    items = list(Library(str(library_db), directory=str(downloads.library)).items()) if due and library_db.exists() else []
    songs = still_wanted(due, downloads.library, library_db, items)
    for name, one in due.items():
        album = bool(UUID.fullmatch(name))
        if album and downloads.in_library(name) or not album and name not in songs:
            keep_looking(library_db, name, None)  # It has come in another way.
            continue
        print(f"{one['title']}: looking again", flush=True)
        try:
            found = downloads.album(name, one["title"], one["live"]) if album else soulseek.ask(downloads.slskd, songs[name], downloads.slskd.transfers())
        except ValueError as exc:
            keep_looking(library_db, name, one)
            go_on(exc)
            continue
        keep_looking(library_db, name, None if found else one)
        records.data(**{"asked" if found else "not_found": [name]})


def repair(library: Path, library_db: Path, sources: list[Path]) -> int:
    """Look for another copy of the songs that did not arrive, a few times and then every day, and for what
    nobody shared before. Silent if there are none."""
    if not look_again(library_db) and all(attempts[-1].get("settled") for attempts in read_record(library_db).values()):
        return 0
    try:
        with locked(library_db, wait=False):
            downloads = Downloads(library, library_db, sources)
            transfers = downloads.slskd.transfers()
            for group, lost in downloads.to_repair(transfers).items():
                print(downloads.record[group][-1]["title"], flush=True)
                try:
                    records.data(**{"asked" if downloads.repair(group, lost, transfers) else "not_found": [group]})
                except ValueError as exc:
                    go_on(exc)
                finally:
                    downloads.save()  # The try counts, or it would come again every few minutes.
            downloads.save()
            search_again(downloads)
    except BlockingIOError:
        print("Another groovedex task downloads now, so this one asked for nothing. Run it again later.")
    return 0


def run_all(kinds: tuple[str, ...], library: Path, library_db: Path, sources: list[Path]) -> int:
    """List the releases of these KINDS that the library lacks, of all its artists."""
    from .discover import artists  # It needs this module.
    mine, have = sorted(artists(library, library_db).items(), key=lambda one: one[1].name.casefold()), owned(library, library_db, sources)
    lacking, failed = [], []
    for done, (artist, about) in enumerate(mine, 1):
        records.progress("artist", None, done, len(mine))
        try:
            groups = albums_by(artist)
        except (Failed, KeyError) as exc:
            failed.append(about.name)
            if isinstance(exc.__cause__, (NoConnection, Timeout)):  # beets has tried for half a minute: the others would wait as long.
                failed += [other.name for _, other in mine[done:]]
                break
            continue
        marked = marks(groups, about.name, have)
        some = [{key: group[key] for key in ("id", "title", "kind", "date")} | {"artist": about.name, "artist_id": artist}
                for group in groups if group["kind"] in kinds and group["id"] not in marked]
        if some:
            print(f"\n{about.name}")
        for group in some:
            print(f"  {group['id']}  {group['date'][:4] or '    '}  {group['title']}{ {'EPs': ' (EP)', 'Singles': ' (single)'}.get(group['kind'], '')}")
        lacking += some
    unique = list({group["id"]: group for group in lacking}.values())  # Two artists may have made one together.
    records.data(albums=unique)
    print(f"\n{len(unique)} that you lack. Download one: groovedex discography ARTIST --download ID" if unique else "You lack nothing of your artists.")
    for name in failed:
        records.problem("service", text=f"MusicBrainz: {name}")
    if failed:
        print(f"MusicBrainz did not answer for {len(failed)} artist(s): {', '.join(failed)}", file=sys.stderr)
    return int(bool(failed))


def run(artist: str, chosen: list[str], library: Path, library_db: Path, sources: list[Path]) -> int:
    """List the albums of `artist` (a name or a MusicBrainz ID), or download the chosen ones."""
    name = artist
    if not UUID.fullmatch(artist):
        found = find_artists(artist)
        exact = [one for one in found if one["exact"]]
        if len(exact) != 1:
            for one in found:
                print(f"  {one['id']}  {one['name']}  {', '.join(one['details'])}")
            records.data(artists=[{key: one[key] for key in ("id", "name", "details")} for one in found])
            raise Failed(f"several artists have the name {artist}: use the ID of one" if found else "MusicBrainz knows no such artist")
        one = exact[0]
    else:
        one = _artist(_get(f"artist/{artist}"))
    artist, name = one["id"], one["name"]
    groups = albums_by(artist)
    if not chosen:
        remember_artist({key: one[key] for key in ("id", "name", "details")})  # The page offers it again.
    have = marks(groups, name, owned(library, library_db, sources))
    if chosen:
        if unknown := set(chosen) - {"albums", *(group["id"] for group in groups)}:
            raise ValueError(f"not an album of {name}: {', '.join(sorted(unknown))}")
        return download([group for group in groups if group["id"] in chosen
                         or "albums" in chosen and group["kind"] == "Albums" and group["id"] not in have], library, library_db, sources)
    records.data(albums=[{key: group[key] for key in ("id", "title", "kind", "date")} | {"mark": have.get(group["id"], "")} for group in groups])
    words = {"have": "in the library", "incomplete": "incomplete", "waiting": "in a source folder"}
    for kind in KINDS:
        if some := [group for group in groups if group["kind"] == kind]:
            print(f"\n{kind}")
            for group in some:
                print(f"  {group['id']}  {group['date'][:4] or '    '}  {group['title']}"
                      + (f"  ({words[have[group['id']]]})" if group["id"] in have else ""))
    return 0
