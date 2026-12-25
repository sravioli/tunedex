"""`groovedex dedupe`: of two albums of an artist where one holds every track of the other (a
standard edition next to its deluxe edition), remove one."""

from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

from beets.library import Library

from beetsplug.quality_upgrade import quality

from . import ask, fingerprint, records
from .albums import remove_albums
from .check import largest_overlaps
from .config import Failed
from .importer import lock_library
from .playlist import title_key
from .replaced import replaced_dir
from .text import version_kind


def release_total(items) -> int:
    """Tracks of the album's release, by its tags: a deluxe release has more than the standard one."""
    return max((item.albumtotal or 0 for item in items), default=0)


def redundant_albums(albums: dict, keep: str | None = None, prefer: str = "deluxe",
                     compare=None, looked_at=lambda key, done, total: None, only: set | None = None) -> list[tuple[object, object, list[str], list[str]]]:
    """(album to remove, album kept, reasons not to remove it, titles lost with it) for `albums`
    (key: (name, album artist, items)), for each album whose titles are all in a larger one.

    prefer "deluxe" removes the smaller album, so nothing is lost. prefer "standard" removes
    the album of the larger release (the deluxe edition) and loses its bonus tracks. With
    keep (a text.VERSIONS kind), a version of a song the kept album lacks is a reason. With
    compare (fingerprint.similarity), so is a track that sounds like none of the kept copies
    of its title: another song (a live take, a remix) under the same title. only: look at these albums alone.
    """
    titles = {key: (artist.casefold(), {title_key(item.title) for item in items})
              for key, (_, artist, items) in albums.items()}
    redundant: dict = {}
    overlaps = sorted(largest_overlaps(titles).items())
    for number, (key, (other, _)) in enumerate(overlaps, 1):
        looked_at(key, number, len(overlaps))
        if not titles[key][1] <= titles[other][1]:
            continue
        remove, kept = key, other
        if prefer == "standard" and release_total(albums[other][2]) > release_total(albums[key][2]):
            remove, kept = other, key
        if only is not None and remove not in only:
            continue
        removed_items, kept_items = albums[remove][2], albums[kept][2]
        reasons = []
        for album in (remove, kept):
            name, _, items = albums[album]
            if len(items) < (total := release_total(items)):
                reasons.append(f"{name} is incomplete ({len(items)} of {total} tracks)")
        best_kept: dict[str, tuple] = {}
        for item in kept_items:
            best_kept[title_key(item.title)] = max(best_kept.get(title_key(item.title), quality(item)), quality(item))
        better = sorted({item.title for item in removed_items
                         if title_key(item.title) in best_kept and quality(item) > best_kept[title_key(item.title)]})
        if better:
            reasons.append(f"its copy is better quality: {', '.join(better)}")
        if keep:
            kept_versions = {title_key(item.title) for item in kept_items
                             if version_kind(item.title, item.trackdisambig) == keep}
            only_here = sorted({item.title for item in removed_items
                                if version_kind(item.title, item.trackdisambig) == keep
                                and title_key(item.title) not in kept_versions})
            if only_here:
                reasons.append(f"only it has the {keep} version of: {', '.join(only_here)}")
        if compare:
            different = []
            for item in removed_items:
                copies = [kept_item for kept_item in kept_items if title_key(kept_item.title) == title_key(item.title)]
                scores = [compare(Path(os.fsdecode(item.path)), Path(os.fsdecode(kept_item.path))) for kept_item in copies]
                if copies and None not in scores and max(scores) < fingerprint.SAME_SONG:
                    different.append(item.title)
            if different:
                reasons.append(f"its audio is another song than the kept copy: {', '.join(sorted(different))}")
        lost = sorted({item.title for item in removed_items if title_key(item.title) not in titles[kept][1]})
        # prefer "standard" finds a deluxe edition once for each smaller album.
        if remove not in redundant or (len(reasons), len(lost)) < tuple(map(len, redundant[remove][2:])):
            redundant[remove] = (remove, kept, reasons, lost)
    return list(redundant.values())


def with_a_copy(rows: list, albums: dict) -> tuple[list, list]:
    """Split the rows of redundant_albums that are to be removed: those whose songs stay in an album that
    is not removed itself, and the others. `lost` titles are known to go."""
    titles = {key: {title_key(item.title) for item in items} for key, (_, _, items) in albums.items()}
    chosen, dropped = {row[0]: row for row in rows}, []

    def stays(key) -> bool:
        seen, end = {key}, chosen[key][1]
        while end in chosen and end not in seen:
            seen.add(end)
            end = chosen[end][1]
        return end not in seen and titles[key] - {title_key(title) for title in chosen[key][3]} <= titles[end]
    # One at a time: that this one stays may be enough for the others.
    while (gone := next((key for key in chosen if not stays(key)), None)) is not None:
        dropped.append(chosen.pop(gone))
    return list(chosen.values()), dropped


def quality_text(items: list) -> str:
    return quality_of((item.bitdepth or 0, item.samplerate or 0, item.format) for item in items)


def quality_of(kinds) -> str:
    """"24/96" for lossless albums, "24/96, 16/44.1" for mixed ones, "MP3" for lossy ones. The quality of most songs is first. `kinds`: (bits, rate, format)."""
    names = Counter(f"{bits}/{rate / 1000:g}" if bits else kind for bits, rate, kind in sorted(kinds, reverse=True))
    return ", ".join(name for name, _ in names.most_common())  # As many of each: the best is first.


def row_data(library: Library, albums: dict, row: tuple) -> dict:
    """A row of redundant_albums for programs. `kept` of a song: how good the copy in the kept album is, if it has one."""
    def shown(key: int) -> dict:
        album, items = library.get_album(key), albums[key][2]
        return {"id": key, "folder": str(items[0].filepath.parent), "artist": album.albumartist, "album": album.album,
                "year": album.original_year or album.year or 0, "tracks": len(items)}
    key, kept, reasons, lost = row
    there = {title_key(item.title): quality_text([item]) for item in albums[kept][2]}
    songs = [{"title": item.title, "quality": quality_text([item]), "kept": there.get(title_key(item.title), "")}
             for item in sorted(albums[key][2], key=lambda item: (item.disc or 1, item.track or 0))]
    return shown(key) | {"kept": shown(kept), "reasons": reasons, "lost": lost, "songs": songs}


def run(library: Path, library_db: Path, data_dir: Path, *, dry_run: bool, force: bool, yes: bool,
        keep: str | None = None, prefer: str = "deluxe", fingerprints: bool = True, only: list[Path] | None = None) -> int:
    """`only`: these of the albums that a search finds."""
    if not yes and not dry_run:
        ask.need("use --yes, or --dry-run to only list the albums")
    lock = lock_library(library, library_db, data_dir)  # noqa: F841 (held until this process exits)
    beets_library = Library(str(library_db), directory=str(library))
    albums = {album.id: (f"{album.albumartist} - {album.album}", album.albumartist, list(album.items()))
              for album in beets_library.albums()}
    remove, refused = [], []
    chosen = {folder.expanduser().resolve() for folder in only or []}
    keys = {key: folders for key, (_, _, items) in albums.items() if (folders := {item.filepath.parent.resolve() for item in items} & chosen)}
    rows = redundant_albums(albums, keep, prefer, fingerprint.similarity if fingerprints else None,
                            lambda key, done, total: records.progress("album", albums[key][2][0].filepath.parent, done, total),
                            set(keys) if only else None)
    if gone := chosen - {folder for row in rows for folder in keys.get(row[0], ())}:
        raise Failed(f"no longer a duplicate, look for duplicate albums again: {', '.join(sorted(map(str, gone)))}")
    if only and not force and (reason := next((f"{albums[row[0]][0]}: {'; '.join(row[2])}" for row in rows if row[2]), "")):
        raise Failed(f"nothing removed, as there is a reason to keep {reason}. --force removes it anyway")
    dropped = with_a_copy([row for row in rows if force or not row[2]], albums)[1]
    if only and dropped:
        raise Failed("nothing removed: these albums hold the same songs, keep one of them")
    for row in rows:
        key, kept, reasons, lost = row
        line = f"  {albums[key][0]} ({len(albums[key][2])} tracks), keeping {albums[kept][0]}"
        if lost:
            line += f"\n    loses the tracks only it has: {', '.join(lost)}"
        if row in dropped:
            refused.append(f"{line}\n    kept: the album with its songs is removed too")
        elif reasons and not force:
            refused.append(f"{line}\n    kept: {'; '.join(reasons)}")
        else:
            remove.append((key, line + (f"\n    --force: {'; '.join(reasons)}" if reasons else "")))
    folders = {key: str(albums[key][2][0].filepath.parent) for key, _ in remove}
    records.data(dry_run=dry_run, albums=[row_data(beets_library, albums, row) for row in rows])
    if refused:
        print(f"Not removed{'' if force else ', run with --force to remove them anyway'} ({len(refused)}):", *refused, sep="\n")
    if not remove:
        print("No album to remove." if not refused else "")
        return 0
    replaced = replaced_dir(library_db)
    print(f"{'Would remove' if dry_run else 'To remove'} ({len(remove)}):", *(line for _, line in remove), sep="\n")
    if dry_run:
        records.data(removed=list(folders.values()))
        return 0
    if not yes:
        ask.confirm(f"Remove {len(remove)} album(s)? Their files go to {replaced}", "use --yes", "Nothing removed.")
    failed = remove_albums(library, library_db, [key for key, _ in remove])
    records.data(removed=[folder for key, folder in folders.items() if key not in failed])
    for key in failed:
        print(f"Could not remove {albums[key][0]}.", file=sys.stderr)
    print(f"\nRemoved {len(remove) - len(failed)} album(s). Their files are in {replaced}: delete them when sure.")
    return 1 if failed else 0
