"""`groovedex new` and `groovedex discover`: what the artists of the library have brought out, and artists that fit them.

The new releases come from MusicBrainz, once a day. The similar artists come from ListenBrainz, only if the person asks.
"""

from __future__ import annotations

import fcntl
import json
import re
import sys
import time
import urllib.parse
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from importlib.metadata import version
from math import log2, sqrt
from pathlib import Path
from typing import NamedTuple

import requests
from beets.library import Library
from requests.exceptions import ConnectionError as NoConnection
from requests.exceptions import HTTPError, JSONDecodeError, RequestException, Timeout

from . import discography, notify, records
from .config import Failed, write_whole
from .playlist import Wanted, title_key
from .text import norm_match

VARIOUS = "89ad4ac3-39f7-470e-963a-56509c546377"  # MusicBrainz' "Various Artists".
NEW_DAYS = 90  # A release is new for so long.
TOGETHER = 25  # Artists in one request to MusicBrainz.
DAY = 24 * 60 * 60
AGAIN = 60 * 60  # Seconds until a look that failed is repeated.
SIMILAR = "https://labs.api.listenbrainz.org/similar-artists/json"
ALGORITHM = "session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30"
LISTENERS = "https://api.listenbrainz.org/1/popularity/artist"
PLAYLISTS = "https://api.listenbrainz.org/1/user/{}/playlists/createdfor"
PLAYLIST = "https://api.listenbrainz.org/1/playlist/{}"
MOST = 50  # Artists to ask ListenBrainz about: one request takes about a second.
PLACES = 20  # Suggestions.
PATIENCE = 20  # Seconds.
PAUSE = 1  # Second from one request to the next: the rule of ListenBrainz.


class Artist(NamedTuple):
    name: str
    albums: int
    plays: int = 0  # Of the songs on these albums.


def artists(library: Path, library_db: Path) -> dict[str, Artist]:
    """The artists with an album in the library, by their MusicBrainz ID."""
    found: dict[str, Artist] = {}
    if not library_db.exists():
        return found
    known = Library(str(library_db), directory=str(library))
    with known.transaction() as tx:
        plays = dict(tx.query("SELECT album_id, SUM(value) FROM items JOIN item_attributes ON entity_id = items.id WHERE key = 'plays' GROUP BY album_id"))
    for album in known.albums():
        ids = [one for one in album.mb_albumartistids or [album.mb_albumartistid] if one and one != VARIOUS]
        names = album.albumartists if len(album.albumartists or []) == len(ids) else [album.albumartist] * len(ids)
        for one, name in zip(ids, names, strict=True):
            before = found.get(one, Artist(name, 0))
            found[one] = Artist(name, before.albums + 1, before.plays + int(plays.get(album.id) or 0))
    return found


# ---- What is kept for a library

def known_path(library_db: Path) -> Path:
    """{"last": time of the last whole look, "tried": of the last one, "releases": {ID: ...}, "hidden": {ID: {"kind", "name"}}}"""
    return library_db.with_suffix(".discover.json")


def read(library_db: Path) -> dict:
    path = known_path(library_db)
    return {"releases": {}, "hidden": {}} | (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {})


@contextmanager
def changing(library_db: Path):
    """What is kept, to change it. The page, the timer and a terminal may do so at once."""
    path = known_path(library_db)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        known = read(library_db)
        yield known
        write_whole(path, json.dumps(known, ensure_ascii=False))


def hidden(library_db: Path, kind: str) -> list[dict]:
    """The releases or artists (`kind`: "release", "artist") that the person does not want to see, or the artists saved for later ("saved").
    One mark for an ID: who is saved is not hidden."""
    return sorted(({"id": one} | what for one, what in read(library_db)["hidden"].items() if what["kind"] == kind), key=lambda one: one["name"].casefold())


def hide(library_db: Path, kind: str, ids: list[str], wanted: bool, names: dict[str, str] | None = None) -> list[str]:
    """Hide them, or show them again. `names`: those that can be hidden. Returns the IDs that changed."""
    with changing(library_db) as known:
        before = {one for one, what in known["hidden"].items() if what["kind"] == kind}
        if unknown := [one for one in ids if one not in before and not (wanted and one in (names or {}))]:
            raise ValueError(f"{'not in the list' if wanted else 'not saved' if kind == 'saved' else 'not hidden'}: {', '.join(unknown)}")
        changed = [one for one in dict.fromkeys(ids) if (one in before) != wanted]
        for one in changed:
            if wanted:
                known["hidden"][one] = {"kind": kind, "name": names[one]}
            else:
                del known["hidden"][one]
    return changed


# ---- New releases

def due(library_db: Path) -> bool:
    """Whether it is time to look by itself: once a day, or an hour after a look that was not whole."""
    known, now = read(library_db), time.time()
    return now - known.get("last", 0) >= DAY and now - known.get("tried", 0) >= AGAIN


def first_day() -> str:
    return (date.today() - timedelta(days=NEW_DAYS)).isoformat()


def announced(day: str) -> bool:
    return day > date.today().isoformat()[:len(day)]


def _brought_out(ids: list[str]) -> list[dict]:
    """The new release groups of these artists. Dates compare as text: "2026-12" is before "2026-12-05"."""
    query = f"arid:({' OR '.join(ids)}) AND status:official AND primarytype:(album OR ep OR single) AND firstreleasedate:[{first_day()} TO *]"
    found: list[dict] = []
    while True:
        answer = discography.ask_now("release-group", query=query, limit=100, offset=len(found))
        found += answer["release_groups"]
        if not answer["release_groups"] or len(found) >= answer["count"]:
            # Only a year: nobody knows whether it is new.
            return [group for group in found if discography.kind_of(group) in ("Albums", "EPs", "Singles")
                    and len(day := group.get("first_release_date") or "") >= 7 and day >= first_day()]


def look(library: Path, library_db: Path, sources: list[Path]) -> tuple[list[dict], list[str]]:
    """Ask MusicBrainz for new releases of all artists of the library, and keep them.
    Returns those that came out since the last look, and the artists that got no answer."""
    mine = artists(library, library_db)
    ids, failed = sorted(mine), []
    answered: set[str] = set()
    there: set[str] = set()
    for start in range(0, len(ids), TOGETHER):
        some = ids[start:start + TOGETHER]
        try:
            groups = _brought_out(some)
        except (RequestException, KeyError) as exc:
            if isinstance(exc, (NoConnection, Timeout)):  # beets has tried for half a minute: the others would wait as long.
                failed += ids[start:]
                break
            failed += some
            continue
        answered.update(some)
        there.update(group["id"] for group in groups)
        with changing(library_db) as known:  # Now, so that a stop loses nothing.
            for group in groups:
                credit = group["artist_credit"]
                before = known["releases"].get(group["id"])
                known["releases"][group["id"]] = {
                    "title": group["title"], "kind": discography.kind_of(group), "date": group["first_release_date"],
                    "artist": "".join(one["name"] + (one.get("joinphrase") or "") for one in credit),
                    "artist_ids": [one["artist"]["id"] for one in credit if one["artist"]["id"] in mine], "told": bool(before and before["told"])}
                if not before:  # The saved list of the artist's albums does not have it.
                    for one in known["releases"][group["id"]]["artist_ids"]:
                        discography.outdate(one)
    new = set()
    with changing(library_db) as known:
        for one, release in list(known["releases"].items()):
            corrected = set(release["artist_ids"]) <= answered and one not in there
            release["artist_ids"] = [artist for artist in release["artist_ids"] if artist in mine]
            if corrected or not release["artist_ids"] or release["date"] < first_day():
                del known["releases"][one]
            elif not release["told"] and not announced(release["date"]):
                release["told"] = True
                new.add(one)
        if "last" not in known:  # Until now all of it was new.
            new.clear()
        known["tried"] = time.time()
        if ids and not failed:
            known["last"] = known["tried"]
    return [release for release in releases(library, library_db, sources) if release["id"] in new] if new else [], [mine[one].name for one in failed]


def releases(library: Path, library_db: Path, sources: list[Path]) -> list[dict]:
    """The new releases that the library lacks, as the last look found them: newest first, then the announced ones, soonest first."""
    known = read(library_db)
    by_artist: dict[str, list[dict]] = {}
    for one, release in known["releases"].items():
        if one not in known["hidden"] and release["date"] >= first_day():
            by_artist.setdefault(release["artist"], []).append(
                {"id": one, "title": release["title"], "kind": release["kind"], "date": release["date"], "artist": release["artist"],
                 "artist_id": release["artist_ids"][0], "announced": announced(release["date"])})
    if not by_artist:
        return []
    have = discography.owned(library, library_db, sources)
    names = {one: artist.name for one, artist in artists(library, library_db).items()}
    songs: dict[str, set[str]] = {}
    for album in have.albums:
        songs.setdefault(album.key[0], set()).update(title_key(track.title) for track in album.tracks)

    def on_an_album(release: dict) -> bool:
        """A single with songs that the library has. A single with two sides is named "One / Other"."""
        mine = set().union(*(songs.get(norm_match(name), ()) for name in (release["artist"], *(names.get(one, "") for one in known["releases"][release["id"]]["artist_ids"]))))
        return release["kind"] == "Singles" and all(title_key(side) in mine for side in release["title"].split(" / "))
    found = []
    for artist, some in by_artist.items():
        some = sorted((release for release in some if not on_an_album(release)), key=lambda release: discography.KINDS.index(release["kind"]))  # For `marks`.
        marks = discography.marks(some, artist, have)
        found += [release | {"mark": marks.get(release["id"], "")} for release in some if marks.get(release["id"]) not in ("have", "waiting")]
    found.sort(key=lambda release: (release["artist"].casefold(), release["title"]))
    out = sorted((release for release in found if not release["announced"]), key=lambda release: release["date"], reverse=True)
    return out + sorted((release for release in found if release["announced"]), key=lambda release: release["date"])


def release_names(library_db: Path) -> dict[str, str]:
    return {one: f"{release['title']} by {release['artist']}" for one, release in read(library_db)["releases"].items()}


def daily(library: Path, library_db: Path, sources: list[Path]) -> None:
    """The look of the automatic import. The import goes on, whatever happens here."""
    if due(library_db):
        try:
            new, failed = look(library, library_db, sources)
            notify.send(notify.news(new))
            if failed:
                print(f"MusicBrainz did not say what is new from {len(failed)} artist(s).", file=sys.stderr)
        except Exception as exc:
            print(f"Cannot look for new releases: {type(exc).__name__}: {exc}", file=sys.stderr)


def new(library: Path, library_db: Path, sources: list[Path], tell: bool = False) -> int:
    fresh, failed = look(library, library_db, sources)
    if tell:
        notify.send(notify.news(fresh))
    found = releases(library, library_db, sources)
    records.data(releases=found)
    for release in found:
        note = "  (announced)" if release["announced"] else "  (incomplete in the library)" if release["mark"] else ""
        print(f"  {release['id']}  {release['date']:10}  {release['artist']} - {release['title']}{ {'EPs': ' (EP)', 'Singles': ' (single)'}.get(release['kind'], '')}{note}")
    if not found:
        print(f"Your artists brought out nothing in the last {NEW_DAYS} days that you lack.")
    else:
        print("\nDownload one: groovedex discography ARTIST --download ID. Take one off the list: groovedex new --hide ID")
    return _incomplete("MusicBrainz", failed, "For these the list is that of an earlier look.")


# ---- Artists that fit

_last = 0.0


def _listenbrainz(method: str, address: str, **more):
    global _last
    time.sleep(max(0, _last + PAUSE - time.monotonic()))
    _last = time.monotonic()
    return _answer(method, address, **more)


def _answer(method: str, address: str, **more):
    response = requests.request(method, address, headers={"User-Agent": f"groovedex/{version('groovedex')}"}, timeout=PATIENCE, **more)
    response.raise_for_status()
    return response.json()


def of_user(address: str, user: str, params: dict):
    """What is public about this name. ListenBrainz gets the name and nothing else, so there is no token."""
    try:
        return _listenbrainz("GET", address, params=params)
    except HTTPError as exc:
        if getattr(exc.response, "status_code", 0) == 404:
            raise Failed(f"ListenBrainz does not know the name {user}") from exc
        raise


@contextmanager
def answers():
    """Say what went wrong with an answer of ListenBrainz."""
    try:
        yield
    except Failed:  # A ValueError too.
        raise
    except JSONDecodeError as exc:
        raise Failed("ListenBrainz answered with a web page, probably to check for a browser. Try again later") from exc
    except (NoConnection, Timeout) as exc:
        raise Failed("ListenBrainz did not answer. Is this computer online?") from exc
    except (RequestException, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        raise Failed(f"ListenBrainz did not answer as it should: {exc}") from exc


def _similar(artist: str) -> list[dict]:
    """The artists that people hear together with this one, with how many people hear each (None: nobody knows)."""
    rows = _listenbrainz("GET", SIMILAR, params={"artist_mbids": artist, "algorithm": ALGORITHM})
    ids = [row["artist_mbid"] for row in rows]
    counts = _listenbrainz("POST", LISTENERS, json={"artist_mbids": ids}) if ids else []
    listeners = {row["artist_mbid"]: int(row["total_user_count"]) for row in counts if row["total_user_count"]}
    return [{"id": row["artist_mbid"], "name": row["name"], "about": row.get("comment") or "", "score": float(row["score"]),
             "listeners": listeners.get(row["artist_mbid"])} for row in rows]


def similar(mine: dict[str, Artist]) -> dict[str, list[dict]]:
    """The saved answers about these artists, old ones too."""
    return {one: known[0] for one in mine if (known := discography.saved(f"similar {one}"))}


def ask(library: Path, library_db: Path) -> list[str]:
    """Ask ListenBrainz for what is not saved, or too old. It gets IDs of artists and nothing else. Returns the names without an answer."""
    mine, failed, gone = artists(library, library_db), [], False
    for one in sorted(mine, key=lambda one: (-mine[one].plays, -mine[one].albums, one))[:MOST]:
        known = discography.saved(f"similar {one}")
        if known and not known[1]:
            continue
        if not gone:
            try:
                discography.save(f"similar {one}", _similar(one))
                continue
            except (RequestException, ValueError, KeyError, TypeError, AttributeError) as exc:  # Or an answer that is not what it was.
                gone = isinstance(exc, (NoConnection, Timeout))  # The others would wait as long.
        failed.append(mine[one].name)
    return failed


def rank(mine: dict[str, Artist], answers: dict[str, list[dict]], hidden: set[str]) -> list[tuple[str, list[str]]]:
    """The IDs that fit best, each with the artists of the library that led to it.

    Those take turns, the most played ones first: the sum of all likenesses gives the most famous bands to everybody."""
    fits: dict[str, dict[str, float]] = {}
    for own, rows in answers.items():
        likes = {row["id"]: row["score"] / sqrt(row["listeners"]) for row in rows
                 # Unknown, or a guest on their songs: a fifth of the listeners is too many. Then "Miles Davis Quintet".
                 if row["id"] not in mine and row["id"] not in hidden and 0 < row["score"] < 0.2 * (row["listeners"] or 0)
                 and f" {mine[own].name} ".casefold() not in f" {row['name']} ".casefold()}
        fits[own] = {one: like / max(likes.values()) for one, like in likes.items()}
    weight = {own: log2(1 + mine[own].albums + mine[own].plays) for own in fits}
    picks: dict[str, list[str]] = {}
    while len(picks) < PLACES and (left := [(-weight[own] * fit, one, own) for own, fit_of in fits.items() for one, fit in fit_of.items() if one not in picks]):
        _, one, own = min(left)
        weight[own] /= 2
        others = sorted((other for other in fits if other != own and fits[other].get(one, 0) >= 0.5), key=lambda other: (-fits[other][one], other))
        picks[one] = [own, *others[:2]]
    return list(picks.items())


def suggestions(library: Path, library_db: Path) -> list[dict]:
    """Artists that fit those of the library, from the saved answers."""
    mine = artists(library, library_db)
    answers = similar(mine)
    about = {row["id"]: row for rows in answers.values() for row in rows}
    return [{"id": one, "name": about[one]["name"], "about": about[one]["about"], "because": [mine[own].name for own in because]}
            for one, because in rank(mine, answers, {one["id"] for kind in ("artist", "saved") for one in hidden(library_db, kind)})]


def artist_names(library: Path, library_db: Path) -> dict[str, str]:
    """All artists that an answer about the library names."""
    return {row["id"]: row["name"] for rows in similar(artists(library, library_db)).values() for row in rows}


def listen(artist: str) -> list[dict]:
    """Previews of the artist's most played songs. Only by the link of MusicBrainz: a search by name would play a namesake."""
    links = [found[1] for link in discography.links(artist) if not link.get("ended")
             and (found := re.fullmatch(r"https?://www\.deezer\.com/(?:\w\w/)?artist/(\d+)", link["url"]["resource"]))]
    if not links:
        return []
    try:  # Not saved: the addresses work only for some minutes.
        answer = _answer("GET", f"https://api.deezer.com/artist/{links[0]}/top", params={"limit": 10})
    except RequestException as exc:
        raise Failed("Deezer did not answer. Try again in a minute.") from exc
    if (error := answer.get("error")) and error.get("code") != 800:  # 800: it has no such artist any more.
        raise Failed(f"Deezer: {error.get('message') or 'it refused the request'}")
    found = []
    for song in answer.get("data") or []:
        address = urllib.parse.urlsplit(song.get("preview") or "")
        if str(song["artist"]["id"]) == links[0] and address.scheme == "https" and (address.hostname or "").endswith(".dzcdn.net"):
            found.append({"title": song["title"], "url": song["preview"]})
    return found[:5]


def discover(library: Path, library_db: Path) -> int:
    mine = artists(library, library_db)
    failed = ask(library, library_db)
    found = suggestions(library, library_db)
    if failed and not similar(mine):
        raise Failed("ListenBrainz did not answer. Try again later.")
    records.data(artists=found)
    for artist in found:
        about = f" ({artist['about']})" if artist["about"] else ""
        print(f"  {artist['id']}  {artist['name']}{about}\n      because you have {' and '.join(artist['because'])}")
    if not mine:
        print("No artist of the library has a MusicBrainz ID yet. Import an album first.")
    elif not found:
        print("ListenBrainz knows no other artist that fits.")
    else:
        print("\nSee the albums of one: groovedex discography NAME. Save one for later: groovedex discover --save ID. Never suggest one again: groovedex discover --hide ID")
    return _incomplete("ListenBrainz", failed, "Saved answers count for these.")


def _incomplete(service: str, failed: list[str], instead: str) -> int:
    if not failed:
        return 0
    text = f"{service} did not answer about {', '.join(failed[:5])}{f' and {len(failed) - 5} more' if len(failed) > 5 else ''}."
    print(f"\n{text} {instead}", file=sys.stderr)
    records.problem("service", text=text)
    return 1


# ---- What both commands do

def mark(library_db: Path, kind: str, ids: list[str], wanted: bool, names: dict[str, str] | None = None) -> int:
    """`--hide` and `--show`, `--save` and `--unsave`."""
    done, back = ("Saved", "Not saved any more") if kind == "saved" else ("Hidden", "On the list again")
    changed = hide(library_db, kind, ids, wanted, names)
    records.data(changed=changed)
    print("\n".join(f"{done if wanted else back}: {one}" for one in changed) or "Nothing to change.")
    return 0


def show_hidden(library_db: Path, kind: str) -> int:
    """`--hidden` and `--saved`."""
    word = "saved" if kind == "saved" else "hidden"
    found = hidden(library_db, kind)
    records.data(**{word: found})
    print("\n".join(f"  {one['id']}  {one['name']}" for one in found) or f"Nothing is {word}.")
    return 0


# ---- Playlists that ListenBrainz makes for a person

def _more(one: dict, what: str) -> dict:
    """What ListenBrainz adds to the format of a playlist or a track."""
    return one.get("extension", {}).get(f"https://musicbrainz.org/doc/jspf#{what}", {}).get("additional_metadata") or {}


def _runs(until: str | None) -> bool:
    """Whether this time is not past. The daily and weekly playlists have one, in UTC; those of a year have none."""
    end = datetime.fromisoformat(until) if until else None
    return bool(end) and (end if end.tzinfo else end.replace(tzinfo=timezone.utc)) > datetime.now(timezone.utc)


def _song(track: dict) -> Wanted:
    known = track["identifier"]
    recording = discography.check_id((known if isinstance(known, str) else known[0]).rpartition("/")[2])
    # The separate names: a song may be tagged with the first one only.
    artists = [one["artist_credit_name"] for one in _more(track, "track").get("artists") or []] or [track.get("creator") or ""]
    return Wanted(track.get("title") or "", artists, track.get("album") or "", track["duration"] / 1000 if track.get("duration") else None, "",
                  link=f"https://musicbrainz.org/recording/{recording}", recording=recording)


def recommended(user: str) -> dict[str, list[Wanted]]:
    """The present daily and weekly playlists that ListenBrainz made for this name, by their kind. It gets the name and nothing else:
    these playlists are public, so there is no token."""
    with answers():
        answer = of_user(PLAYLISTS.format(urllib.parse.quote(user, safe="")), user, {"count": 100})
        newest = {}
        for one in sorted((row["playlist"] for row in answer["playlists"]), key=lambda one: one["date"]):
            about = _more(one, "playlist")
            # It becomes the name of a file. The title has the week in it: a new file each week.
            kind = " ".join(re.findall("[a-z0-9]+", ((about.get("algorithm_metadata") or {}).get("source_patch") or "").lower())).title()
            if kind and _runs(about.get("expires_at")):
                newest[kind] = discography.check_id(one["identifier"].rpartition("/")[2])
        return {kind: [_song(track) for track in _listenbrainz("GET", PLAYLIST.format(one))["playlist"]["track"]] for kind, one in newest.items()}
