"""`tunedex inbox`: the album folders of the sources that are not in the library yet."""

from __future__ import annotations

import json
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from send2trash import send2trash

from . import ask, auto, discography, records, strays
from .config import Failed
from .importer import pending_albums, skipped_albums
from .scan import albums_of, audio_files, need_sources, still_downloading


def skipped(library_db: Path) -> list[Path]:
    import_log = library_db.with_suffix(".import.log")
    return skipped_albums(import_log.read_text(encoding="utf-8", errors="replace")) if import_log.exists() else []


def source_folders(sources: list[Path], library_db: Path) -> list[Path]:
    """The album folders of the sources, then those that imports from elsewhere skipped."""
    folders = albums_of(sources)
    return [*folders, *(folder for folder in skipped(library_db) if folder not in folders)]


def hidden_folders(library_db: Path) -> list[Path]:
    """The source folders that the person took off the list. Kept with the hidden downloads."""
    return sorted(Path(name) for name in discography.read_hidden(library_db) if name.startswith("/"))


def queue_path(library_db: Path) -> Path:
    """The imports and downloads that run or wait on the page."""
    return library_db.with_suffix(".queue.json")


def waiting(library_db: Path, sources: list[Path], have: list[strays.Album], automatic: bool = False, look: bool = True) -> list[dict]:
    """The folders not imported yet, songs in separate folders under their album. `have`: the albums of the library.
    `automatic`: with the time of their automatic import. `look`: see `discography.releases_of`."""
    hidden = set(hidden_folders(library_db))
    folders = [folder for folder in source_folders(sources, library_db) if folder not in hidden]
    downloading = [folder for folder in folders if still_downloading(folder)]
    _, pending = pending_albums([f for f in folders if f not in downloading], library_db)
    without_match = set(skipped(library_db))
    read = [read_folder(folder) for folder in pending]
    known = discography.releases_of(read, library_db, wait=False, look=look)
    for folder in read:
        folder.release = known.get(folder.path, folder.release)
    plan = strays.plan(read, have)
    downloads = discography.downloads_of(read, library_db)
    rows = {folder.path: _row(folder, folder.path in without_match) for folder in (*plan.normal, *plan.incomplete)}
    folders_by_path = {folder.path: folder for folder in (*plan.normal, *plan.incomplete)}
    for stray in plan.strays:
        target = strays.album_for(stray, [*have, *folders_by_path.values()])
        if target and target.path in rows:
            target.tracks = [*target.tracks, *stray.tracks]
            row = rows[target.path]
            row["folders"].append(str(stray.path))
            row["extra"] += [track.title for track in stray.tracks]
            row["parts"][str(stray.path)] = [track.title for track in stray.tracks]
            row["tracks"], row["holes"] = len(target.tracks), hole_names(target)
        else:
            rows[stray.path] = _row(stray, stray.path in without_match and not (target and strays.copies(stray, target))) | {
                "joins": f"{target.artist} – {target.name}" if target else "",
                "extra": [track.title for track in stray.tracks], "holes": [],
                "parts": {str(stray.path): [track.title for track in stray.tracks]} if target else {}}
    # The numbers in the files may be those of a longer edition: these albums are complete.
    for path in known:
        if path in rows:
            rows[path] |= {"known": True, "holes": [], "skipped": False}
    for row in rows.values():  # The page hides them while these downloads go on.
        row["downloads"] = sorted({downloads[path] for folder in row["folders"] if (path := Path(folder)) in downloads})
    for row in rows.values() if automatic else ():
        paths = [Path(folder) for folder in row["folders"]]
        if all(any(path.is_relative_to(source) for source in sources) for path in paths):
            row["auto"] = auto.next_try(paths, library_db)
    rows |= {folder: {"name": folder.name, "path": str(folder), "downloading": True} for folder in downloading}
    return sorted(rows.values(), key=lambda row: row["name"].casefold())


def _row(folder: strays.Album, without_match: bool) -> dict:
    return {"name": folder.path.name, "folders": [str(folder.path)], "artist": folder.artist, "album": folder.name,
            "tracks": len(folder.tracks), "holes": hole_names(folder), "extra": [], "joins": "",
            "parts": {},  # The folders that hold only songs for the album, with their titles.
            "skipped": without_match, "downloading": False}


def hole_names(album: strays.Album) -> list[str]:
    """"7", or "2-07" on an album of several discs."""
    several = len(album.discs()) > 1
    return [f"{disc}-{number:02d}" if several else str(number) for disc, number in album.holes()]


def read_folder(path: Path) -> strays.Album:
    """`strays.read_folder`, read again only if a file has changed."""
    stamps = []
    for file in audio_files(path):
        with suppress(OSError):
            stat = file.stat()
            stamps.append((str(file), stat.st_mtime_ns, stat.st_size))
    album = _read_folder(path, tuple(sorted(stamps)))
    return replace(album, tracks=list(album.tracks))  # The caller changes it.


@lru_cache(maxsize=1000)
def _read_folder(path: Path, stamps: tuple) -> strays.Album:
    return strays.read_folder(path)


def states(library: Path, library_db: Path, sources: list[Path], look: bool = True) -> list[dict]:
    """Every folder with its state: new, skipped, downloading or hidden."""
    found = [{"path": str(folder), "state": "hidden"} for folder in hidden_folders(library_db) if folder.is_dir()]
    for row in waiting(library_db, sources, strays.library_albums(library_db, library), look=look):
        state = "downloading" if row["downloading"] else "skipped" if row["skipped"] else "new"
        found += [{"path": path, "state": state} for path in row.get("folders") or [row["path"]]]
    return sorted(found, key=lambda folder: folder["path"])


def show_list(library: Path, library_db: Path, sources: list[Path]) -> int:
    need_sources(sources)
    folders = states(library, library_db, sources)
    records.data(folders=folders)
    for state, title in (("new", "Ready to import"), ("skipped", "No sure match"), ("downloading", "Still downloading"), ("hidden", "Hidden")):
        if some := [folder["path"] for folder in folders if folder["state"] == state]:
            print(f"{title} ({len(some)}):", *(f"  {path}" for path in some), "", sep="\n")
    if not folders:
        print("No folder waits." if sources else "No source folder is set: tunedex config source=FOLDER")
    return 0


def _named(folders: list[Path], known: Iterable[Path]) -> list[Path]:
    """The folders that the person named, as the lists write them."""
    by_name = {name: folder for folder in known for name in (folder.resolve(), folder)}
    found, unknown = [], []
    for folder in folders:
        path = folder.expanduser().absolute()
        if match := by_name.get(path) or by_name.get(path.resolve()):
            found.append(match)
        else:
            unknown.append(str(folder))
    if unknown:
        raise ValueError(f"not a folder of the list: {', '.join(unknown)}")
    return list(dict.fromkeys(found))


def hide(library_db: Path, sources: list[Path], folders: list[Path], wanted: bool) -> int:
    """Take folders off the list, or put them on it again. The files stay."""
    before = hidden_folders(library_db)
    names = _named(folders, source_folders(sources, library_db) if wanted else before)
    discography.set_hidden(library_db, set(map(str, names)), wanted)
    changed = [str(name) for name in names if (name in before) != wanted]
    records.data(changed=changed)
    print("\n".join(f"{'Hidden' if wanted else 'On the list again'}: {name}" for name in changed) or "Nothing to change.")
    return 0


def trash(library: Path, library_db: Path, sources: list[Path], folders: list[Path], *, yes: bool, dry_run: bool) -> int:
    """Move source folders to the trash of the system."""
    if not yes and not dry_run:
        ask.need("use --yes, or --dry-run")
    everything = source_folders(sources, library_db)
    paths = _named(folders, everything)
    queue = queue_path(library_db)
    asked = json.loads(queue.read_text(encoding="utf-8")) if queue.exists() else []
    if {folder for request in asked if request.get("tool") == "import" for folder in request.get("folders", ())} & set(map(str, paths)):
        raise Failed("this folder is in the queue of imports")
    if any(still_downloading(path) for path in paths):
        raise Failed("this folder is still downloading")
    others = {*sources, *everything} - set(paths)
    if any(other.is_relative_to(path) for path in paths for other in others) or set(paths) & set(sources):
        raise Failed("other albums are in this folder")
    records.data(dry_run=dry_run)
    print(f"{'Would go' if dry_run else 'To go'} to the trash ({len(paths)}):", *(f"  {path}" for path in paths), sep="\n")
    if dry_run:
        records.data(removed=list(map(str, paths)))
        return 0
    if not yes:
        ask.confirm(f"Move {len(paths)} folder(s) to the trash?", "use --yes", "Nothing removed.")

    def songs_here() -> set[str]:
        try:
            return {name for name, state in discography.states(library, library_db, sources).items() if state["state"] == "done"}
        except ValueError:  # slskd may be off.
            return set()
    # Or their downloads would count as lost, and tunedex would get them again.
    albums, before = discography.downloads_of([read_folder(path) for path in paths], library_db), songs_here()
    for path in paths:
        try:
            send2trash(path)
        except OSError as exc:  # The others go all the same.
            print(f"{path.name} cannot be moved to the trash: {exc}")
            records.problem("not removed", path, f"cannot be moved to the trash: {exc}")
    gone = [path for path in paths if not path.exists()]
    discography.set_hidden(library_db, {albums[path] for path in gone if path in albums} | (before - songs_here()), True)
    records.data(removed=list(map(str, gone)))
    print(f"Moved to the trash: {len(gone)}.")
    return 0
