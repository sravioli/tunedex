"""`groovedex album cover` and `covers`: what covers there are for an album, and take one. The old one goes to `.replaced`."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import requests
from beets.library import Album, Library
from mutagen import File as MutagenFile
from PIL import Image

from . import records, replaced
from .albums import album_in
from .check import MIN_COVER_PX, embedded_cover, image_size
from .config import BEET, Failed, load_beets, make_config, run_beets, write_config, write_whole
from .fields import open_library
from .importer import lock_library

# As in make_config: a picture block of a FLAC file holds 16 MB at most.
MAX_PX, MAX_BYTES = 3000, 8_000_000
MAX_DOWNLOAD = 50_000_000
EACH = 3  # Covers of one source: the first ones fit best.


def found_dir(library_db: Path) -> Path:
    """The pictures of the last list, 1.jpg and so on. `covers.json` says what they are."""
    return library_db.with_suffix(".covers")


def read_found(library_db: Path) -> dict:
    try:
        return json.loads((found_dir(library_db) / "covers.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {"folder": None, "covers": []}


def prepare(source: Path, target: Path) -> tuple[Path, int, int]:
    """Copy a picture to `target`, without its ending. One that is too large for a tag is made smaller."""
    try:
        with Image.open(source) as image:
            kind = image.format
            if kind in ("JPEG", "PNG") and max(image.size) <= MAX_PX and source.stat().st_size <= MAX_BYTES:
                image.verify()
                path = target.with_suffix(".jpg" if kind == "JPEG" else ".png")
                shutil.copyfile(source, path)
                return path, *image.size
            image.thumbnail((MAX_PX, MAX_PX))
            path = target.with_suffix(".jpg")
            image.convert("RGB").save(path, "JPEG", quality=95)
            return path, *image.size
    except (OSError, SyntaxError, ValueError) as exc:  # Pillow raises all of them for a damaged picture.
        raise ValueError(f"not a picture that can be read: {source.name}") from exc


def download(link: str, target: Path) -> Path:
    if urlsplit(link).scheme != "https":
        raise ValueError(f"only links with https: {link}")
    size = 0
    try:
        with requests.get(link, timeout=20, stream=True, headers={"User-Agent": "groovedex"}) as answer, target.open("wb") as file:
            answer.raise_for_status()
            for part in answer.iter_content(1 << 16):
                size += file.write(part)
                if size > MAX_DOWNLOAD:
                    raise Failed(f"the picture is larger than {MAX_DOWNLOAD // 1_000_000} MB: {link}")
    except requests.RequestException as exc:
        raise Failed(f"cannot get the picture: {exc}") from exc
    return target


def fetcher(root: Path, library_db: Path):
    """The fetchart plugin of beets, with the sources of an import."""
    from beets import plugins
    load_beets(make_config(root, library_db, rematch=True))
    return next(plugin for plugin in plugins.find_plugins() if plugin.name == "fetchart")


def _from_sources(plugin, album: Album):
    """Each cover that a source has: its name, the file and the link. A source that fails is passed over."""
    folder, seen = Path(os.fsdecode(album.item_dir())), set()
    for source in plugin.sources:
        count = 0
        try:
            for candidate in source.get(album, plugin, [folder]):
                if candidate.url and candidate.url in seen:  # The Cover Art Archive has those of the edition for the album too.
                    continue
                seen.add(candidate.url)
                source.fetch_image(candidate, plugin)
                if candidate.path:
                    yield source.NAME, Path(os.fsdecode(candidate.path)), candidate.url or ""
                    source.cleanup(candidate)
                    count += 1
                if count == EACH:
                    break
        except Exception as exc:  # Many kinds: the answer of a service is not what beets expects.
            print(f"{source.NAME}: {exc}")


def candidates(root: Path, library_db: Path, folder: Path, plugin=None) -> list[dict]:
    """The covers that there are for an album, the sources in the order of an import. Nothing is changed."""
    album = album_in(open_library(root, library_db), folder)
    place = found_dir(library_db)
    shutil.rmtree(place, ignore_errors=True)  # The last list, of groovedex itself.
    place.mkdir(parents=True)
    covers: list[dict] = []
    for name, path, link in _from_sources(plugin or fetcher(root, library_db), album):
        try:
            file, width, height = prepare(path, place / str(len(covers) + 1))
        except ValueError:
            continue
        covers.append({"number": len(covers) + 1, "source": name, "width": width, "height": height, "link": link, "file": file.name})
    write_whole(place / "covers.json", json.dumps({"folder": str(folder), "covers": covers}))
    return covers


def _current(album: Album) -> bytes | None:
    """The cover that an album has: the file, or the one in its first song."""
    path = album.art_filepath
    if path and path.is_file():
        return path.read_bytes()
    item = next((item for item in album.items() if item.filepath.is_file()), None)
    try:
        return embedded_cover(MutagenFile(item.filepath)) if item else None
    except Exception:  # Many kinds: a damaged tag.
        return None


def take(library: Library, root: Path, library_db: Path, album: Album, picture: Path, source: str) -> None:
    """Make `picture` the cover of an album, as a file and in the songs. The old one goes to `.replaced`."""
    folder = Path(os.fsdecode(album.item_dir()))
    with tempfile.TemporaryDirectory(prefix="groovedex-cover-") as temp:
        new, *_ = prepare(picture, Path(temp) / "new")
        old = album.art_filepath
        if old is None or not old.is_file():
            old = None
            if data := _current(album):  # Only in the songs: keep that one.
                old = folder / ("cover.png" if data.startswith(b"\x89PNG") else "cover.jpg")
                if old.exists():
                    raise Failed(f"there is a file that groovedex does not know: {old}")
                old.write_bytes(data)
        kept = replaced.keep(old, root, replaced.replaced_dir(library_db), cover=True, album=album.mb_albumid or "") if old else None
        try:
            album.set_art(os.fsencode(new))
        except OSError:
            if kept:
                replaced.put_back(replaced.replaced_dir(library_db), kept, old)
            raise
    album["art_source"] = source
    album.store(inherit=False)
    if run_beets([*BEET, "-c", str(write_config(root, library_db)), "embedart", "-y", "-f", str(album.art_filepath), f"album_id:{album.id}"]):
        records.problem("step failed", folder, "beets reported an error: the cover is not in the songs")


def restore(root: Path, library_db: Path, kept: Path) -> bool:
    """Bring a cover back from `.replaced`. The one of now goes there. False if its album is not here."""
    folder, library = replaced.replaced_dir(library_db), open_library(root, library_db)
    record, tracks = replaced.read_record(folder), replaced.Tracks(library.items())
    place = (root / replaced.original_path(kept, folder, record)).parent
    number = tracks.album_at.get(place) or tracks.album_of.get(record.get(str(kept.relative_to(folder)), {}).get("album"))
    if number is None:
        records.problem("step failed", place, f"the album of this cover is not in the library: {kept.name}")
        return False
    take(library, root, library_db, library.get_album(number), kept, "")
    replaced.delete(folder, [kept])  # Its copy is in the library now.
    return True


def run(root: Path, library_db: Path, data_dir: Path, folder: Path, number: int | None, given: str | None) -> int:
    """List the covers for an album, or take one: of the list, a file or a link."""
    folder = folder.expanduser().resolve()
    if number is None and given is None:
        covers = candidates(root, library_db, folder)
        records.data(covers=[{name: value for name, value in cover.items() if name != "file"} for cover in covers])
        for cover in covers:
            print(f"  {cover['number']}. {cover['width']}x{cover['height']}  {cover['source']}  {cover['link']}")
        print(f"\n{len(covers)} cover(s). Take one with --take NUMBER, or your own with --from." if covers else "No source has a cover. Take your own with --from.")
        return 0
    lock = lock_library(root, library_db, data_dir)  # noqa: F841 (held until this process exits)
    library = open_library(root, library_db)
    album = album_in(library, folder)
    with tempfile.TemporaryDirectory(prefix="groovedex-cover-") as temp:
        if given is not None:
            picture = download(given, Path(temp) / "download") if "://" in given else Path(given).expanduser()
            if not picture.is_file():
                raise ValueError(f"no such file: {given}")
            source = "yours"
        else:
            found = read_found(library_db)
            cover = next((cover for cover in found["covers"] if cover["number"] == number), None)
            if found["folder"] != str(folder) or cover is None:
                raise ValueError(f"there is no cover {number} in the last list of this album: list them first, without --take")
            picture, source = found_dir(library_db) / cover["file"], cover["source"]
        take(library, root, library_db, album, picture, source)
    records.data(cover=str(album.art_filepath))
    print(f"{album.albumartist} - {album.album} has the new cover. `groovedex replaced --restore` can bring the old one back.")
    return 0


def missing(root: Path, library_db: Path, data_dir: Path, plugin=None) -> int:
    """Look for a cover for each album without one, or with a small one."""
    lock = lock_library(root, library_db, data_dir)  # noqa: F841 (held until this process exits)
    library = open_library(root, library_db)

    def small(album: Album) -> bool:
        size = image_size(data) if (data := _current(album)) else None
        return size is None or min(size) < MIN_COVER_PX
    albums = [album for album in library.albums() if album.items() and small(album)]
    if albums:
        plugin = plugin or fetcher(root, library_db)
    for album in albums:
        name, folder = f"{album.albumartist} - {album.album}", os.fsdecode(album.item_dir())
        for source, path, _ in _from_sources(plugin, album):
            if (size := image_size(path.read_bytes())) and min(size) >= MIN_COVER_PX:
                take(library, root, library_db, album, path, source)
                records.data(changed=[folder])
                print(f"  {name}: {size[0]}x{size[1]} from {source}")
                break
        else:
            records.data(not_found=[folder])
            print(f"  {name}: no source has a larger one")
    print(f"\nLooked for {len(albums)} album(s) without a cover, or with one under {MIN_COVER_PX} pixels.")
    return 0
