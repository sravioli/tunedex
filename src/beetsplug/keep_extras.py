"""Keep what lies beside the songs: booklets, logs and cue sheets.

An import copies them into the folder of the album, and the album remembers their names in its field `extras`
(groovedex/fields.py). When beets moves the songs to another folder, they follow. When a better copy or `--force` takes all
songs of an album out, the album that takes its place gets them. groovedex/replaced.py does the same for a removal.

beets-filetote does more, but ends the import on a disk without reflinks.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from beets import config
from beets.plugins import BeetsPlugin

from groovedex.fields import extras
from groovedex.replaced import free_name, move_extras, set_extras
from groovedex.scan import DISC_FOLDER, EXTRAS, PICTURE_EXTRAS, PICTURE_FOLDERS


def lying_beside(top: Path, songs: list[Path]) -> list[tuple[Path, str]]:
    """The files that belong to the album of these songs in the source folder `top`, with their names from its folder on."""
    folders = dict.fromkeys(song.parent for song in songs if song.is_relative_to(top))
    # The booklet of "CD 1" and "CD 2" lies above them.
    folders |= dict.fromkeys(folder.parent for folder in folders if DISC_FOLDER.match(folder.name) and folder != top)
    found = []
    for folder in folders:
        for path in sorted(folder.iterdir()):
            if path.name.startswith(".") or path.is_symlink():
                continue
            if path.is_file() and path.suffix.lower() in EXTRAS:
                found.append((path, path.name))
            elif path.is_dir() and path.name.lower() in PICTURE_FOLDERS:
                found += [(file, str(file.relative_to(folder))) for file in sorted(path.rglob("*"))
                          if file.suffix.lower() in PICTURE_EXTRAS and file.is_file() and not file.is_symlink() and not file.name.startswith(".")]
    return found


class KeepExtrasPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        self.left: dict[int, tuple[Path, list[str]]] = {}  # By album that lost a song: its folder, and what came along with it.
        self.register_listener("item_removed", self.remember)
        self.register_listener("import_task_files", self.bring)
        self.register_listener("item_moved", self.follow)

    @staticmethod
    def ours(path: Path) -> bool:
        return path.is_relative_to(config["directory"].as_filename())

    def remember(self, item) -> None:
        if self.ours(item.filepath) and (album := item.get_album()) and (names := extras(album)):
            self.left[album.id] = item.filepath.parent, names

    def bring(self, session, task) -> None:
        left, self.left = self.left, {}
        # Without `toppath` the songs are those of the library: a rematch.
        if not task.toppath or not task.is_album or not (album := session.lib.get_album(task.album.id)):
            return
        target, names = Path(os.fsdecode(album.item_dir())), extras(album)
        try:
            for number, (folder, old) in left.items():
                if not session.lib.get_album(number):
                    names += move_extras(folder, target, old)
            if not task.is_grouped:  # Whose log would it be?
                self.copy(task, target, names)
        except OSError as exc:  # The songs are in: that counts.
            self._log.warning("not all booklets and logs came along: {}", exc)
        set_extras(album, list(dict.fromkeys(names)))
        task.album.load()

    @staticmethod
    def copy(task, target: Path, names: list[str]) -> None:
        for path, name in lying_beside(Path(os.fsdecode(task.toppath)), [Path(os.fsdecode(song)) for song in task.old_paths]):
            name = free_name(path, target, name)
            if not (target / name).exists():
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                part = target / f".{os.getpid()}.part"
                try:
                    shutil.copy2(path, part)  # beets-filetote insists on a reflink here.
                    part.replace(target / name)
                finally:
                    part.unlink(missing_ok=True)
            names.append(name)
            if config["import"]["move"].get(bool):
                path.unlink()
                if path.parent.name.lower() in PICTURE_FOLDERS and not any(path.parent.iterdir()):
                    path.parent.rmdir()

    def follow(self, item, source: bytes, destination: bytes) -> None:
        old, new = (Path(os.fsdecode(path)).parent for path in (source, destination))
        if old != new and self.ours(old) and (album := item.get_album()) and (names := extras(album)):
            try:
                set_extras(album, move_extras(old, new, names))
            except OSError as exc:
                self._log.warning("not all booklets and logs came along: {}", exc)
