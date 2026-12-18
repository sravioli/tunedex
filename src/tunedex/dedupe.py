"""`tunedex dedupe`: of two albums of an artist where one holds every track of the other (a
standard edition next to its deluxe edition), remove one."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from beets.library import Library

from beetsplug.quality_upgrade import quality

from . import fingerprint
from .check import largest_overlaps
from .config import BEET, make_config, run_beets
from .importer import wait_for_lock
from .playlist import title_key
from .text import version_kind

PREFERENCES = ("deluxe", "standard")


def release_total(items) -> int:
    """Tracks of the album's release, by its tags: a deluxe release has more than the standard one."""
    return max((item.albumtotal or 0 for item in items), default=0)


def redundant_albums(albums: dict, keep: str | None = None, prefer: str = "deluxe",
                     compare=None) -> list[tuple[object, object, list[str], list[str]]]:
    """(album to remove, album kept, reasons not to remove it, titles lost with it) for `albums`
    (key: (name, album artist, items)), for each album whose titles are all in a larger one.

    prefer "deluxe" removes the smaller album, so nothing is lost. prefer "standard" removes
    the album of the larger release (the deluxe edition) and loses its bonus tracks. With
    keep (a text.VERSIONS kind), a version of a song the kept album lacks is a reason. With
    compare (fingerprint.similarity), so is a track that sounds like none of the kept copies
    of its title: another song (a live take, a remix) under the same title.
    """
    titles = {key: (artist.casefold(), {title_key(item.title) for item in items})
              for key, (_, artist, items) in albums.items()}
    redundant = []
    for key, (other, _) in sorted(largest_overlaps(titles).items()):
        if not titles[key][1] <= titles[other][1]:
            continue
        remove, kept = key, other
        if prefer == "standard" and release_total(albums[other][2]) > release_total(albums[key][2]):
            remove, kept = other, key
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
        redundant.append((remove, kept, reasons, lost))
    return redundant


def confirm(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:  # No terminal (e.g. a script): never remove without an answer.
        return False


def run(library: Path, library_db: Path, data_dir: Path, *, dry_run: bool, force: bool, yes: bool,
        keep: str | None = None, prefer: str = "deluxe", fingerprints: bool = True) -> int:
    lock = wait_for_lock(data_dir)  # noqa: F841 (held until this process exits)
    beets_library = Library(str(library_db), directory=str(library))
    albums = {album.id: (f"{album.albumartist} - {album.album}", album.albumartist, list(album.items()))
              for album in beets_library.albums()}
    remove, refused = [], []
    for key, kept, reasons, lost in redundant_albums(albums, keep, prefer,
                                                       fingerprint.similarity if fingerprints else None):
        line = f"  {albums[key][0]} ({len(albums[key][2])} tracks), keeping {albums[kept][0]}"
        if lost:
            line += f"\n    loses the tracks only it has: {', '.join(lost)}"
        if reasons and not force:
            refused.append(f"{line}\n    kept: {'; '.join(reasons)}")
        else:
            remove.append((key, line + (f"\n    --force: {'; '.join(reasons)}" if reasons else "")))
    if refused:
        print(f"Not removed, run with --force to remove them anyway ({len(refused)}):", *refused, sep="\n")
    if not remove:
        print("No album to remove." if not refused else "")
        return 0
    replaced = library_db.with_suffix(".replaced")
    print(f"{'Would remove' if dry_run else 'To remove'} ({len(remove)}):", *(line for _, line in remove), sep="\n")
    if dry_run:
        return 0
    if not yes and not confirm(f"Remove {len(remove)} album(s)? Their files go to {replaced}"):
        print("Nothing removed.")
        return 1
    with tempfile.TemporaryDirectory(prefix="tunedex-dedupe-") as temp_name:
        config_path = Path(temp_name) / "beets.yaml"
        # force: quality_upgrade keep_all moves every removed file to `replaced` instead of deleting it.
        config_path.write_text(make_config(library, library_db, force=True), encoding="utf-8")
        failed = 0
        for key, _ in remove:
            # -p: only quality_upgrade, which keeps the files; -f: already confirmed above.
            if run_beets([*BEET, "-c", str(config_path), "-p", "quality_upgrade",
                          "remove", "-a", "-d", "-f", f"id:{key}"]):
                print(f"Could not remove {albums[key][0]}.", file=sys.stderr)
                failed += 1
    print(f"\nRemoved {len(remove) - failed} album(s). Their files are in {replaced}: delete them when sure.")
    return 1 if failed else 0
