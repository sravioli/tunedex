"""`tunedex dedupe`: remove the albums whose tracks are all in a larger album of the same artist."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from beets.library import Library
from beetsplug.quality_upgrade import quality

from .check import largest_overlaps
from .config import BEET, make_config, run_beets
from .importer import wait_for_lock
from .playlist import title_key
from .text import is_clean


def redundant_albums(albums: dict, keep_explicit: bool = False) -> list[tuple[object, object, list[str]]]:
    """(album, larger album holding all its titles, reasons not to remove it) for `albums`
    (key: (name, album artist, items)). Without a reason, the album can go. With
    keep_explicit, the explicit version of a song the larger album has only clean is one."""
    titles = {key: (artist.casefold(), {title_key(item.title) for item in items})
              for key, (_, artist, items) in albums.items()}
    redundant = []
    for key, (other, shared) in sorted(largest_overlaps(titles).items()):
        if not titles[key][1] <= titles[other][1]:
            continue
        reasons = []
        for album in (key, other):
            name, _, items = albums[album]
            total = max(item.albumtotal or 0 for item in items)
            if len(items) < total:
                reasons.append(f"{name} is incomplete ({len(items)} of {total} tracks)")
        best_kept = {}
        for item in albums[other][2]:
            best_kept[title_key(item.title)] = max(best_kept.get(title_key(item.title), quality(item)), quality(item))
        better = sorted({item.title for item in albums[key][2] if quality(item) > best_kept[title_key(item.title)]})
        if better:
            reasons.append(f"its copy is better quality: {', '.join(better)}")
        if keep_explicit:
            clean_kept = {title_key(item.title) for item in albums[other][2] if is_clean(item.title)}
            explicit_kept = {title_key(item.title) for item in albums[other][2] if not is_clean(item.title)}
            explicit = sorted({item.title for item in albums[key][2] if not is_clean(item.title)
                               and title_key(item.title) in clean_kept - explicit_kept})
            if explicit:
                reasons.append(f"its version is explicit, the other one clean: {', '.join(explicit)}")
        redundant.append((key, other, reasons))
    return redundant


def confirm(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:  # No terminal (e.g. a script): never remove without an answer.
        return False


def run(library: Path, library_db: Path, data_dir: Path, *, dry_run: bool, force: bool, yes: bool,
        keep_explicit: bool = False) -> int:
    lock = wait_for_lock(data_dir)  # noqa: F841 (held until this process exits)
    beets_library = Library(str(library_db), directory=str(library))
    albums = {album.id: (f"{album.albumartist} - {album.album}", album.albumartist, list(album.items()))
              for album in beets_library.albums()}
    remove, refused = [], []
    for key, other, reasons in redundant_albums(albums, keep_explicit):
        line = f"  {albums[key][0]} ({len(albums[key][2])} tracks): all in {albums[other][0]}"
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
