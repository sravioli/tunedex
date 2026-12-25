"""`groovedex album matches`: the MusicBrainz releases that fit some folders."""

from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from . import records
from .config import Failed, load_beets, make_config, need_source, source_of, user_setting
from .scan import audio_files, is_zip
from .unpack import Space

NEAR = 2  # Points. Only releases this close may change places: a fact of the folder is a hint, not a proof.
FACTS = ("barcode", "catalognum", "year", "country", "prefer_country", "prefer_original")  # The strongest first. The page has words for each.
OTHERS = ("Bandcamp", "Discogs")  # Asked only on request.
TEXTS, TEXT_FILES, TEXT_SIZE = {".txt", ".nfo", ".cue", ".log"}, 20, 64_000  # At most so many files of a folder, each of so many bytes.
YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
# A line of a text file that says it. Not "Rip date" or "Release date": often those of the copy.
SAYS_YEAR = re.compile(r"^[^\w\n]*(?:year|released|rem date)\b[^\w\n]*(.*)$", re.IGNORECASE | re.MULTILINE)
SAYS_COUNTRY = re.compile(r"^[^\w\n]*country\b[^\w\n]*(.*)$", re.IGNORECASE | re.MULTILINE)
# What folders call a country, beside its code. shortcut: the countries of most releases, add others when one is missed.
COUNTRIES = {
    "uk": "GB", "british": "GB", "england": "GB", "united kingdom": "GB", "usa": "US", "american": "US", "united states": "US", "eu": "XE", "europe": "XE",
    "european": "XE", "worldwide": "XW", "japan": "JP", "japanese": "JP", "germany": "DE", "german": "DE", "france": "FR", "french": "FR", "italy": "IT",
    "italian": "IT", "spain": "ES", "netherlands": "NL", "dutch": "NL", "sweden": "SE", "canada": "CA", "canadian": "CA", "australia": "AU", "australian": "AU",
    "brazil": "BR", "russia": "RU", "korea": "KR", "south korea": "KR",
}
BESIDE_COUNTRY = {"edition", "press", "pressing", "release", "import", "issue", "reissue", "remaster", "remastered", "cd", "lp", "vinyl", "web", "flac"}


def score(match) -> float:
    return round((1 - float(match.distance)) * 100, 1)


def reasons(distance) -> list[dict]:
    """What cost points, the most first. `share` is in points, as the score."""
    return [{"name": name, "share": share} for name, value in distance.items() if (share := round(value * 100, 1))]


def countries_in(text: str) -> set[str]:
    """The countries in "2003, UK edition, FLAC". Not in "Live in Japan": all words must fit."""
    found = set()
    for part in re.split(r"[,;/|&+]", text):
        name = " ".join(word for word in re.findall(r"[^\W\d_]+", part) if word.lower() not in BESIDE_COUNTRY)
        if code := COUNTRIES.get(name.lower()) or (name if re.fullmatch(r"[A-Z]{2}", name) else ""):
            found.add(code)
    return found


@dataclass
class Facts:
    """What the names of the folders and the text files in them say about the edition."""
    name: str = ""
    text: str = ""
    years: set[int] = field(init=False)
    countries: set[str] = field(init=False)

    def __post_init__(self) -> None:
        self.years = {int(year) for said in (self.name, *SAYS_YEAR.findall(self.text)) for year in YEAR.findall(said)}
        self.countries = {code for said in (*re.findall(r"[(\[{]([^()\[\]{}]*)[)\]}]", self.name), *SAYS_COUNTRY.findall(self.text)) for code in countries_in(said)}

    def has(self, number: str | None, shortest: int, zeros: str = "") -> bool:
        """Whether this number is there, however it is spaced. Not a short one, such as "CD1": that is there by chance."""
        key = re.sub(r"[\W_]", "", number or "").lower()
        if len(key) < (8 if key.isdigit() else shortest) or not any(sign.isdigit() for sign in key):
            return False
        pattern = rf"(?<![^\W_]){zeros}{'[ ._/-]?'.join(key)}(?![^\W_])"
        return any(re.search(pattern, text, re.IGNORECASE) for text in (self.name, self.text))


def small_texts(folder: Path) -> list[str]:
    """The text files of a folder. Not a link, a large one, one that is no text, or more than TEXT_FILES of them."""
    try:
        with os.scandir(folder) as entries:
            files = sorted(entry.path for entry in entries if Path(entry.name).suffix.lower() in TEXTS and entry.is_file(follow_symlinks=False))
    except OSError:
        return []
    found = []
    for path in files[:TEXT_FILES]:
        try:
            with open(path, "rb") as file:
                data = file.read(TEXT_SIZE + 1)
            if len(data) <= TEXT_SIZE:
                text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace")  # The logs of EAC are UTF-16.
                found.append("" if "\0" in text else text)
        except OSError:
            continue
    return found


def facts_of(folders: list[Path]) -> Facts:
    return Facts("\n".join(folder.name for folder in folders), "\n".join(text for folder in folders for text in small_texts(folder)))


def fits(info, facts: Facts, countries: list[str] = [], original: bool = False) -> dict[str, int]:  # noqa: B006
    """How well a release fits each of FACTS: 0 is not at all."""
    first = bool(info.year) and info.year == info.original_year
    return dict(zip(FACTS, (
        int(facts.has((info.barcode or "").lstrip("0"), 8, "(?:0[ ._/-]?)*")), int(facts.has(info.catalognum, 5)),
        (1 if first else 2) if info.year in facts.years else 0,  # "Album (1997) [2009 remaster]" is the one of 2009.
        int(info.country in facts.countries),
        len(countries) - countries.index(info.country) if info.country in countries else 0, int(original and first)), strict=True))


def order(found: list, facts: Facts, countries: list[str] = [], original: bool = False) -> list[tuple]:  # noqa: B006
    """The candidates, best first, with the facts that put each before others. Those within NEAR points of the best one are
    sorted by the facts, then those within NEAR points of the next one. The scores stay."""
    left, ordered = [(match, fits(match.info, facts, countries, original)) for match in found], []
    while left:
        size = sum(round(score(left[0][0]) - score(match), 1) <= NEAR for match, _ in left)
        near, left = sorted(left[:size], key=lambda one: [-value for value in one[1].values()]), left[size:]
        ordered += [(match, [name for name, value in mine.items() if any(value > other[name] for _, other in near[at:])]) for at, (match, mine) in enumerate(near)]
    return ordered


def source_name(info) -> str:
    """beetcamp writes itself in small letters."""
    return "Bandcamp" if info.data_source == "bandcamp" else info.data_source or "MusicBrainz"


def describe(match, hint: list[str] = []) -> dict:  # noqa: B006
    """One candidate: the release, and how the files map to its tracks."""
    info, source = match.info, source_name(match.info)
    return {
        "release": info.album_id if source == "MusicBrainz" else info.data_url, "source": source, "artist": info.artist, "album": info.album, "year": info.year or 0,
        "country": info.country or "",
        "details": [str(value) for value in (info.country, info.media, info.label, info.catalognum,
                                             info.albumdisambig) if value],
        "url": info.data_url or "", "score": score(match),
        "differs": match.distance.generic_penalty_keys, "total": len(info.tracks),
        "reasons": reasons(match.distance), "hint": hint,
        "song_reasons": [{"number": track.index or 0, "title": track.title, "reasons": why} for track, distance in match.distance.tracks.items() if (why := reasons(distance))],
        "tracks": [{"number": track.index or 0, "title": track.title, "file": item.title or Path(os.fsdecode(item.path)).name,
                    "seconds": round(item.length - track.length) if track.length and item.length else 0}
                   for item, track in sorted(match.mapping.items(), key=lambda pair: pair[1].index or 0)],
        "missing": [f"{track.index}. {track.title}" for track in match.extra_tracks],
        "extra": [item.title or Path(os.fsdecode(item.path)).name for item in match.extra_items],
    }


def read(folders: list[Path]) -> list:
    from beets.library import Item, ReadError
    items = []
    for path in sorted(path for folder in folders for path in audio_files(folder)):
        try:
            items.append(Item.from_path(os.fsencode(path)))
        except ReadError as exc:
            print(f"Cannot read {path}: {exc}", file=sys.stderr)
    if not items:
        raise ValueError("no readable audio in these folders")
    return items


def song_list(items: list) -> str:
    """The songs as the track parser of MusicBrainz reads them, as in the plugin `mbsubmit` of beets. It takes one disc at a time: an empty line is between them."""
    discs: dict[int, list[str]] = {}
    for item in sorted(items, key=lambda item: (item.disc or 0, item.track or 0, item.path)):
        minutes, seconds = divmod(round(item.length or 0), 60)
        title, artist = (" ".join(text.split()) for text in (item.title or Path(os.fsdecode(item.path)).stem, item.artist))
        discs.setdefault(item.disc or 0, []).append(f"{item.track or 0}. {title}{artist and f' - {artist}'} ({f'{minutes}:{seconds:02}' if item.length else '?:??'})")
    return "\n\n".join("\n".join(lines) for lines in discs.values())


def find(items: list, folders: list[Path], library: Path, artist: str = "", album: str = "", release: str = "") -> list[dict]:
    from beets.autotag import tag_album
    from beets.importer.tasks import ImportTask

    source = ImportTask(None, [os.fsencode(folder) for folder in folders], items).source
    proposal = tag_album(source, search_artist=artist or source.artist, search_name=album or source.name,
                         search_ids=[release] if release else [])
    # The folders of the library have the names that groovedex gave them: they say nothing about the edition.
    facts = facts_of([folder for folder in folders if not folder.is_relative_to(library)])
    countries = [COUNTRIES.get(code.lower(), code) for code in user_setting("prefer_country").split(",")]
    # A page of Bandcamp under another name: `import --release` would not know its link.
    candidates = [match for match in proposal.candidates if source_name(match.info) not in OTHERS or source_of(match.info.data_url or "")[0]]
    return [describe(match, hint) for match, hint in order(candidates, facts, countries, user_setting("prefer_original") == "yes")]


class Errors(logging.Handler):
    """What beets only writes in its log: that a service did not answer."""

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.said: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.said.append(record.getMessage())


def run(library: Path, library_db: Path, folders: list[Path], artist: str, album: str, release: str, only_songs: bool = False, also: Iterable[str] = ()) -> int:
    """beets keeps its settings and plugins in globals: only once in a process."""
    sources = sorted({*also, source_of(release)[0]} - {""})
    for name in sources:
        need_source(name)
    with Space(library_db) as space:
        folders = [one for folder in folders for one in (space.add(folder) if is_zip(folder) else [folder])]
        return _run(library, library_db, folders, artist, album, release, only_songs, sources)


def _run(library: Path, library_db: Path, folders: list[Path], artist: str, album: str, release: str, only_songs: bool, sources: list[str]) -> int:
    items = read(folders)
    records.data(song_list=(songs := song_list(items)))
    if only_songs:
        print(songs)
        return 0
    load_beets(make_config(library, library_db, preview=True, sources=sources))
    logging.getLogger("beets").addHandler(errors := Errors())
    found = find(items, folders, library, artist, album, release)
    unanswered = [name for name in ("MusicBrainz", *OTHERS) if any(name in line for line in errors.said)]
    if errors.said:
        print("\n".join(dict.fromkeys(errors.said)), file=sys.stderr)
    if not found and errors.said:  # A failed request is not "no such release".
        raise Failed(f"{' and '.join(unanswered) or 'MusicBrainz'} did not answer (it may be busy). Try again in a minute")
    records.data(matches=found, unanswered=unanswered)
    for match in found:
        print(f"{match['score']:5.1f}%  {'' if match['source'] == 'MusicBrainz' else match['source'] + ': '}{match['artist']} - {match['album']} ({', '.join([str(match['year'] or '?'), *match['details']])}), "
              f"{match['total']} tracks\n        {match['release']}")
        for name, words in (("points lost", [f"{reason['name']} {reason['share']}" for reason in match["reasons"]]), ("higher in the list for", match["hint"])):
            if words:
                print(f"        {name}: {', '.join(words).replace('_', ' ')}")
        for name, titles in (("lacks", match["missing"]), ("not on it", match["extra"])):
            if titles:
                print(f"        {name}: {', '.join(titles)}")
    print(f"\n{len(found)} release(s). Import as one of them: groovedex import FOLDER --release ID" if found else "No release fits.")
    return 0
