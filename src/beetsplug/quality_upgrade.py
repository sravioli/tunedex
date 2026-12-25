"""Replace library tracks with better-quality copies, keeping the old files.

beets' `duplicate_action: upgrade` compares the tracks of a duplicate album one
by one, but by bitrate only: a 320 kbps MP3 can then replace a FLAC that
compresses well, and two equal FLACs can replace each other. This plugin ranks
lossless above lossy, then bit depth, then sample rate; bitrate counts only
between lossy copies. A lossless copy that is probably fake (upsampled, or made
from a lossy file: groovedex/spectrum.py) ranks below every other lossless one.
Among genuine ones, a vinyl rip ranks below every digital copy: its sample rate
says nothing about the sound. A vinyl rip is known by its folder name or MEDIA tag,
and the library remembers it in the `vinyl` field.
A track is replaced only when the new copy is strictly better.

With `quality_upgrade.target`, an album ID, the import joins that library album,
and no other of the same name (groovedex uses it for songs that fill a hole).

Replaced files are moved to `quality_upgrade.replaced_dir` (same
relative path as in the library) instead of being deleted.

The plugin turns on `duplicate_action: upgrade` (`remove` with keep_all) itself, only after
its patch is in place: if it fails to load, beets keeps the configured action (skip).

With `quality_upgrade.keep_all` (groovedex import --force), beets removes the old
albums, and the plugin moves every removed file to `replaced_dir` instead of
letting beets delete it. Only a second folder of an album of the same run is
compared track by track: it must not replace what came a moment ago.

Tracks whose file is outside the library come from an import that was cut off
before it copied them: they count as absent, or the album could never be completed.
"""

from __future__ import annotations

import os
import re
import time
from collections import Counter
from pathlib import Path

from beets import config
from beets.importer import tasks
from beets.plugins import BeetsPlugin

from groovedex.fields import MARKS, edits, original
from groovedex.playlist import title_key
from groovedex.replaced import keep
from groovedex.spectrum import Verdicts
from groovedex.strays import Track, other_songs

LOSSLESS = {"FLAC", "ALAC", "APE", "WavPack", "AIFF", "WAVE", "DSD Stream File"}
VINYL = re.compile(r"\bvinyl\b|\bneedle.?drop\b", re.IGNORECASE)


def is_vinyl_rip(item) -> bool:
    """By the tags and the folder (or, for a disc folder, its parent) of a file not imported yet."""
    folders = Path(os.fsdecode(item.path)).parts[-3:-1]
    return bool(VINYL.search("\n".join((*folders, item.media or ""))))


def in_library(item) -> bool:
    return Path(item.filepath).is_relative_to(config["directory"].as_filename())


def is_other_album(task, album) -> bool:
    """Whether a library album of the same artist and name is another one (Weezer has several)."""
    group, album_group = task.chosen_info().get("mb_releasegroupid"), album.mb_releasegroupid
    if group and album_group:
        return group != album_group
    return other_songs(*([Track(item.disc or 1, item.track, 0, item.title) for item in items]
                         for items in (task.imported_items(), album.items())))


def renamed(task, lib) -> list:
    """The albums that had the artist and name of this one until a person changed them (groovedex/edit.py)."""
    info = task.chosen_info()
    wanted = [str(info.get(field) or "").casefold() for field in ("albumartist" if "albumartist" in info else "artist", "album")]
    ids = {item.album_id for item in lib.items() if {"album", "albumartist"} & edits(item).keys()
           and [str(original(item, field) or "").casefold() for field in ("albumartist", "album")] == wanted}
    paths = {item.path for item in task.items}
    return [album for album in map(lib.get_album, ids - {None}) if not {item.path for item in album.items()} <= paths]


def hand_on(old_items, new_items) -> None:
    """Give the marks, changes by hand and plays of the old copies to the new ones."""
    for old in old_items:
        given = {name: old[name] for name in (*MARKS, "plays", "last_played") if old.get(name) is not None}
        same = [new for new in new_items if title_key(new.title) == title_key(original(old, "title"))]
        same = [new for new in same if (new.disc or 1, new.track) == (original(old, "disc") or 1, original(old, "track"))] or same[:1]
        if given and same:
            same[0].update(given)
            same[0].store()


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
        self.added: set[int] = set()  # The albums of this run.
        self.stale: set[int] = set()  # The items that an earlier run did not copy.
        self.register_listener("item_removed", self.keep_replaced_file)
        self.register_listener("import_task_created", self.mark_vinyl)
        self.limit_duplicates(self.config["target"].get(int))
        self.follow_moves()
        # Internal beets API (2.15): fail loudly rather than upgrade by bitrate.
        if not (hasattr(tasks, "resolve_upgrade") and hasattr(tasks, "_item_dup_key")):
            raise RuntimeError("this beets version changed duplicate upgrades; update quality_upgrade")
        tasks.resolve_upgrade = self.resolve_upgrade
        config["import"]["duplicate_action"] = "remove" if self.keep_all else "upgrade"

    def limit_duplicates(self, target: int) -> None:
        """Patch what beets takes for the same album: only `target` if set, else no other album of that name."""
        beets_find_duplicates = tasks.ImportTask.find_duplicates  # Fails loudly if beets renames it.

        def find_duplicates(task, lib):
            if target:
                return [album] if (album := lib.get_album(target)) else []
            found = beets_find_duplicates(task, lib)
            found += [album for album in renamed(task, lib) if album.id not in {one.id for one in found}]
            found = [album for album in found if not is_other_album(task, album)]
            if self.keep_all:
                recent = [album for album in found if album.id in self.added]
                if task.duplicate_action is tasks.DuplicateAction.REMOVE:  # beets asks again, to delete them.
                    return [album for album in found if album not in recent]
                config["import"]["duplicate_action"] = "upgrade" if recent else "remove"
                found = recent or found
            return found

        def find_and_mark(task, lib):
            found = find_duplicates(task, lib)
            self.stale.update(item.id for album in found if album.id not in self.added
                              for item in album.items() if not in_library(item))
            return found
        tasks.ImportTask.find_duplicates = find_and_mark

    def follow_moves(self) -> None:
        """beets picks the superseded items of an album of the same run before their files are copied:
        their paths are those of the source by then, and the user's own files would be moved away."""
        add, remove = tasks.ImportTask.add, tasks.ImportTask._remove_upgrade_duplicates
        remove_duplicates = tasks.ImportTask.remove_duplicates
        finalize, manipulate = tasks.ImportTask.finalize, tasks.ImportTask.manipulate_files

        def cut_off(task) -> list:
            """The songs of the task that an earlier import had in the database, but did not copy."""
            return [item for item in task.imported_items() if task.replaced_items[item] and not in_library(item)]

        def add_and_remember(task, lib):
            add(task, lib)
            self.added.add(task.album.id)
            # beets keeps the date of a file that it knows. A song that was not copied then comes into the library now:
            # with the old date, groovedex would take it for an old one, and get no lyrics for it.
            for item in cut_off(task):
                item.added = task.album.added = time.time()
                item.store()
                task.album.store(inherit=False)

        def remove_moved(task, lib):
            new = task.imported_items()
            ids = {item.id for item in new}  # SQLite gives the ID of a removed row to the next one.
            task._upgrade_superseded = [item for item in task._upgrade_superseded or [] if item.id not in ids and lib.get_item(item.id)]
            for item in task._upgrade_superseded:
                self.superseded.discard(item.path)
                item.load()
                self.superseded.add(item.path)
            hand_on(task._upgrade_superseded, new)
            remove(task, lib)

        def remove_all(task, lib):
            if task._upgrade_superseded is None:  # --force: whole albums.
                hand_on([item for album in task.find_duplicates(lib) for item in album.items()], task.imported_items())
            remove_duplicates(task, lib)

        def clear_and_manipulate(task, session, *arguments, **options):
            # Without a stale one too: beets calls an album no duplicate if none of its songs was copied.
            if self.stale or cut_off(task):
                self.clear_cut_off(task.imported_items(), session.lib)
            manipulate(task, session, *arguments, **options)

        def finalize_and_record(task, session):
            finalize(task, session)
            # Nothing in it was better: it is done, and not an album without a sure match, to be offered again.
            if task.duplicate_action is tasks.DuplicateAction.SKIP and session.config["incremental"]:
                task.save_history()
        tasks.ImportTask.add, tasks.ImportTask._remove_upgrade_duplicates = add_and_remember, remove_moved
        tasks.ImportTask.remove_duplicates = remove_all
        tasks.ImportTask.finalize, tasks.ImportTask.manipulate_files = finalize_and_record, clear_and_manipulate

    def clear_cut_off(self, new, lib) -> None:
        """The import that was cut off may have left half a file where a new one goes."""
        known = {item.path for item in lib.items()}
        for item in new:
            path = Path(os.fsdecode(item.destination()))
            if path.is_file() and os.fsencode(path) not in known:
                keep(path, Path(config["directory"].as_filename()), Path(self.config["replaced_dir"].as_str()).expanduser())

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

        def dup_key(item) -> tuple:  # A new copy has the tags from before a change by hand.
            return tasks._item_dup_key({key: original(item, key) for key in keys}, keys)

        # An album may have two songs of the same title ("Intro"): then the track number tells them apart.
        counts = [Counter(map(dup_key, items)) for items in (new_items, old_items)]

        def song(item) -> tuple:
            key = dup_key(item)
            return (key, original(item, "disc") or 1, original(item, "track")) if max(count[key] for count in counts) > 1 else (key,)

        by_key: dict[tuple, list] = {}
        for item in old_items:
            by_key.setdefault(song(item), []).append(item)
        kept, superseded = [], []
        for new in new_items:
            old_group = by_key.get(song(new))
            if old_group is None:
                kept.append(new)
            elif all(item.id in self.stale for item in old_group):
                kept.append(new)
                superseded.extend(old_group)
            # The new copy is analyzed only if it can win: it takes a second or two.
            elif (best := max(rank(item) for item in old_group if item.id not in self.stale)) < rank(new, fake=False) and rank(new) > best:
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
        if not folder or not source.exists() or not in_library(item):  # beets deletes nothing outside the library.
            return
        target = keep(source, Path(config["directory"].as_filename()), Path(folder).expanduser(), item)
        self._log.info("kept the replaced file in {}", target)
