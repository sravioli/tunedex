"""`tunedex discography`: the albums of an artist, by MusicBrainz, and their download from Soulseek.

An album is searched once and taken whole from one person: one version, one quality.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from functools import lru_cache
from pathlib import Path, PureWindowsPath
from typing import NamedTuple

from beets.library import Library
from beetsplug._utils.musicbrainz import MusicBrainzAPI
from requests.exceptions import RequestException

from . import soulseek, strays
from .config import user_setting
from .playlist import Wanted, search_words
from .scan import DISC_FOLDER, albums_of
from .soulseek import Copy, Slskd, SlskdError, is_vinyl, names, printable
from .strays import LENGTH_GAP
from .text import norm_match

KINDS = ("Albums", "EPs", "Singles", "Live", "Compilations", "Other")
FEW = 2  # Songs that a shared folder may lack: they are then searched one by one.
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


@lru_cache(maxsize=1)
def _api() -> MusicBrainzAPI:
    return MusicBrainzAPI()


def _get(path: str, **params) -> dict:
    try:
        with _lock:
            return _api().get_json(f"{_api().api_root}/{path}", params=params)
    except RequestException as exc:
        raise ValueError("MusicBrainz did not answer (it may be busy). Try again in a minute.") from exc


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


@lru_cache(maxsize=100)
def find_artists(name: str) -> list[dict]:
    words = re.sub(r'(["\\])', r"\\\1", name.strip())
    if not words:
        raise ValueError("type the name of an artist")
    return [{"id": artist["id"], "name": artist["name"], "exact": norm_match(artist["name"]) == norm_match(name),
             "details": [str(value) for value in (artist.get("disambiguation"), artist.get("type"), artist.get("country")) if value]}
            for artist in _get("artist", query=f'artist:"{words}" OR alias:"{words}"', limit=8)["artists"]]


def kind_of(group: dict) -> str:
    secondary = set(group.get("secondary_types") or ()) - {"Soundtrack"}
    if "Live" in secondary:
        return "Live"
    if secondary:
        return "Compilations" if secondary == {"Compilation"} else "Other"
    return {"Album": "Albums", "EP": "EPs", "Single": "Singles"}.get(group.get("primary_type") or "", "Other")


@lru_cache(maxsize=100)
def albums_by(artist: str) -> list[dict]:
    """The albums, EPs, singles… of an artist: by kind, then by date."""
    groups = _pages("release-group", "release_groups", "release_group_count", artist=check_id(artist),
                    **{"release-group-status": "website-default"})
    return sorted(({"id": group["id"], "title": group["title"], "date": group.get("first_release_date") or "",
                    "kind": kind_of(group)} for group in groups),
                  key=lambda group: (KINDS.index(group["kind"]), group["date"] or "9999"))


@lru_cache(maxsize=500)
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
                              " + ".join(dict.fromkeys(medium.get("format") or "?" for medium in media)), 1, tracks)
            found.setdefault(tuple(norm_match(track.title) for track in tracks), []).append(edition)
    # A record has its songs on more discs than the CD: the one with the fewest gives the discs.
    same = [min(group, key=lambda edition: (edition.tracks[-1].disc, edition.year or "9999"))._replace(releases=len(group))
            for group in found.values()]
    longest = user_setting("prefer") == "deluxe"
    return tuple(sorted(same, key=lambda edition: (-len(edition.tracks) if longest else 0, -edition.releases, len(edition.tracks))))


def marks(groups: list[dict], artist: str, library: Path, library_db: Path, sources: list[Path]) -> dict[str, str]:
    """What the user has of these albums: "have", "incomplete" (in the library) or "waiting" (in a source)."""
    found: dict[str, str] = {}
    wanted = norm_match(artist)
    # shortcut: by name, a folder goes to the first album of that name (albums before singles); compare the songs if that misleads.
    by_name: dict[str, str] = {}
    for group in groups:
        by_name.setdefault(strays.Album(artist, group["title"], []).key[1], group["id"])
    albums = Library(str(library_db), directory=str(library)).albums() if library_db.exists() else []
    ids = {album.id: album.mb_releasegroupid for album in albums}
    for album in strays.library_albums(library_db, library):
        group = ids.get(album.id) or (by_name.get(album.key[1]) if album.key[0] == wanted else None)
        if group and found.get(group) != "have":
            found[group] = "incomplete" if album.holes() else "have"
    for folder in map(strays.read_folder, albums_of(sources)):
        if folder.key[0] == wanted and (group := by_name.get(folder.key[1])):
            found.setdefault(group, "waiting")
    return found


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
    """The downloads asked for: {release group: [{"batches": [slskd batch], "songs": {file: [disc, number, title, seconds]}}]}."""
    return library_db.with_suffix(".downloads.json")


def read_record(library_db: Path) -> dict[str, list[dict]]:
    path = record_path(library_db)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def progress(attempts: list[dict], transfers: list[dict]) -> dict | None:
    """The last download of an album: {"state": "active" | "done" | "partial" | "failed", "percent", "left"}."""
    batches = set(attempts[-1]["batches"])
    files = {file["filename"]: file for file in transfers if file.get("batchId") in batches}  # The newest of each.
    if not files:
        return None  # Cleared from slskd's list.
    songs = attempts[-1]["songs"]
    done = {name for name, file in files.items() if "Succeeded" in file["state"]}
    if any("Completed" not in file["state"] for file in files.values()):
        percent = sum(100 if name in done else file.get("percentComplete") or 0 for name, file in files.items()) / len(songs)
        return {"state": "active", "percent": int(percent), "left": []}
    return {"state": "done" if len(done) >= len(songs) else "partial" if done else "failed", "percent": 0,
            "left": [song for name, song in songs.items() if name not in done]}


def ask(slskd: Slskd, found: Found, folder: str) -> dict:
    """Queue the files, one batch per disc: slskd puts the files of a batch in one folder."""
    discs = sorted({track.disc for track in found.files})
    attempt = {"batches": [], "songs": {copy.filename: list(track) for track, copy in found.files.items()}}
    for disc in discs:
        batch = str(uuid.uuid4())
        copies = [copy for track, copy in sorted(found.files.items()) if track.disc == disc]
        try:
            slskd.download(copies, f"{folder}/CD{disc}" if found.edition.tracks[-1].disc > 1 else folder, batch)
        except SlskdError as exc:
            if not attempt["batches"]:
                raise
            print(f"    disc {disc}: {printable(str(exc))}")  # Its songs count as failed: "the rest".
            continue
        attempt["batches"].append(batch)
    return attempt


def download_album(slskd: Slskd, group: str, live: bool, library_db: Path, transfers: list[dict]) -> bool:
    record = read_record(library_db)
    attempts = record.get(group, [])
    versions = editions(group)
    if not versions:
        print("    MusicBrainz has no tracklist for it")
        return False
    first = versions[0]
    state = progress(attempts, transfers) if attempts else None
    if state and state["state"] in ("active", "done"):
        print("    already downloading" if state["state"] == "active" else "    already downloaded: import it")
        return True
    if state and state["state"] == "partial":
        print(f"    {len(state['left'])} song(s) did not arrive: looking for them one by one")
        soulseek.run([wanted(first, Track(*song)) for song in state["left"]], slskd=slskd)
        return True
    # "Deftones Deftones" would find all that they made.
    same_name = norm_match(first.album) == norm_match(first.artist)
    found = slskd.search(search_words(first.artist, first.year if same_name else first.album))
    good = choose(versions, found, {(file["username"], file["filename"]) for file in transfers
                                       if "Completed" in file["state"] and "Succeeded" not in file["state"]}, live)
    # A folder of its own for each attempt, and "vinyl" in its name as imports go by it.
    name = search_words(first.artist, first.album)[:60].strip() or "album"
    name = " ".join(filter(None, (name, first.year, f"copy {len(attempts) + 1}" if attempts else "")))
    for choice in good[:5]:
        copy = next(iter(choice.files.values()))
        try:
            attempt = ask(slskd, choice, f"{name} vinyl" if is_vinyl(copy.filename) else name)
        except SlskdError as exc:
            if exc.status in soulseek.HOPELESS:
                raise
            print(f"    {printable(copy.user)}: {printable(str(exc))}")
            continue
        record[group] = [*attempts, attempt]
        record_path(library_db).parent.mkdir(parents=True, exist_ok=True)
        record_path(library_db).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        print(f"    asked {printable(copy.user)} for {len(choice.files)} of {len(choice.edition.tracks)} songs "
              f"({copy.bits}/{copy.rate / 1000:g}{', vinyl rip' if is_vinyl(copy.filename) else ''})")
        if choice.edition != first:
            print(f"    this is another edition: {len(choice.edition.tracks)} songs instead of {len(first.tracks)}")
        if lacks := choice.lacks():
            print(f"    looking for the other {len(lacks)}")
            soulseek.run([wanted(choice.edition, track) for track in lacks], slskd=slskd)
        return True
    if not good:
        print(f"    nobody shares it complete and lossless ({len(found)} file(s) found)")
    return False


def download(groups: list[dict], library_db: Path) -> int:
    """`groups`: {"id", "title", "kind"} of each album."""
    slskd = soulseek.connect()
    missed = []
    for i, group in enumerate(groups, 1):
        print(f"[{i}/{len(groups)}] {group['title']}", flush=True)
        try:
            if download_album(slskd, group["id"], group["kind"] == "Live", library_db, slskd.transfers()):
                continue
        except SlskdError as exc:
            if exc.status in soulseek.HOPELESS:
                raise
            print(f"    {printable(str(exc))}")
        missed.append(group["title"])
    print(f"\nAsked for {len(groups) - len(missed)} of {len(groups)} album(s)."
          + (f" Not found: {', '.join(missed)}." if missed else ""))
    return 0


def run(artist: str, chosen: list[str], library: Path, library_db: Path, sources: list[Path]) -> int:
    """List the albums of `artist` (a name or a MusicBrainz ID), or download the chosen ones."""
    name = artist
    if not UUID.fullmatch(artist):
        found = find_artists(artist)
        exact = [one for one in found if one["exact"]]
        if len(exact) != 1:
            print("Which one? Use its ID:" if found else "MusicBrainz knows no such artist.")
            for one in found:
                print(f"  {one['id']}  {one['name']}  {', '.join(one['details'])}")
            return 1
        artist, name = exact[0]["id"], exact[0]["name"]
    else:
        name = _get(f"artist/{artist}")["name"]
    groups = albums_by(artist)
    have = marks(groups, name, library, library_db, sources)
    if chosen:
        if unknown := set(chosen) - {"albums", *(group["id"] for group in groups)}:
            raise ValueError(f"not an album of {name}: {', '.join(sorted(unknown))}")
        return download([group for group in groups if group["id"] in chosen
                         or "albums" in chosen and group["kind"] == "Albums" and group["id"] not in have], library_db)
    words = {"have": "in the library", "incomplete": "incomplete", "waiting": "in a source folder"}
    for kind in KINDS:
        if some := [group for group in groups if group["kind"] == kind]:
            print(f"\n{kind}")
            for group in some:
                print(f"  {group['id']}  {group['date'][:4] or '    '}  {group['title']}"
                      + (f"  ({words[have[group['id']]]})" if group["id"] in have else ""))
    return 0
