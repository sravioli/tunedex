"""`groovedex inbox`: the album folders of the sources that are not in the library yet."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable
from pathlib import Path

from send2trash import send2trash

from . import ask, auto, discography, records, soulseek, strays
from .config import Failed, verdicts_path
from .importer import damaged_songs, pending_albums, read_damage, skipped_albums
from .playlist import Wanted, title_key
from .scan import albums_of, audio_files, is_zip, need_sources, still_downloading, zip_songs
from .spectrum import Verdicts


def skipped(library_db: Path) -> list[Path]:
    import_log = library_db.with_suffix(".import.log")
    return skipped_albums(import_log.read_text(encoding="utf-8", errors="replace")) if import_log.exists() else []


def source_folders(sources: list[Path], library_db: Path) -> list[Path]:
    """The album folders of the sources, then those that imports from elsewhere skipped."""
    folders = albums_of(sources)
    return list(dict.fromkeys([*folders, *skipped(library_db), *damaged(library_db)]))


def damaged(library_db: Path) -> list[Path]:
    """The folders that an import left for their damaged songs, also if those are other files by now."""
    return [Path(name) for name, songs in read_damage(library_db).items() if any(song["error"] for song in songs.values()) and Path(name).exists()]


def hidden_folders(library_db: Path) -> list[Path]:
    """The source folders that the person took off the list. Kept with the hidden downloads."""
    return sorted(Path(name) for name in discography.read_hidden(library_db) if name.startswith("/"))


def imported(library_db: Path, sources: list[Path]) -> list[Path]:
    """The source folders that are done: neither waiting, hidden nor still downloading."""
    hidden = set(hidden_folders(library_db))
    folders = [folder for folder in albums_of(sources) if folder not in hidden and not still_downloading(folder)]
    pending = set(pending_albums(folders, library_db)[1])
    return [folder for folder in folders if folder not in pending]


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
    zips = [folder for folder in pending if is_zip(folder)]
    read = [strays.known_folder(folder) for folder in pending if folder not in zips]
    known = discography.releases_of(read, library_db, wait=False, look=look)
    for folder in read:
        folder.release = known.get(folder.path, folder.release)
    plan = strays.plan(read, have)
    downloads = discography.downloads_of(read, library_db)
    rows: dict[Path, dict] = {folder.path: _row(folder, folder.path in without_match) for folder in (*plan.normal, *plan.incomplete)}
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
    for path in zips:  # Only its import looks inside.
        rows[path] = _row(strays.known_folder(path), path in without_match) | {"tracks": zip_songs(path), "zip": True}
    # The numbers in the files may be those of a longer edition: these albums are complete.
    for path in known:
        if path in rows:
            rows[path] |= {"known": True, "holes": [], "skipped": False}
    tested = read_damage(library_db)
    for row in rows.values():  # The page hides them while these downloads go on.
        row["damaged"] = [Path(name).name for folder in row["folders"] for name in damaged_songs(folder, tested.get(folder, {}))]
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
            "skipped": without_match, "downloading": False, "zip": False,
            "albums": folder.albums}  # By the tags of the songs.


def hole_names(album: strays.Album) -> list[str]:
    """"7", or "2-07" on an album of several discs."""
    several = len(album.discs()) > 1
    return [f"{disc}-{number:02d}" if several else str(number) for disc, number in album.holes()]


def states(library: Path, library_db: Path, sources: list[Path], look: bool = True) -> list[dict]:
    """Every folder with its state: new, skipped, damaged, downloading or hidden."""
    found = [{"path": str(folder), "state": "hidden"} for folder in hidden_folders(library_db) if folder.exists()]
    for row in waiting(library_db, sources, strays.library_albums(library_db, library), look=look):
        state = "downloading" if row["downloading"] else "damaged" if row["damaged"] else "skipped" if row["skipped"] else "new"
        found += [{"path": path, "state": state} for path in row.get("folders") or [row["path"]]]
    return sorted(found, key=lambda folder: folder["path"])


def show_list(library: Path, library_db: Path, sources: list[Path]) -> int:
    need_sources(sources)
    folders = states(library, library_db, sources)
    records.data(folders=folders)
    for state, title in (("new", "Ready to import"), ("skipped", "No sure match"), ("damaged", "With damaged songs, use --damaged to import them all the same"), ("downloading", "Still downloading"), ("hidden", "Hidden")):
        if some := [folder["path"] for folder in folders if folder["state"] == state]:
            print(f"{title} ({len(some)}):", *(f"  {path}" for path in some), "", sep="\n")
    if not folders:
        print("No folder waits." if sources else "No source folder is set: groovedex config source=FOLDER")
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
    records.data(removed=list(map(str, _to_trash(library, library_db, sources, paths))))
    return 0


def _to_trash(library: Path, library_db: Path, sources: list[Path], paths: list[Path]) -> list[Path]:
    """Returns the folders that are gone."""
    def songs_here() -> set[str]:
        try:
            return {name for name, state in discography.states(library, library_db, sources).items() if state["state"] == "done"}
        except ValueError:  # slskd may be off.
            return set()
    # Or their downloads would count as lost, and groovedex would get them again.
    albums, before = discography.downloads_of([strays.known_folder(path) for path in paths], library_db), songs_here()
    for path in paths:
        try:
            send2trash(path)
        except OSError as exc:  # The others go all the same.
            print(f"{path.name} cannot be moved to the trash: {exc}")
            records.problem("not removed", path, f"cannot be moved to the trash: {exc}")
    gone = [path for path in paths if not path.exists()]
    discography.set_hidden(library_db, {albums[path] for path in gone if path in albums} | (before - songs_here()), True)
    print(f"Moved to the trash: {len(gone)}.")
    return gone


# ---- The downloads that are imported

def imported_downloads(library: Path, library_db: Path, sources: list[Path], transfers: list[dict]) -> dict[Path, list[dict]]:
    """The source folders that came from slskd and whose songs are all in the library, each with its entries in slskd's list that can go.
    That beets has read a folder is not enough: its album may have been removed since, or never taken."""
    done = [file for file in transfers if "Succeeded" in file["state"]]
    by_file: dict[tuple[str, int], list[dict]] = {}
    for file in done:
        by_file.setdefault((discography.stem_key(file["filename"]), file["size"]), []).append(file)
    record = discography.read_record(library_db)
    names = {name for name, _ in by_file} | {discography.stem_key(name) for attempts in record.values() for name in attempts[-1]["songs"]}
    folders = albums_of(sources)
    pending = set(pending_albums(folders, library_db)[1])
    files = {folder: audio_files(folder) for folder in folders if folder not in pending and not still_downloading(folder)
             and not any(other != folder and other.is_relative_to(folder) for other in (*sources, *folders))}
    read = [strays.known_folder(folder) for folder, its in files.items() if its and all(discography.stem_key(file.name) in names for file in its)]
    if not read:
        return {}
    albums, coming = discography.downloads_of(read, library_db), discography.arriving(read, library, library_db, sources, patient=True)
    downloads = discography.Downloads(library, library_db, sources)
    songs = [song for song in strays.library_songs(library_db, library) if song.filepath.exists()]
    suspects = soulseek.suspects_of(songs, Verdicts(verdicts_path(library_db)).entries)
    # What slskd lists is how groovedex knows whom not to ask again: for a suspect song, and for a better copy that the import did not take.
    refused = {batch for group, attempts in record.items() for attempt in attempts if attempt["better"]
               and not all(downloads.has(group, attempt, title) for _, _, title, _ in attempt["songs"].values()) for batch in attempt["batches"]}
    found = {}
    for folder in read:
        if folder.path in coming:
            continue
        mine = [by_file.get((discography.stem_key(file.name), file.stat().st_size), []) for file in files[folder.path]]
        entries, group = [file for some in mine for file in some], albums.get(folder.path)
        attempt = record[group][-1] if group else None
        if not all(mine) and not (attempt and attempt.get("folders") is not None):
            continue  # The names alone fit a torrent of the same album too.
        there = False
        if attempt:  # By the titles of MusicBrainz, which the import gave to the songs.
            stems, have = {discography.stem_key(file.name) for file in files[folder.path]}, {title_key(song.title) for song in songs if song.group == group}
            asked = {name: title for name, (_, _, title, _) in attempt["songs"].items() if discography.stem_key(name) in stems}
            there = all(title_key(title) in have for title in asked.values())
            entries += [file for name, file in discography.files_of(attempt, done).items() if name in asked and file not in entries]
        if not there and folder.artist and folder.name and len(folder.tracks) == len(files[folder.path]):  # Fewer: a video, or a file that cannot be read.
            there = not soulseek.lacking([Wanted(track.title, [folder.artist], folder.name, track.seconds, "") for track in folder.tracks], songs, other_albums=True)
        if there:
            # shortcut: a song that a later check finds suspect may come from the same person again. Record the tried copies if that happens.
            found[folder.path] = [file for file in entries if file.get("batchId") not in refused
                                  and not any(soulseek.is_song(song, file["filename"]) for song in suspects)]
    return found


def clear(library: Path, library_db: Path, sources: list[Path], *, yes: bool, dry_run: bool) -> int:
    """Move the imported downloads to the trash of the system, and take them off the list of slskd."""
    if not yes and not dry_run:
        ask.need("use --yes, or --dry-run")
    slskd = soulseek.connect()
    found = imported_downloads(library, library_db, sources, slskd.transfers())
    records.data(dry_run=dry_run)
    if not found:
        print("No imported download is left in the source folders.")
        return 0
    print(f"{'Would go' if dry_run else 'To go'} to the trash, all their songs are in the library ({len(found)}):", *(f"  {path}" for path in found), sep="\n")
    if dry_run:
        records.data(removed=list(map(str, found)))
        return 0
    if not yes:
        ask.confirm(f"Move {len(found)} folder(s) to the trash?", "use --yes", "Nothing removed.")
    gone = _to_trash(library, library_db, sources, list(found))
    records.data(removed=list(map(str, gone)))
    slskd.cancel([file for path in gone for file in found[path]], remove=True)
    return int(len(gone) < len(found))


def clear_after_import(library: Path, library_db: Path, sources: list[Path]) -> None:
    """The setting `clear_downloads`. The import has worked, whatever happens here."""
    try:
        if found := imported_downloads(library, library_db, sources, (slskd := soulseek.connect()).transfers()):
            print(f"\nClearing the imported downloads ({len(found)}):", *(f"  {path}" for path in found), sep="\n")
            slskd.cancel([file for path in _to_trash(library, library_db, sources, list(found)) for file in found[path]], remove=True)
    except (ValueError, OSError) as exc:  # slskd may be off: the next import clears them.
        print(f"Cannot clear the imported downloads: {exc}", file=sys.stderr)
