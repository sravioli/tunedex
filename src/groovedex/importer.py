"""Run beets imports, previews and their summaries."""

from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from beets.importer.state import ImportState
from beets.library import Item, Library
from beets.library.exceptions import ReadError
from reflink import ReflinkImpossibleError, reflink

from . import discography, follow, records, replaced, strays
from .check import decode_error, need_drive, run_check
from .config import (
    BEET,
    WAITING,
    Failed,
    added_since,
    elsewhere,
    locks,
    make_config,
    organizer_library_db,
    run_beets,
    source_of,
    user_setting,
    user_sources,
    write_config,
    write_whole,
)
from .fields import open_library
from .lyrics import lyrics_pass
from .missing import missing_by_album, print_missing_tracks
from .pool import thread_pool
from .scan import audio_files, is_video, is_zip, still_downloading
from .unpack import Space


@dataclass
class Options:
    """The options of `groovedex import`."""
    auto: bool = False
    release: str = ""
    as_is: bool = False
    dry_run: bool = False
    force: bool = False
    fingerprint: bool = False
    partial: bool = False
    damaged: bool = False
    by_tags: bool = False
    move: bool = False
    no_lyrics: bool = False
    no_check: bool = False
    lyrics_jobs: int = 4
    started: float | None = None  # Set once it imports, for notify.py: after the wait for other runs.


def skipped_albums(log_text: str, line_status: str = "skip") -> list[Path]:
    """Album folders that beets skipped ("skip" lines of the import log) and that still exist."""
    albums: dict[Path, None] = {}
    for line in log_text.splitlines():
        status, _, paths = line.partition(" ")
        if status == line_status and paths:
            # A multi-disc album is logged as its disc folders: retry their album folder.
            album = Path(os.path.commonpath(re.split(r"; (?=/)", paths)))
            if album.exists():  # Or a loose song, or a zip.
                albums[album] = None
    return list(albums)


def tidy_log(log: Path, start: int, folders: list[Path], by_tags: bool) -> None:
    """In what beets logged from `start` on, name what waits: the zip in place of its unpacked folder, and with `by_tags`
    one of `folders` in place of some songs in it."""
    if not log.exists() or not (by_tags or records.names):
        return
    with log.open("r+", encoding="utf-8", errors="surrogateescape") as file:
        file.seek(start)
        before = file.read().splitlines()
        lines = []
        for line in before:
            status, _, paths = line.partition(" ")
            if paths.startswith("/"):
                path = Path(os.path.commonpath(re.split(r"; (?=/)", paths)))
                inside = next((folder for folder in folders if by_tags and folder in path.parents), None)
                if inside or records.called(path) != str(path):
                    line = f"{status} {records.called(inside or path)}"
            lines.append(line)
        if lines != before:
            file.seek(start)
            file.truncate()
            file.write("".join(f"{line}\n" for line in dict.fromkeys(lines)))


def not_imported(albums: list[Path], statefile: Path) -> list[Path]:
    """The albums beets has not imported yet, by its incremental-import history."""
    if not statefile.exists():
        return albums
    history = ImportState(readonly=True, path=os.fsencode(statefile)).taghistory
    imported = {Path(os.fsdecode(path)) for paths in history for path in paths}
    imported |= {path.resolve() for path in imported}

    def done(album: Path) -> bool:
        """All of it: an album is recorded by disc, and a folder may hold several albums."""
        files = audio_files(album)  # beets knows a loose song, and one that was grouped by its tags, by its own name.
        return all(file in imported or file.parent in imported for file in files) if files else album in imported or any(path.parent == album for path in imported)
    return [album for album in albums if not done(album)]


def copied(library: Library, item: Item) -> bool:
    """beets has a song in its database before it copies the file. If it is cut off there, the path is still that of the source:
    a file that is not ours to change."""
    return item.filepath.is_relative_to(os.fsdecode(library.directory))


def new_songs(library: Library, since: float) -> list[Item]:
    """The songs that came into the library folder since `since`."""
    return [item for item in library.items(added_since(since))
            if item.added >= since and copied(library, item)]  # The query counts whole seconds.


def whole_albums(library: Library, album_ids: set[int]) -> dict[int, list[Item]]:
    """The songs of these albums, without the albums of which a song was not copied: beets works on all songs of an album."""
    songs = {album_id: list(library.get_album(album_id).items()) for album_id in sorted(album_ids)}
    return {album_id: items for album_id, items in songs.items() if all(copied(library, item) for item in items)}


def albums_added(library_db: Path, destination: Path, since: float) -> list[dict]:
    """The albums that got songs since `since`, by artist. A song without an album has "" for it."""
    if not library_db.exists():
        return []
    first = {item.album_id: item for item in new_songs(Library(str(library_db), directory=str(destination)), since)}
    return sorted(({"artist": item.albumartist or item.artist, "album": item.album if key else "", "folder": str(item.filepath.parent)}
                   for key, item in first.items()), key=lambda album: (album["artist"], album["album"], album["folder"]))


def album_names(added: list[dict]) -> list[str]:
    """What `albums_added` returns, for people."""
    return sorted(f"{album['album']} by {album['artist']}" if album["album"] else "A song" for album in added)


def contents_path(library_db: Path) -> Path:
    """The record of the files in each imported folder (strays.write_contents)."""
    return library_db.with_suffix(".folders.json")


def pending_albums(albums: list[Path], library_db: Path) -> tuple[list[Path], list[Path]]:
    """The imported folders that got more songs since, and all the folders to import (those included)."""
    known = strays.read_contents(contents_path(library_db))
    more_songs = strays.grown({str(album): strays.folder_files(album) for album in albums}, known)
    # A song that came beside others after the import of their folder.
    late = {song for song in albums if song.is_file() and str(song) not in known and song.name not in known.get(str(song.parent), [song.name])}
    new = late | set(not_imported(albums, library_db.with_suffix(".state.pickle")))
    return more_songs, [album for album in albums if album in new or album in more_songs]


def damage_path(library_db: Path) -> Path:
    """What the test for damage found in the folders that wait: {folder: {song: {"stamp", "error"}}}. So it reads no song twice."""
    return library_db.with_suffix(".damaged.json")


def read_damage(library_db: Path) -> dict[str, dict[str, dict]]:
    try:
        return json.loads(damage_path(library_db).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _stamp(file: Path) -> str:
    """Another one if the file is another one now; "" if it is gone."""
    try:
        stat = file.stat()
    except OSError:
        return ""
    return f"{stat.st_size}/{stat.st_mtime_ns}"


def damaged_songs(folder: str, songs: dict[str, dict]) -> dict[str, str]:
    """Of a folder in `read_damage`: its damaged songs, with the reason. Not those that are other files by now."""
    return {Path(folder).name if name == "." else name: song["error"] for name, song in songs.items()
            if song["error"] and _stamp(_tested(Path(folder), name)) == song["stamp"]}


def _tested(folder: Path, name: str) -> Path:
    """The file whose change makes a song in it another one: the zip itself for those in a zip."""
    return folder if folder.is_file() else folder / name


def find_damage(folders: list[Path], library_db: Path, keep: bool, roots: dict[Path, Path] = {}) -> dict[Path, dict[str, str]]:  # noqa: B006
    """The folders with damaged songs (see `damaged_songs`). Decodes each song that was not tested yet. `keep`: write down what it finds.
    `roots`: where the content of each zip is."""
    if not (shutil.which("flac") or shutil.which("ffmpeg")):
        return {}
    known, found, new = read_damage(library_db), {}, []
    for folder in folders:
        before = known.get(str(folder), {})
        found[str(folder)] = songs = {}
        root = roots.get(folder, folder)
        for name in strays.folder_files(root):
            stamp = _stamp(_tested(folder, name))
            if before.get(name, {}).get("stamp") == stamp:
                songs[name] = before[name]
            elif not is_video(root / name):
                new.append((folder, name, stamp, root / name))
    if new:
        print(f"\nTesting {len(new)} song(s) for damage...", flush=True)
    try:
        with thread_pool(os.cpu_count() or 4) as pool:
            for (folder, name, stamp, _), error in zip(new, pool.map(lambda song: decode_error(song[3]), new), strict=True):
                found[str(folder)][name] = {"stamp": stamp, "error": (error or "").partition("\n")[0]}
    finally:  # A stop keeps what was tested.
        if keep and new:
            write_whole(damage_path(library_db), json.dumps({name: songs for name, songs in known.items() if Path(name).exists()} | found, indent=0))
    return {folder: songs for folder in folders if (songs := damaged_songs(str(folder), found[str(folder)]))}


def forget_damage(library_db: Path, folders: Iterable[str]) -> None:
    """These folders are imported."""
    known = read_damage(library_db)
    if gone := known.keys() & set(folders):
        write_whole(damage_path(library_db), json.dumps({name: songs for name, songs in known.items() if name not in gone}, indent=0))


def clones(file: Path, destination: Path) -> bool:
    """Whether a copy of `file` in `destination` takes no space there (a reflink). Found out by making one."""
    with tempfile.TemporaryDirectory(prefix=".groovedex-", dir=destination) as folder:
        try:
            reflink(str(file), str(Path(folder, "copy")))
        except (OSError, ReflinkImpossibleError):
            return False
    return True


def lacks_space(folders: list[Path], destination: Path, move: bool) -> str:
    """Why the folders do not fit in `destination`, or "": beets would stop halfway through an album."""
    files = [file for folder in folders for file in audio_files(folder)]
    needed, free = sum(file.stat().st_size for file in files), shutil.disk_usage(destination).free
    if needed < free or not files:
        return ""
    if move and all(folder.stat().st_dev == destination.stat().st_dev for folder in folders) or not move and clones(files[0], destination):
        return ""
    return f"Not enough space in {destination}: the files take {needed / 1e9:.1f} GB, and {free / 1e9:.1f} GB are free."


def note_end(folders: list[Path], failed: bool = False) -> None:
    """beets is through with these folders: those without another end had nothing to import."""
    for folder in folders:
        records.progress("failed" if failed else "unchanged", folder)


def note_log(log_text: str) -> list[Path]:
    """Note what beets skipped. Returns the folders that MusicBrainz gave no answer for: there may well be a match."""
    asked = skipped_albums(log_text, "noanswer")  # From beetsplug/album_progress.py.
    skipped = skipped_albums(log_text)
    unanswered = [folder for folder in skipped if any(one == folder or one in folder.parents for one in asked)]
    for folder in unanswered:
        records.problem("service", folder, "MusicBrainz did not answer")
    note_skipped([folder for folder in skipped if folder not in unanswered])
    return unanswered


def note_skipped(folders: list[Path], reason: str = "no sure match") -> None:
    records.data(skipped=[{"folder": folder, "reason": reason} for folder in dict.fromkeys(map(records.called, folders))])


def beet_import_command(config_path: Path, album_dirs: list[Path],
                        log: Path | None = None, release: str = "") -> list[str]:
    return [
        *BEET, "-c", str(config_path), "import", *(["-l", str(log)] if log else []),
        *(["--search-id", release] if release else []),
        *map(str, album_dirs),
    ]


def preview_albums(album_dirs: list[Path], final_destination: Path,
    auto: bool = False, fingerprint: bool = False, partial: bool = False, incomplete: bool = False, release: str = "",
    as_is: bool = False, by_tags: bool = False,
) -> int:
    """Match albums into a throwaway DB, in place, and print beets' planned paths.

    Nothing is copied or written: the import leaves files where they are and
    `beet move --pretend` only reports where they would go.
    """
    with tempfile.TemporaryDirectory(prefix="groovedex-preview-") as temp_name:
        temp_root = Path(temp_name)
        config_path = temp_root / "beets.yaml"
        config_path.write_text(
            make_config(final_destination, temp_root / "library.db", preview=True, auto=auto or bool(release),
                        fingerprint=fingerprint, partial=partial, incomplete=incomplete, chosen=bool(release), as_is=as_is, by_tags=by_tags, sources=source_of(release)[:1]),
            encoding="utf-8",
        )
        print("Matching releases...", flush=True)
        import_log = temp_root / "import.log"
        result = run_beets(beet_import_command(config_path, album_dirs, import_log, release))
        note_end(album_dirs, bool(result))
        tidy_log(import_log, 0, album_dirs, by_tags)
        unanswered = note_log(import_log.read_text(encoding="utf-8", errors="surrogateescape")) if import_log.exists() else []
        if (planned := temp_root / "library.planned.json").exists():  # From beetsplug/album_progress.py.
            records.data(added=(found := json.loads(planned.read_text())), album=next(iter(found), None))
        if result:
            print(f"Preview import failed (exit code {result}).", file=sys.stderr)
            records.problem("step failed", None, f"beets could not finish the preview (exit code {result})")
            return result
        print("\nProposed destination paths:", flush=True)
        # Exits non-zero with "No matching items found" when every album was skipped.
        code = run_beets([*BEET, "-c", str(config_path), "move", "--pretend"])
        if unanswered:
            print(f"\nMusicBrainz did not answer, try again later ({len(unanswered)}):", *(f"  {path}" for path in unanswered), sep="\n")
        return code or int(bool(unanswered))


def wait_for_lock(data_dir: Path):
    """Take the lock that imports and lyrics runs share; it is held until the returned file is closed.

    Two runs at once (e.g. a torrent finishing during `groovedex lyrics`) would write
    the same beets database and files.
    """
    lock = (data_dir / "import.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(WAITING, flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
    locks.add(lock)
    return lock


def lock_library(library: Path, library_db: Path, data_dir: Path):
    """wait_for_lock, for what changes the library or its database. Not while its drive is not there: beets
    would forget the albums, and an import would fill the empty folder that the drive leaves behind."""
    lock = wait_for_lock(data_dir)
    need_drive(library, library_db)
    return lock


IMPORT_LOG_GROUPS = {
    "skip": "Skipped, no confident match (run `groovedex import --skipped` to choose one)",
    "asis": "Imported as-is, without a MusicBrainz match",
    # beets logs "keep" even when the upgrade then took no track.
    "duplicate-keep": "Already in the library: a track replaced the old one only if better quality",
    "duplicate-skip": "Already in the library: skipped",
    "duplicate-replace": "Already in the library: replaced (--force)",
}


def import_log_summary(log_text: str, *sources: Path) -> list[str]:
    """Group a beets import log ("status path" lines) into readable console lines."""
    groups: dict[str, list[str]] = {}
    for line in log_text.splitlines():
        status, _, paths = line.partition(" ")
        if status in IMPORT_LOG_GROUPS and paths:
            path = Path(re.split(r"; (?=/)", paths)[0])
            groups.setdefault(status, []).append(
                # Importing one album folder: its relative path would be ".".
                next((str(path.relative_to(source)) for source in sources if source in path.parents), str(path))
            )
    lines = []
    for status, title in IMPORT_LOG_GROUPS.items():
        if status in groups:
            lines.append(f"\n{title} ({len(groups[status])}):")
            lines.extend(f"  {name}" for name in groups[status])
    return lines



def gather_albums(config_path: Path, library_db: Path, destination: Path, since: float) -> bool:
    """Move the tracks of each album into one folder: two folders of one album, imported at the same
    time, start as two albums, and beets then gives the second one a folder "Album [1]". False if beets failed."""
    worked = True
    library = Library(str(library_db), directory=str(destination))
    for album_id, items in whole_albums(library, {item.album_id for item in new_songs(library, since) if item.album_id}).items():
        if len({item.filepath.parent for item in items}) > 1:
            worked &= run_beets([*BEET, "-c", str(config_path), "move", f"album_id:{album_id}"]) == 0
    return worked


def level_album_gain(config_path: Path, library_db: Path, destination: Path, since: float) -> bool:
    """Compute the album gain again where tracks added since `since` joined older ones:
    it was measured on the new tracks alone."""
    library = Library(str(library_db), directory=str(destination))
    album_ids = {item.album_id for item in new_songs(library, since) if item.album_id}
    return level_albums(config_path, library, album_ids)


def level_albums(config_path: Path, library: Library, album_ids: set[int]) -> bool:
    """Compute the album gain again for those of the albums whose tracks do not agree on it or lack it.
    False if beets failed."""
    worked = True
    uneven = [album_id for album_id, items in whole_albums(library, album_ids).items()
              if len(gains := {item.rg_album_gain for item in items}) > 1 or None in gains]
    for album_id in uneven:
        worked &= run_beets([*BEET, "-c", str(config_path), "replaygain", "-a", "-f", "-w", f"id:{album_id}"]) == 0
    return worked


def write_late_gain(config_path: Path, library: Library, since: float) -> bool:
    """beets measures the loudness while it goes on importing: a value that came after the file
    was written is only in the database. Write it to the file too. False if beets failed."""
    def lacks_gain(item: Item) -> bool:
        try:
            return Item.from_path(item.path).rg_track_gain is None
        except ReadError:  # The check reports it.
            return False
    late = [f"id:{item.id}" for item in new_songs(library, since)
            if item.rg_track_gain is not None and item.filepath.is_file() and lacks_gain(item)]
    return not late or run_beets([*BEET, "-c", str(config_path), "write", *" , ".join(late).split()]) == 0


def sort_singles(singles: list[strays.Album], library: list[strays.Album],
                 config_path: Path) -> tuple[list[tuple[strays.Album, int]], list[Path], list[Path]]:
    """Ask MusicBrainz which folders are songs that an album lacks. Returns those with the ID of
    their album, the folders that are releases of their own, and those it gave no answer for."""
    albums_for = {single.path: {album.id for album in strays.maybe_songs_of(single, library) if album.release and not elsewhere(album.release)}
                  for single in singles}
    holed = sorted(set().union(*albums_for.values()))
    missing = missing_by_album(config_path, holed) if holed else {}
    songs, own_release, unanswered = [], [], []
    for single in singles:
        if album_id := strays.album_missing(single, missing):
            songs.append((single, album_id))
        elif albums_for[single.path] - missing.keys():
            unanswered.append(single.path)
        else:
            own_release.append(single.path)
    return songs, own_release, unanswered


def finish_new_tracks(options: Options, destination: Path, library_db: Path, config_path: Path, data_dir: Path,
                      import_started: float, *, interrupted: bool, failed: bool, moves: dict[Path, Path] | None = None) -> int:
    """Fetch the lyrics of the tracks just imported and check them. Returns the exit code of the import."""
    # From the database, not by walking the library: beets records when it added each track
    # (--force re-imports files at the same paths, so a before/after diff would miss them).
    newly_imported = sorted(
        item.filepath for item in new_songs(Library(str(library_db), directory=str(destination)), import_started)
        if item.filepath.is_file()
    )
    if not newly_imported:
        print("\nNo new destination tracks were created; lyrics lookup and checks skipped.")
        return 130 if interrupted else 1 if failed else 0
    follow.moved(destination, library_db, moves)
    if interrupted:
        named = shlex.quote(str(destination))
        print(f"Their lyrics and checks were skipped: run `groovedex lyrics --library {named}` and `groovedex check --library {named}`.")
        return 130
    try:
        if not options.no_lyrics:
            records.progress("lyrics")
            failed |= not lyrics_pass(config_path, newly_imported, options.lyrics_jobs, options.force)
        if not options.no_check:
            records.progress("check")
            print(f"\nChecking the {len(newly_imported)} new track(s)...", flush=True)
            failed |= run_check(data_dir, destination, newly_imported) != 0
        if options.partial:  # Last, so the list is not lost above the lyrics and check output.
            try:
                print_missing_tracks(config_path, destination, library_db, import_started, keep=user_setting("keep") or None)
            except Failed as exc:
                print(exc, file=sys.stderr)
                records.problem("service", None, str(exc))
                failed = True
    except KeyboardInterrupt:
        print("\nInterrupted. The import is complete; run `groovedex lyrics` and `groovedex check` "
              "to finish the lyrics and checks.", file=sys.stderr)
        return 130
    return int(failed)


def run(sources: list[Path], destination: Path, albums: list[Path], options: Options, data_dir: Path) -> int:
    """Import `albums` (found under `sources`) into `destination` as `options` say."""
    with Space(organizer_library_db(destination)) as space:
        return _run(sources, destination, albums, options, data_dir, space)


def _unpacked(pending: list[Path], space: Space) -> tuple[list[Path], bool]:
    """`pending` without the zips that cannot be unpacked, and whether there were such."""
    left = []
    for archive in filter(is_zip, pending):
        print(f"Unpacking {archive.name}...", flush=True)
        try:
            space.add(archive)
        except Failed as exc:
            print(f"Not imported: {exc}", file=sys.stderr)
            records.problem("not imported", archive, str(exc))
            left.append(archive)
    note_end(left, failed=True)
    return [folder for folder in pending if folder not in left], bool(left)


def _name_zips(library: Library, space: Space, since: float) -> None:
    """The songs of a zip came from the zip, not from the folder that is gone after this run."""
    for item in new_songs(library, since) if space.roots else ():
        source = Path(os.fsdecode(item.get("source_path") or b""))
        if (archive := records.called(source)) != str(source):
            item["source_path"] = os.fsencode(archive)
            item.store()


def _run(sources: list[Path], destination: Path, albums: list[Path], options: Options, data_dir: Path, space: Space) -> int:
    records.data(dry_run=options.dry_run)
    downloading = [album for album in albums if still_downloading(album)]
    if downloading:
        note_skipped(downloading, "downloading")
        print(f"Skipping {len(downloading)} album(s) still downloading (incomplete files):", file=sys.stderr)
        for album in downloading:
            print(f"  {album}", file=sys.stderr)
        albums = [album for album in albums if album not in downloading]
        if not albums:
            return 0

    print(f"Source:      {', '.join(map(str, sources))}")
    print(f"Destination: {destination}")
    print(f"Albums found: {len(albums)}")

    library_db = organizer_library_db(destination)
    statefile = library_db.with_suffix(".state.pickle")
    lock = None if options.dry_run else lock_library(destination, library_db, data_dir)  # noqa: F841 (held until this process exits)
    if user_setting("slskd_key"):  # After the wait for the lock: more may have started since.
        try:
            coming = discography.arriving([strays.read_folder(album) for album in albums], destination, library_db, user_sources())
        except ValueError as exc:  # slskd may be off: the user asked for the import.
            print(f"Cannot ask slskd what is still downloading: {exc}", file=sys.stderr)
            coming = set()
        downloading += [album for album in albums if album in coming]
        albums = [album for album in albums if album not in coming]
        if coming:
            note_skipped(sorted(coming), "downloading")
            print(f"Skipping {len(coming)} album(s) that slskd still downloads or that are in the virus check.", flush=True)
        if not albums:
            return 0
    # Listed before the import: a file that arrives during it is new to the next run.
    contents = {str(album): strays.folder_files(album) for album in albums}
    more_songs, pending = ([], albums) if options.force else pending_albums(albums, library_db)
    if more_songs:
        print(f"\nFolders with new songs since they were imported ({len(more_songs)}):")
        print("\n".join(f"  {album}" for album in more_songs))
    if len(pending) < len(albums):
        print(f"Already imported, passed over: {len(albums) - len(pending)}")
        note_end([album for album in albums if album not in pending])
    release, as_is = options.release, options.as_is
    if videos := [file for album in pending for file in sorted(audio_files(album)) if is_video(file)]:
        print(f"\nLeft out, these are videos and not songs ({len(videos)}):", *(f"  {file}" for file in videos), sep="\n")
        records.data(videos=[str(file) for file in videos])
    pending, refused = _unpacked(pending, space)
    damage = {} if options.damaged else find_damage(pending, library_db, keep=not options.dry_run, roots=space.roots)
    if damage:
        # The folders of one release belong together: without the damaged one, another one would stand for the album.
        left = pending if release else list(damage)
        print(f"\nNot imported, damaged ({len(left)}). To import them all the same, use --damaged:")
        for folder in left:
            print(f"  {folder}", *(f"    {name}: {error}" for name, error in damage.get(folder, {}).items()), sep="\n")
            records.progress("skip", folder)
        records.data(skipped=[{"folder": str(folder), "reason": "damaged", "songs": list(damage.get(folder, ()))} for folder in left])
        albums, pending, more_songs = ([folder for folder in some if folder not in left] for some in (albums, pending, more_songs))
        contents = {folder: files for folder, files in contents.items() if Path(folder) not in left}
    pending = [folder for one in pending for folder in space.albums.get(one, [one])]
    folders_read = [strays.read_folder(album) for album in pending]
    # Without --auto the user decides on each match.
    known = discography.releases_of(folders_read, library_db) if options.auto and not release and not as_is and not options.by_tags else {}
    for folder in folders_read:
        folder.release = known.get(folder.path, folder.release)
    if known:
        print(f"\nDownloaded by groovedex, so the release is known ({len(known)}):")
        print("\n".join(f"  {path}" for path in known))
    # --by-tags: each folder has songs of several albums, so none of them is part of one.
    plan = strays.Plan(normal=folders_read) if options.by_tags else strays.plan(
        folders_read, strays.library_albums(library_db, destination), options.force)
    if plan.strays:
        print(f"\nSongs for an album in another folder or in the library ({len(plan.strays)}), imported last:")
        for stray in plan.strays:
            print(f"  {stray.path.name}: {', '.join(track.title for track in stray.tracks)}")
    batches = [(rest, incomplete, "") for group, incomplete in ((plan.normal, False), (plan.incomplete, True))
               if (rest := [folder.path for folder in group if folder.path not in known])]
    batches += [([folder.path], False, known[folder.path]) for folder in (*plan.normal, *plan.incomplete) if folder.path in known]
    # Folders that may be songs of an album with holes, under the name of their single: only
    # MusicBrainz knows the titles of the holes, so they wait until the albums are imported.
    singles: list[strays.Album] = []
    if release and pending:
        # The user chose: the largest folder is that release, and the other ones join it.
        folders = sorted((*plan.normal, *plan.incomplete, *plan.strays), key=lambda f: (-len(f.tracks), str(f.path)))
        plan = strays.Plan(normal=folders[:1], strays=folders[1:])
        batches = [([folders[0].path], False, release)]
    elif not as_is and not options.by_tags and not options.dry_run and not options.force:
        albums_here = [*strays.library_albums(library_db, destination), *plan.normal, *plan.incomplete]
        singles = [folder for folder in plan.normal if folder.path not in known and strays.maybe_songs_of(folder, albums_here)]
        later = {single.path for single in singles}
        batches = [(rest, incomplete, match) for folders, incomplete, match in batches
                   if (rest := [path for path in folders if path not in later])]

    if options.dry_run:
        print(
            "DRY RUN: MusicBrainz matching runs normally against a temporary database; "
            "no file is copied, moved or written.\n"
            "Lyrics, artwork and ReplayGain are skipped, and so are the songs imported last."
        )
        try:
            result_code = max([preview_albums(folders, destination, options.auto, options.fingerprint, options.partial, incomplete, match, as_is, options.by_tags)
                               for folders, incomplete, match in batches], default=0)
        except KeyboardInterrupt:
            print("\nPreview interrupted. Temporary files will be removed.", file=sys.stderr)
            return 130
        print(f"\nPreview finished. Albums checked: {sum(len(folders) for folders, *_ in batches)}.")
        return 1 if result_code or refused else 0

    destination.mkdir(parents=True, exist_ok=True)
    before = follow.places(Library(str(library_db), directory=str(destination)).items())
    had = replaced.read_record(replaced.replaced_dir(library_db)).keys()
    import_started = options.started = time.time()
    config_path = write_config(destination, library_db)
    # beets appends here every album it skipped or imported as-is.
    import_log = library_db.with_suffix(".import.log")
    # The log is appended to on every run: only this run's part is summarized.
    log_start = import_log.stat().st_size if import_log.exists() else 0

    print(f"The source files will be {'moved' if options.move else 'copied'}.")
    if not options.force:
        print("Albums already in the library replace only tracks they have in better quality; "
              f"replaced files go to {library_db.with_suffix('.replaced')} "
              "(use --force to re-import whole albums).")
    print(f"groovedex database: {library_db}")
    print("This database is isolated from your regular beets library. Manage it later with:")
    print(f"  BEETSDIR={data_dir} beet -c {config_path} ls")
    if options.auto:
        print("--auto: strong matches are applied; uncertain albums are skipped.\n")
    else:
        print("Beets will ask you to confirm each MusicBrainz match.\n")

    def log_now() -> str:
        """What beets logged in this run."""
        if not import_log.exists():
            return ""
        with import_log.open(encoding="utf-8", errors="surrogateescape") as log:
            log.seek(log_start)
            return log.read()

    def beets_import(folders: list[Path], release: str = "", **settings) -> int:
        """One beets run: its threaded pipeline reads, fingerprints and looks up the next
        albums while you answer the prompt for the current one."""
        if problem := lacks_space(folders, destination, options.move):
            print(problem, file=sys.stderr)
            for folder in folders:
                records.problem("not imported", folder, problem)
            note_end(folders, failed=True)
            return 1
        settings = {"force": options.force, "partial": options.partial, "as_is": as_is, "by_tags": options.by_tags} | settings
        logged = import_log.stat().st_size if import_log.exists() else 0
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".yaml", prefix="groovedex-run-", delete=False,
        ) as run_config:
            run_config.write(make_config(
                destination, library_db, move=options.move, auto=options.auto or bool(release),
                fingerprint=options.fingerprint, sources=source_of(release)[:1], **settings,
            ))
        try:
            returncode = run_beets(beet_import_command(Path(run_config.name), folders, import_log, release))
        finally:
            Path(run_config.name).unlink(missing_ok=True)
            tidy_log(import_log, logged, folders, options.by_tags)
        note_end(folders, bool(returncode))
        if returncode:
            print(f"Beets exited with code {returncode}.", file=sys.stderr)
            reason = f"beets reported an error (exit code {returncode})"
            # With --force beets keeps no history, so it does not say which ones are in.
            left = [] if options.force else set(not_imported(folders, statefile)) - {folder for folder in folders if Path(records.called(folder)) in skipped_albums(log_now())}
            for folder in sorted(left):
                records.problem("not imported", folder, reason)
            if not left:
                records.problem("step failed", None, reason)
        return int(returncode != 0)

    interrupted, failures = False, int(refused)
    homeless: list[Path] = []
    unanswered: list[Path] = []
    try:
        strays.forget(statefile, more_songs)
        for folders, incomplete, match in batches:
            failures |= beets_import(folders, match, incomplete=incomplete, chosen=bool(match))
        songs: list[tuple[strays.Album, int]] = []
        if singles:
            print(f"\nLooking up whether {len(singles)} folder(s) hold songs that albums lack...", flush=True)
            songs, own_release, unanswered = sort_singles(
                singles, strays.library_albums(library_db, destination), config_path)
            unanswered = [Path(records.called(folder)) for folder in unanswered]
            for folder in unanswered:
                records.problem("service", folder, "MusicBrainz did not say what the album of these songs lacks")
            note_end(unanswered, failed=True)
            if own_release:
                failures |= beets_import(own_release)
        for single, album_id in songs:
            album = next(album for album in strays.library_albums(library_db, destination) if album.id == album_id)
            print(f"\n{single.path.name}: for {album.artist} - {album.name}", flush=True)
            # chosen: title, version and length fit, and the album name differs for sure.
            failures |= beets_import([single.path], album.release, chosen=True, target=album.id)
        for stray in plan.strays:
            # Read again: the album may have been imported just now.
            albums_now = strays.library_albums(library_db, destination)
            album = (next((one for one in albums_now if one.release == (source_of(release)[1] or release)), None) if release
                     else strays.album_for(stray, albums_now))
            if album is None:
                homeless.append(Path(records.called(stray.path)))
                records.progress("skip", stray.path)
                with import_log.open("a", encoding="utf-8", errors="surrogateescape") as log:
                    log.write(f"skip {homeless[-1]}\n")  # `groovedex import --skipped` offers it again.
                continue
            print(f"\n{stray.path.name}: for {album.artist} - {album.name}", flush=True)
            # Never with force: it would replace the whole album by these songs.
            strays.forget(statefile, [stray.path])
            # Copies of its songs are sure. An album that was imported as-is has no release to match: its songs join it as they are.
            # Nor has one from Bandcamp or Discogs: they are asked only if the person gave the link just now.
            known_release = release if source_of(release)[0] else "" if elsewhere(album.release) else album.release
            failures |= beets_import([stray.path], known_release, force=False, partial=True, target=album.id,
                                     chosen=stray.path in known or strays.copies(stray, album), as_is=as_is or not known_release)
        library = Library(str(library_db), directory=str(destination))
        finished = {  # All three run, even if one fails.
            "one folder for each album": gather_albums(config_path, library_db, destination, import_started),
            "the loudness of the albums": level_album_gain(config_path, library_db, destination, import_started),
            "the loudness in the files": write_late_gain(config_path, library, import_started)}
        for step in (step for step, worked in finished.items() if not worked):
            records.problem("step failed", None, f"beets reported an error: {step}")
        if options.force and not failures and import_log.exists():
            skipped = skipped_albums(log_now())
            strays.remember(statefile, [album for album in pending if Path(records.called(album)) not in skipped
                                        and not any(album in path.parents for path in skipped)])
        failures |= not all(finished.values())
    except KeyboardInterrupt:
        interrupted, failures = True, 1
    finally:
        for archive, inside in space.albums.items():  # beets knows the folders, which are gone after this.
            if not not_imported(inside, statefile):
                strays.remember(statefile, [archive])
            strays.forget(statefile, inside)
        _name_zips(open_library(destination, library_db), space, import_started)
        waiting = set(not_imported(albums, statefile))
        strays.write_contents(contents_path(library_db), {
            folder: files for folder, files in contents.items() if Path(folder) not in waiting})
        forget_damage(library_db, (folder for folder in contents if Path(folder) not in waiting))
        unanswered += note_log("\n".join(line for line in log_now().splitlines() if line not in {f"skip {path}" for path in homeless}))
        note_skipped(homeless, "album not in the library")
        records.data(added=albums_added(library_db, destination, import_started))

    if interrupted:
        print("\nInterrupted. The albums imported so far stay in the library; run the same "
              "command again to import the rest.")
    else:
        print(f"\nFinished. Albums attempted: {len(albums)}{'; beets reported an error' if failures else ''}.")
    print(f"Organized library: {destination}")
    if import_log.exists():
        stray_paths = {records.called(stray.path) for stray in (*plan.strays, *singles)}
        # Songs that joined their album are no duplicates, though beets logs them so.
        print("\n".join(import_log_summary("\n".join(
            line for line in log_now().splitlines()
            if not (line.startswith("duplicate-keep ") and line.partition(" ")[2] in stray_paths)
            and not set(skipped_albums(line)) & set(unanswered)), *sources)))
    if unanswered:
        print(f"\nNot imported, MusicBrainz did not answer: run the import again later ({len(unanswered)}):")
        print("\n".join(f"  {path}" for path in unanswered))
    if homeless:
        print(f"\nNot imported, the album of these songs is not in the library yet ({len(homeless)}):")
        print("\n".join(f"  {path}" for path in homeless))
    if downloading:
        print(f"\nNot imported, still downloading ({len(downloading)}):")
        print("\n".join(f"  {album}" for album in downloading))
    print(f"Full log: {import_log}. Run `groovedex import --skipped` to choose matches for the skipped albums.")

    from . import listens  # They need this module.
    from .edit import set_again
    if not set_again(destination, library_db):
        failures = True
    listens.count(destination, library_db)  # Before the smart playlists.
    # Taken out by the import. On another disk than the library, their inode may belong to a new file by now.
    out = {destination / entry["path"] for name, entry in replaced.read_record(replaced.replaced_dir(library_db)).items() if name not in had}
    moves = follow.changes({inode: path for inode, path in before.items() if path not in out},
                           Library(str(library_db), directory=str(destination)).items())
    code = finish_new_tracks(options, destination, library_db, config_path, data_dir, import_started,
                             interrupted=interrupted, failed=bool(failures or unanswered), moves=moves)
    if code != 130 and user_setting("clear_downloads") == "yes" and user_setting("slskd_key"):  # Last: the check says which songs are suspect.
        from .inbox import clear_after_import  # It needs this module.
        clear_after_import(destination, library_db, [source.expanduser().resolve() for source in user_sources()])
    return code

