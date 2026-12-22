"""Replace library tracks with better-quality copies, keeping the old files.

beets' `duplicate_action: upgrade` compares the tracks of a duplicate album one
by one, but by bitrate only: a 320 kbps MP3 can then replace a FLAC that
compresses well, and two equal FLACs can replace each other. This plugin ranks
lossless above lossy, then bit depth, then sample rate; bitrate counts only
between lossy copies. A lossless copy that is probably fake (upsampled, or made
from a lossy file: tunedex/spectrum.py) ranks below every other lossless one.
Among genuine ones, a vinyl rip ranks below every digital copy: its sample rate
says nothing about the sound. A vinyl rip is known by its folder name or MEDIA tag,
and the library remembers it in the `vinyl` field.
A track is replaced only when the new copy is strictly better.

With `quality_upgrade.target`, an album ID, the import joins that library album,
and no other of the same name (tunedex uses it for songs that fill a hole).

Replaced files are moved to `quality_upgrade.replaced_dir` (same
relative path as in the library) instead of being deleted.

The plugin turns on `duplicate_action: upgrade` itself, only after its patch is
in place: if it fails to load, beets keeps the configured action (skip).

With `quality_upgrade.keep_all` (tunedex import --force), the plugin changes no
duplicate handling: beets removes the old albums, and the plugin moves every
removed file to `replaced_dir` instead of letting beets delete it.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from beets import config
from beets.importer import tasks
from beets.plugins import BeetsPlugin

from tunedex.spectrum import Verdicts
from tunedex.strays import Track, other_songs

LOSSLESS = {"FLAC", "ALAC", "APE", "WavPack", "AIFF", "WAVE", "DSD Stream File"}
VINYL = re.compile(r"\bvinyl\b|\bneedle.?drop\b", re.IGNORECASE)


def is_vinyl_rip(item) -> bool:
    """By the tags and the folder (or, for a disc folder, its parent) of a file not imported yet."""
    folders = Path(os.fsdecode(item.path)).parts[-3:-1]
    return bool(VINYL.search("\n".join((*folders, item.media or ""))))


def is_other_album(task, album) -> bool:
    """Whether a library album of the same artist and name is another one (Weezer has several)."""
    group, album_group = task.chosen_info().get("mb_releasegroupid"), album.mb_releasegroupid
    if group and album_group:
        return group != album_group
    return other_songs(*([Track(item.disc or 1, item.track, 0, item.title) for item in items]
                         for items in (task.imported_items(), album.items())))


def quality(item) -> tuple[int, int, int, int]:
    if item.format in LOSSLESS:
        return (1, item.bitdepth or 0, item.samplerate or 0, 0)
    return (0, 0, 0, item.bitrate or 0)


class QualityUpgradePlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        self.config.add({"replaced_dir": "", "keep_all": False, "verdicts": "", "target": 0})
        self.superseded: set[bytes] = set()
        self.keep_all = self.config["keep_all"].get(bool)
        self.register_listener("item_removed", self.keep_replaced_file)
        self.register_listener("import_task_created", self.mark_vinyl)
        self.limit_duplicates(self.config["target"].get(int))
        if self.keep_all:
            return
        # Internal beets API (2.15): fail loudly rather than upgrade by bitrate.
        if not (hasattr(tasks, "resolve_upgrade") and hasattr(tasks, "_item_dup_key")):
            raise RuntimeError("this beets version changed duplicate upgrades; update quality_upgrade")
        tasks.resolve_upgrade = self.resolve_upgrade
        config["import"]["duplicate_action"] = "upgrade"

    def limit_duplicates(self, target: int) -> None:
        """Patch what beets takes for the same album: only `target` if set, else no other album of that name."""
        beets_find_duplicates = tasks.ImportTask.find_duplicates  # Fails loudly if beets renames it.

        def find_duplicates(task, lib):
            if target:
                return [album] if (album := lib.get_album(target)) else []
            return [album for album in beets_find_duplicates(task, lib) if not is_other_album(task, album)]
        tasks.ImportTask.find_duplicates = find_duplicates

    def mark_vinyl(self, session, task) -> None:
        for item in task.items:
            if is_vinyl_rip(item):
                item["vinyl"] = "yes"

    def resolve_upgrade(self, new_items, old_items, keys):
        """Same contract as beets.importer.tasks.resolve_upgrade, ranked by quality()."""
        verdicts = Verdicts(Path(self.config["verdicts"].as_str()))

        def rank(item, fake=None):
            if fake is None:
                fake = item.format in LOSSLESS and bool(verdicts.notes(Path(item.filepath)))
            lossless, *numbers = quality(item)
            return (lossless, not fake, not item.get("vinyl"), *numbers)

        by_key: dict[tuple, list] = {}
        for item in old_items:
            by_key.setdefault(tasks._item_dup_key(item, keys), []).append(item)
        kept, superseded = [], []
        for new in new_items:
            old_group = by_key.get(tasks._item_dup_key(new, keys))
            if old_group is None:
                kept.append(new)
            # The new copy is analyzed only if it can win: it takes a second or two.
            elif (best := max(map(rank, old_group))) < rank(new, fake=False) and rank(new) > best:
                kept.append(new)
                superseded.extend(old_group)
        # Only files beets then removes reach keep_replaced_file.
        self.superseded.update(item.path for item in superseded)
        return kept, superseded

    def keep_replaced_file(self, item) -> None:
        """Runs before beets deletes a removed file; beets' delete is then a no-op."""
        if not self.keep_all and item.path not in self.superseded:
            return
        self.superseded.discard(item.path)
        source = Path(item.filepath)
        folder = self.config["replaced_dir"].as_str()
        if not folder or not source.exists():
            return
        library = Path(config["directory"].as_filename())
        try:
            relative = source.relative_to(library)
        except ValueError:
            relative = Path(source.name)
        target = Path(folder).expanduser() / relative
        stem, number = target.stem, 1
        while target.exists():
            target = target.with_stem(f"{stem}.{number}")
            number += 1
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(source, target)
        self._log.info("kept the replaced file in {}", target)
