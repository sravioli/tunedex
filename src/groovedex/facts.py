"""What groovedex knows about albums and songs: the `search`, `stats` and `album info` commands, and the same for the page. Changes nothing."""

from __future__ import annotations

import csv
import io
import os
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path

from beets.library import Album, Item, Library
from mediafile import MediaFile, UnreadableFileError

from beetsplug.more_tags import MEDIA

from . import playlist, query, records
from .albums import album_in
from .config import Failed, organizer_data_dir, write_whole
from .dedupe import quality_of
from .fields import extras, open_library
from .importer import lock_library

CREDITS = ("composers", "lyricists", "arrangers", "performers", "conductors", "producers", "engineers", "mixers", "djmixers", "remixers")
PERFORMER = re.compile(r"(.+?) \((.+)\)")  # "Abe Cunningham (drums (drum set))", as more_tags writes it.
# Name: the field, what its ID looks like, and the address. An ID comes from a tag, so another form gives no link.
LINKS = {
    "MusicBrainz": ("mb_albumid", r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", "https://musicbrainz.org/release/{}"),
    "Discogs": ("discogs_album_id", r"[0-9]{1,18}", "https://www.discogs.com/release/{}"),
    "Bandcamp": ("bandcamp_album_id", r"https?://([a-z0-9-]+\.bandcamp\.com/album/[A-Za-z0-9_-]+)/?", "https://{}"),
    "Spotify": ("spotify_album_id", r"[0-9A-Za-z]{22}", "https://open.spotify.com/album/{}"),
    "Deezer": ("deezer_album_id", r"[0-9]{1,18}", "https://www.deezer.com/album/{}"),
    "Tidal": ("tidal_album_id", r"[0-9]{1,18}", "https://tidal.com/album/{}"),
}


def first(items: Iterable[Item], field: str):
    """The value of the first song that has one."""
    return next((value for item in items if (value := item.get(field))), None)


def credits(items: list[Item]) -> list[dict]:
    """Who did what: by field, each name with what they played and the titles of their songs. No titles: all songs."""
    found = []
    for field in CREDITS:
        songs = defaultdict(list)
        for item in items:
            for name in dict.fromkeys(item.get(field) or ()):
                songs[name].append(item.title)
        people = []
        for name, titles in songs.items():
            parts = PERFORMER.fullmatch(name) if field == "performers" else None
            people.append({"name": parts[1] if parts else name, "what": parts[2] if parts else "", "songs": titles if len(titles) < len(items) else []})
        if people:
            found.append({"field": field, "people": people})
    return found


def links(items: list[Item]) -> list[dict]:
    """The pages of the album at the services whose ID is known."""
    found = []
    for name, (field, form, address) in LINKS.items():
        if match := re.fullmatch(form, str(first(items, field) or "")):
            found.append({"name": name, "url": address.format(match[match.lastindex or 0])})
    return found


def about(album: Album, items: list[Item]) -> dict:
    """Each only if it is known."""
    date = [first(items, f"original_{part}") for part in ("year", "month", "day")]
    known = {
        "original": "-".join(f"{part:02}" for part in date[:date.index(None) if None in date else 3]),
        "barcode": first(items, "barcode"),
        "discs": [{"disc": disc, "title": title} for disc, title in sorted({item.disc or 1: item.disctitle for item in items if item.disctitle}.items())],
        "artist_country": first(items, "artist_country"),
        "sources": sorted({path if path.lower().endswith(".zip") else os.path.dirname(path) for item in items if item.get("source_path") and (path := os.fsdecode(item.source_path))}),
        "art_source": album.get("art_source"),
        "extras": extras(album),
    }
    return {name: value for name, value in known.items() if value}


def versions(library: Library, items: list[Item]) -> dict[int, list[dict]]:
    """By song: the other recordings of the same work in the library."""
    works = {item.mb_workid for item in items if item.mb_workid}
    with library.transaction() as database:
        rows = list(database.query("SELECT id, album_id, title, artist, album, mb_workid, mb_trackid FROM items "
                                   f"WHERE mb_workid IN ({', '.join('?' * len(works))}) ORDER BY album, disc, track", tuple(works)))
    return {item.id: [{"id": row["id"], "album_id": row["album_id"], "title": row["title"], "artist": row["artist"], "album": row["album"]} for row in rows
                      if row["mb_workid"] == item.mb_workid and row["id"] != item.id and (row["mb_trackid"] or row["id"]) != item.mb_trackid] for item in items}


def shown(name: str, value) -> str:
    """A value as text: beets rounds some of them when it writes them to a file."""
    if not value:
        return ""
    return "; ".join(value) if isinstance(value, list) else Item._type(name).format(Item._type(name).normalize(value)).strip()


def tags(item: Item) -> list[dict]:
    """Each tag as the file has it and as the database has it. `file` is None if the file cannot be read."""
    try:
        file = MediaFile(item.filepath)
    except (OSError, UnreadableFileError):
        file = None
    found = []
    for name in sorted({*MediaFile.fields()} & {*Item._fields} | {*MEDIA}):
        here = shown(name, item.get(name))
        there = None if file is None else shown(name, MEDIA[name].__get__(file) if name in MEDIA else getattr(file, name))
        if here or there:
            found.append({"name": name, "file": there, "database": here, "differs": there is not None and there != here})
    return found


def info(library: Library, album: Album) -> dict:
    """All that is known about an album and its songs."""
    items = sorted(album.items(), key=lambda item: (item.disc or 1, item.track or 0))
    others = versions(library, items)
    return {
        "album": {"id": album.id, "artist": album.albumartist, "album": album.album, "folder": str(items[0].filepath.parent) if items else "",
                  "credits": credits(items), "links": links(items)} | about(album, items),
        "songs": [{"id": item.id, "disc": item.disc or 1, "number": item.track or 0, "title": item.title, "path": str(item.filepath),
                   "tags": tags(item), "versions": others[item.id]} for item in items]}


def stats(items: list[Item]) -> dict:
    """Songs, seconds and bytes, and how many albums there are of each kind; "" stands for unknown."""
    size, albums = 0, defaultdict(list)
    for item in items:
        with suppress(OSError):  # The file is gone: `check` says so.
            size += item.filepath.stat().st_size
        albums[item.album_id].append(item)
    kinds = {
        "decade": lambda songs: f"{year // 10}0s" if (year := first(songs, "original_year") or first(songs, "year")) else "",
        "format": lambda songs: Counter(item.format for item in songs).most_common(1)[0][0],
        "genre": lambda songs: (first(songs, "genres") or [""])[0],  # The first one, as the groups of the page.
        "broad genre": lambda songs: query.broad((first(songs, "genres") or [""])[0]),
        "country": lambda songs: first(songs, "artist_country") or "",
    }
    by = {kind: Counter(map(of, albums.values())) for kind, of in kinds.items()}
    return {"songs": len(items), "seconds": round(sum(item.length or 0 for item in items)), "bytes": size,
            "by": {kind: dict(sorted(counts.items(), key=lambda one: one[0] if kind == "decade" else (-one[1], one[0]))) for kind, counts in by.items()}}


def album_rows(library: Library, items: list[Item]) -> list[dict]:
    """The albums of these songs, in their order."""
    kinds, albums = defaultdict(list), {}
    with library.transaction() as database:
        for row in database.query("SELECT album_id, bitdepth, samplerate, format FROM items"):
            kinds[row["album_id"]].append((row["bitdepth"] or 0, row["samplerate"] or 0, row["format"] or ""))
    for item in items:
        albums.setdefault(item.album_id, item)
    return [{"id": number, "artist": item.albumartist, "album": item.album, "year": item.original_year or item.year or 0, "tracks": len(kinds[number]),
             "quality": quality_of(kinds[number]), "genres": list(item.genres or []), "folder": str(item.filepath.parent)} for number, item in albums.items()]


def table(rows: list[dict]) -> str:
    """The rows as CSV."""
    output = io.StringIO()
    writer = csv.DictWriter(output, rows[0] if rows else [])
    writer.writeheader()
    writer.writerows({name: "; ".join(value) if isinstance(value, list) else value for name, value in row.items()} for row in rows)
    return output.getvalue()


def search(root: Path, library_db: Path, text: str, only_albums: bool, output: Path | None, save: str | None = None) -> int:
    """List the songs that fit, or their albums, and write the list to `output`."""
    library = open_library(root, library_db)
    items = query.songs(library, text)
    if only_albums:
        rows = album_rows(library, items)
        records.data(albums=rows)
    else:
        rows = [{"id": item.id, "artist": item.artist, "album": item.album, "title": item.title, "seconds": round(item.length or 0), "path": str(item.filepath)} for item in items]
        records.data(songs=rows)
    for row in rows:
        print(f"{row['artist']} - {row['album']}" + (f" ({row['year'] or 'unknown year'}), {row['quality']}" if only_albums else f" - {row['title']}"))
    print(f"\n{len(rows)} {'album' if only_albums else 'song'}(s) fit." if rows else "Nothing fits.")
    if output:
        try:
            write_whole(output, table(rows))
        except OSError as exc:
            raise Failed(f"cannot write {output}: {exc}") from exc
        records.data(file=str(output))
        print(f"The list: {output}")
    if save is not None:
        with lock_library(root, library_db, organizer_data_dir()):
            path = playlist.save_rule(root, library_db, save, text)
        records.data(file=str(path))
        print(f"The playlist: {path}\nIt follows this search from now on. Deleting the file ends that.")
    return 0


def show_stats(root: Path, library_db: Path, text: str) -> int:
    found = stats(query.songs(open_library(root, library_db), text))
    records.data(**found)
    print(f"{found['songs']} song(s), {found['seconds'] / 3600:.1f} hours, {found['bytes'] / 1e9:.1f} GB")
    for kind, counts in found["by"].items():
        print(f"\nAlbums by {kind}:")
        for name, count in counts.items():
            print(f"  {count:5}  {name or 'unknown'}")
    return 0


def show_album(root: Path, library_db: Path, folder: Path) -> int:
    library = open_library(root, library_db)
    found = info(library, album_in(library, folder))
    records.data(**found)
    album = found["album"]
    print(f"{album['artist']} - {album['album']}")
    for name, label in (("original", "First released"), ("barcode", "Barcode"), ("artist_country", "Country of the artist"), ("art_source", "Cover from")):
        if name in album:
            print(f"{label}: {album[name]}")
    for disc in album.get("discs", ()):
        print(f"Disc {disc['disc']}: {disc['title']}")
    for source in album.get("sources", ()):
        print(f"Imported from: {source}")
    for name in album.get("extras", ()):
        print(f"Came along: {name}")
    for link in album["links"]:
        print(f"{link['name']}: {link['url']}")
    for credit in album["credits"]:
        print(f"\n{credit['field']}:")
        for one in credit["people"]:
            print(f"  {one['name']}" + (f" ({one['what']})" if one["what"] else "") + (f": {', '.join(one['songs'])}" if one["songs"] else ""))
    for song in found["songs"]:
        print(f"\n{song['disc']}-{song['number']:02} {song['title']}")
        for other in song["versions"]:
            print(f"  Also in the library: {other['artist']} - {other['album']} - {other['title']}")
        for tag in song["tags"]:
            there = "the file cannot be read" if tag["file"] is None else tag["file"] or "nothing"
            print(f"  {tag['name']}: {tag['database'] or 'nothing'}" + (f"  (in the file: {there})" if tag["differs"] else ""))
        if any(tag["file"] is None for tag in song["tags"]):
            print("  The file cannot be read: these are the values of the database.")
    return 0
