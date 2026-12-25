"""`groovedex album edit` and `mark`: what a person says about songs, which nothing but the person takes back.

A change by hand is an ordinary tag. The field `edited` of the song also holds it, with the value before it, so that it can
be set again after new tags from MusicBrainz, a rematch or a better copy."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from beets.library import Album, Item, Library, ReadError
from beets.library.exceptions import FileOperationError

from . import follow, playlist, records
from .albums import album_in
from .config import Failed, load_beets, make_config
from .fields import CREDITS, SERVICES, edits, open_library
from .importer import lock_library

FIELDS = ("title", "artist", "albumartist", "album", "year", "genres", "track", "disc")
OF_THE_ALBUM = ("albumartist", "album", "year")  # The same for all its songs.
OF_A_SONG = ("title", "track", "disc")
# Tags that say the same in another way: players read them too. The folder has the original year.
LINKED: dict[str, Callable] = {
    "artist": lambda value: {"artists": [value]},
    "albumartist": lambda value: {"albumartists": [value]},
    "year": lambda value: {"original_year": value, "month": 0, "day": 0, "original_month": 0, "original_day": 0},
}


def parsed(name: str, value: str) -> str | int | list[str]:
    if name not in FIELDS:
        raise ValueError(f"{name!r} cannot be changed. These can: {', '.join(FIELDS)}")
    value = value.strip()
    if name == "genres":
        return [genre for part in value.split(";") if (genre := part.strip())]
    if not value or not value.isprintable():
        raise ValueError(f"not a value for {name}: {value!r}")
    if name not in ("year", "track", "disc"):
        return value
    if not re.fullmatch(r"\d{1,4}", value) or not int(value) or name == "year" and int(value) < 1000:
        raise ValueError(f"not a number for {name}: {value!r}")
    return int(value)


def _edit(item: Item, name: str, value) -> None:
    changed = edits(item)
    for field, to in {name: value, **LINKED.get(name, lambda _: {})(value)}.items():
        changed[field] = {"to": to, "was": changed.get(field, {"was": item.get(field)})["was"]}
        item[field] = to
    if changed[name]["was"] == value:  # As it was before: no change any more.
        return _take_back(item, name)
    item["edited"] = json.dumps(changed, ensure_ascii=False)


def _take_back(item: Item, name: str) -> None:
    changed = edits(item)
    for field in (name, *LINKED.get(name, lambda _: {})(None)):
        if entry := changed.pop(field, None):
            item[field] = entry["was"]
    if changed:
        item["edited"] = json.dumps(changed, ensure_ascii=False)
    elif "edited" in item:
        del item["edited"]


def _album_takes(album: Album, items: list[Item]) -> None:
    """The album has the fields of its songs, where these agree."""
    for field in ("genres", *(one for name in OF_THE_ALBUM for one in (name, *LINKED.get(name, lambda _: {})(None)))):
        values = [item.get(field) for item in items]
        if all(value == values[0] for value in values) and album.get(field) != values[0]:
            album[field] = values[0]
    album.store(inherit=False)


@contextmanager
def _undone_if(library: Library, dry_run: bool):
    """A change of the database that stays only if nothing went wrong."""
    with library.transaction():
        try:
            yield
        except BaseException:
            library._connection().rollback()  # beets itself commits what was done until the error.
            raise
        if dry_run:
            library._connection().rollback()


def _check_places(items: list[Item]) -> None:
    """Raises Failed if a file would get a place that is taken. beets would give it another name without a word."""
    places = {item.filepath: Path(os.fsdecode(item.destination())) for item in items}
    folders, seen = {path.parent for path in places}, set()
    for old, new in places.items():
        # A file that is there and stays there. Not the file itself, on a disk that knows no upper and lower case.
        if new in seen or new != old and new.exists() and places.get(new, new) == new and not (old.exists() and new.samefile(old)):
            raise Failed(f"nothing was changed: there is a file already: {new}")
        seen.add(new)
        folder = new.parent
        if folder not in folders and folder.is_dir() and any(folder.iterdir()) and not any(one.exists() and folder.samefile(one) for one in folders):
            raise Failed(f"nothing was changed: there is a folder already: {folder}")


def _write(root: Path, library_db: Path, album_id: int, touched: set[int]) -> bool:
    """Bring the files of an album in line with the database: tags, names, folder, and what follows them. Also what an
    earlier change left behind when it was stopped. False if something could not be done."""
    library = open_library(root, library_db)
    items, worked = [item for item in library.get_album(album_id).items() if item.filepath.exists()], True
    before = follow.places(items)

    def differs(item: Item) -> bool:
        try:
            file = Item.from_path(item.path)
        except ReadError:
            return True
        return any(file.get(field) != entry["to"] for field, entry in edits(item).items())
    try:
        for item in items:
            if item.id in touched or differs(item):
                if item.try_write():
                    item.store()
                else:
                    records.problem("step failed", item.filepath, "the tags could not be written")
                    worked = False
        library.get_album(album_id).move()
    except (OSError, FileOperationError) as exc:
        records.problem("step failed", items[0].filepath.parent, str(exc))
        worked = False
    finally:
        follow.moved(root, library_db, follow.changes(before, open_library(root, library_db).get_album(album_id).items()))
    return worked


def _song(items: list[Item], song: str) -> Item:
    if not (found := re.fullmatch(r"(?:(\d+)-)?(\d+)", song)):
        raise ValueError(f"not the number of a song: {song!r}. Give 5, or 2-5 for song 5 of disc 2")
    fits = [item for item in items if item.track == int(found[2]) and (not found[1] or (item.disc or 1) == int(found[1]))]
    if len(fits) != 1:
        raise ValueError(f"no song {song} in this album" if not fits else f"several discs have a song {song}: give the disc too, such as {fits[0].disc or 1}-{song}")
    return fits[0]


def _shown(value) -> str:
    return "; ".join(value) if isinstance(value, list) else str(value or "nothing")


def change(root: Path, library_db: Path, data_dir: Path, folder: Path, values: list[str], song: str = "", reset: list[str] | None = None,
           dry_run: bool = False) -> int:
    """Change fields of an album or of one of its songs by hand, or take earlier changes back."""
    new = {}
    for text in values:
        name, equals, value = text.partition("=")
        if not equals:
            raise ValueError(f"not NAME=VALUE: {text!r}")
        new[name] = parsed(name, value)
    reset = reset or []
    for name in (*new, *reset):
        if name not in FIELDS:
            raise ValueError(f"{name!r} cannot be changed. These can: {', '.join(FIELDS)}")
        if name in OF_A_SONG and name in new and not song:
            raise ValueError(f"{name} is of one song: say which with --song")
        if name in OF_THE_ALBUM and song:
            raise ValueError(f"{name} is of the whole album: leave --song out")
    if not new and not reset:
        raise ValueError("nothing to change: give NAME=VALUE, or --reset NAME")
    lock = lock_library(root, library_db, data_dir)  # noqa: F841 (held until this process exits)
    load_beets(make_config(root, library_db, rematch=True))
    library = open_library(root, library_db)
    album = album_in(library, folder)
    items = list(album.items())
    chosen = [_song(items, song)] if song else items
    said, touched = [], set()
    with _undone_if(library, dry_run):
        for item in chosen:
            before = {name: item.get(name) for name in FIELDS}
            for name in reset:
                _take_back(item, name)
            for name, value in new.items():
                if item.get(name) != value:
                    _edit(item, name, value)
            if different := {name: item.get(name) for name in FIELDS if item.get(name) != before[name]}:
                touched.add(item.id)
                item.store()
                said.append({"song": before["title"], "fields": [{"name": name, "from": before[name], "to": value} for name, value in different.items()]})
        _album_takes(album, items if not song else list(album.items()))
        now = list(library.get_album(album.id).items())
        _check_places(now)
        place = str(Path(os.fsdecode(now[0].destination())).parent)
    records.data(changed=said, folder=place, dry_run=dry_run)
    for one in said:
        print(f"  {one['song']}: " + ", ".join(f"{field['name']} {_shown(field['from'])} -> {_shown(field['to'])}" for field in one["fields"]))
    print(f"{'Would change' if dry_run else 'Changed'} {len(said)} song(s).")
    return 0 if dry_run else int(not _write(root, library_db, album.id, touched))


def restore_edits(library: Library) -> dict[int, set[int]]:
    """In the database, set again what was changed by hand and has another value now. The value of now is then the one that
    "take back" gives. Returns the songs, by their album."""
    albums: dict[int, set[int]] = {}
    for album_id in {item.album_id for item in library.items() if item.get("edited") and item.album_id}:
        album = library.get_album(album_id)
        items = list(album.items())
        # Of the whole album, also for songs that came later.
        shared = {name: entry["to"] for item in items for name, entry in edits(item).items() if name in OF_THE_ALBUM}
        touched = set()
        for item in items:
            changed = edits(item)
            for field, entry in changed.items():
                if item.get(field) != entry["to"]:
                    entry["was"], item[field] = item.get(field), entry["to"]
                    touched.add(item.id)
            if item.id in touched:
                item["edited"] = json.dumps(changed, ensure_ascii=False)
            for name in shared.keys() - changed.keys():
                _edit(item, name, shared[name])
                touched.add(item.id)
            if item.id in touched:
                item.store()
        albums[album_id] = touched
        if touched:
            _album_takes(album, items)
    return albums


def set_again(root: Path, library_db: Path) -> bool:
    """Set the changes by hand again, in the database and the files: after new tags, a rematch, an import or a restore.
    False if something could not be done."""
    library = open_library(root, library_db)
    if not any(item.get("edited") for item in library.items()):
        return True
    load_beets(make_config(root, library_db, rematch=True))
    # A list: every album gets its turn.
    return all([_write(root, library_db, album_id, touched) for album_id, touched in restore_edits(library).items()])


def mark(root: Path, library_db: Path, data_dir: Path, paths: list[Path], rating: int | None = None, favorite: bool | None = None) -> int:
    """Give songs, or all songs in a folder, stars or a heart. The files stay as they are."""
    if rating is None and favorite is None:
        raise ValueError("nothing to do: give --rating, --favorite or --no-favorite")
    lock = lock_library(root, library_db, data_dir)  # noqa: F841 (held until this process exits)
    library, names = open_library(root, library_db), []
    paths = [path.expanduser().resolve() for path in paths]
    songs = [(item, item.filepath.resolve()) for item in library.items()]
    for path in paths:
        if not any(file == path or path in file.parents for _, file in songs):
            raise ValueError(f"not a song or album of the library: {path}")
    with library.transaction():
        for item, file in songs:
            if any(file == path or path in file.parents for path in paths):
                for name, value in (("rating", rating), ("favorite", favorite)):
                    if value:
                        item[name] = value
                    elif value is not None and name in item:
                        del item[name]
                item.store()
                names.append(str(item.filepath))
    playlist.refresh(root, library_db)
    records.data(songs=names)
    print(f"Marked {len(names)} song(s).")
    return 0


def from_files(root: Path, library_db: Path, data_dir: Path, yes: bool) -> int:
    """List the tags that another program changed in the files, and with `yes` take them over. A song whose file is not
    there stays: `beet update` would forget it."""
    lock = lock_library(root, library_db, data_dir)  # noqa: F841 (held until this process exits)
    load_beets(make_config(root, library_db, rematch=True))
    library, changed, albums = open_library(root, library_db), [], set()
    # What describes the sound is no tag: it is measured, not written.
    tags = Item._media_tag_fields | set(CREDITS) | {f"{service}_album_id" for service in SERVICES}
    with library.transaction():
        for item in library.items():
            if not item.filepath.is_file() or item.current_mtime() <= item.mtime:
                continue
            try:
                file = Item.from_path(item.path)
            except ReadError as exc:
                records.problem("unreadable", item.filepath, str(exc))
                continue
            fields = [{"name": name, "from": item.get(name), "to": file.get(name)} for name in sorted(tags)
                      if (item.get(name) or None) != (file.get(name) or None)]
            if fields:
                changed.append({"path": str(item.filepath), "fields": fields})
                print(f"  {item.filepath.relative_to(root)}: " + ", ".join(f"{one['name']} {_shown(one['from'])} -> {_shown(one['to'])}" for one in fields))
            if not yes:
                continue
            for one in fields:
                if one["name"] in FIELDS and one["to"]:
                    _edit(item, one["name"], one["to"])  # The person wants it: the next tags from MusicBrainz leave it.
                else:
                    item[one["name"]] = one["to"]
            item.mtime = item.current_mtime()
            item.store()
            if fields and item.album_id:
                albums.add(item.album_id)
        for album in map(library.get_album, albums):
            _album_takes(album, list(album.items()))
    if albums:
        playlist.refresh(root, library_db)
    records.data(changed=changed)
    print(f"{len(changed)} song(s) have other tags in the file." + ("" if not changed else " groovedex has them now." if yes else " Take them over with --yes."))
    return 0
