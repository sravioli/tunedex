"""`groovedex phone`: a smaller copy of the library in a folder, and that copy on the phone (specs/005-phone).

What is removed or replaced there is decided by the record in the folder (specs/005-phone/data-model.md): only files that
groovedex put there itself. The library is only read.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path, PurePosixPath

from mediafile import Image as Picture
from mediafile import ImageType, MediaFile, UnreadableFileError
from mutagen import File as MutagenFile
from PIL import Image

from . import ask, playlist, query, records
from .check import embedded_cover, need_drive
from .config import BEET, Failed, check_phone, locks, make_config, phone_mount, run_beets, user_setting, write_whole
from .fields import open_library

# tunedex: the name up to 0.5. It stays in these three, in backups and in playlists, so that older ones still work.
RECORD = ".tunedex-phone.json"
NEW = ".tunedex-new"  # The files that are being made. Not under their name before they are whole.
BATCH = 50  # Songs between two looks at the record: what a stop costs at most.
COVER = 1000  # Pixels.
LOSSLESS = ("flac", "alac", "wav", "wave", "aiff", "ape", "wavpack")  # As beets names them.
SUFFIX = {"opus": ".opus", "mp3": ".mp3", "flac": ".flac"}
LENGTH_GAP = 2  # Seconds that a song may lack or have too much after encoding.
PHONE = "/sdcard/Music/tunedex"


def plural(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def size_text(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size > 1e9 else f"{size / 1e6:.1f} MB"


@dataclass
class Song:
    key: str  # Its path in the library.
    id: int
    path: Path
    seconds: float
    made: str  # The quality, or "copy".
    rate: int  # The sample rate of a FLAC that is made, else 0.
    stamp: str
    size: int  # Of the file in the library.
    file: str = ""  # Its name in the copy.

    def expected(self) -> int:
        """About how large it becomes."""
        kind, _, number = self.made.partition("-")
        if self.made == "copy":
            return self.size
        return int(self.seconds * (self.rate * 4 * 0.65 if kind == "flac" else int(number) * 125)) + 200_000  # With its cover.


def target(item, quality: str) -> tuple[str, int]:
    """How a song is made, and the sample rate if that changes. A lossy song is never encoded a second time."""
    if quality == "original" or (item.format or "").lower() not in LOSSLESS:
        return "copy", 0
    if quality != "flac-16":
        return quality, 0
    rate = item.samplerate or 44100
    if item.format == "FLAC" and (item.bitdepth or 24) <= 16 and rate <= 48000:
        return "copy", 0
    return quality, rate if rate <= 48000 else 44100 if rate % 11025 == 0 else 48000


def stamp(path: Path) -> tuple[str, int]:
    state = path.stat()
    return f"{state.st_mtime_ns} {state.st_size}", state.st_size


# ---- The record

def inside(name: object) -> bool:
    """A record decides what is deleted: only names below the folder."""
    return isinstance(name, str) and bool(name) and not PurePosixPath(name).is_absolute() and ".." not in PurePosixPath(name).parts


def parsed(text: str, library: Path, where: str) -> dict:
    try:
        record = json.loads(text)
        songs, lists = record["songs"], record["playlists"]
        right = all(inside(key) and inside(song["file"]) and (not song["old"] or inside(song["old"])) and isinstance(song["stamp"], str)
                    and isinstance(song["made"], str) and isinstance(song["size"], int) for key, song in songs.items())
        right = right and all(inside(name) and "/" not in name and isinstance(mark, str) for name, mark in lists.items())
    except (ValueError, KeyError, TypeError, AttributeError):
        right = False
    if not right:
        raise Failed(f"the record {where}/{RECORD} is damaged. Nothing was changed. If you delete that folder's contents, the copy starts anew.")
    if record["library"] != str(library):
        raise ValueError(f"{where} holds the copy of another library: {record['library']}. Choose an empty folder.")
    return record


def names(record: dict) -> dict[str, set[str]]:
    """Every file that is ours, by its name without upper and lower case, as a phone and most USB disks know none."""
    found: dict[str, set[str]] = {}
    for name in [name for song in record["songs"].values() for name in (song["file"], song["old"]) if name] + list(record["playlists"]):
        found.setdefault(name.casefold(), set()).add(name)
    return found


def is_one_of(folder: Path, name: str, others: Iterable[str]) -> bool:
    """Whether this file is one of these. On a disk that knows upper and lower case, `Low/x` is another file than `low/x`."""
    return any(name == other or name.casefold() == other.casefold() and os.path.lexists(folder / name) and os.path.lexists(folder / other)
               and os.path.samefile(folder / name, folder / other) for other in others)


def is_foreign(folder: Path, name: str, ours: dict[str, set[str]]) -> bool:
    return os.path.lexists(folder / name) and not is_one_of(folder, name, ours.get(name.casefold(), ()))


def remove(folder: Path, name: str) -> None:
    path = folder / name
    path.unlink(missing_ok=True)
    for parent in path.relative_to(folder).parents:
        if parent == Path("."):
            break
        try:
            (folder / parent).rmdir()
        except OSError:  # Not empty.
            break


# ---- What is to do

def songs_of(library: Path, library_db: Path, quality: str) -> tuple[list[Song], list[str]]:
    """The songs of the library, and those whose file is not there."""
    found, gone = [], []
    for item in sorted(open_library(library, library_db).items(), key=lambda item: item.path):
        path = item.filepath
        if not path.is_relative_to(library):  # An import was cut off.
            continue
        key = str(path.relative_to(library))
        try:
            mark, size = stamp(path)
        except OSError:
            gone.append(key)
            continue
        found.append(Song(key, item.id, path, item.length or 0, *target(item, quality), mark, size))
    return found, gone


def named(songs: list[Song], record: dict, folder: Path, left: list[str]) -> list[Song]:
    """Give each song its name in the copy. Returns those whose name is taken by a file that is not ours. `left`: these go."""
    ours, known, keys = names(record), record["songs"], {song.key for song in songs}
    used = {song["file"].casefold(): key for key, song in known.items() if key not in keys and key not in left}  # And whose it is.

    def suffix(song: Song) -> str:
        return song.path.suffix if song.made == "copy" else SUFFIX[song.made.partition("-")[0]]
    for song in songs:
        if (have := known.get(song.key)) and Path(have["file"]).suffix == suffix(song) and have["file"].casefold() not in used:
            song.file = have["file"]
            used[song.file.casefold()] = song.key
    for key, song in known.items():  # The older copy of a song stays if the new one cannot be made.
        if key not in left:
            for name in filter(None, (song["file"], song["old"])):
                used.setdefault(name.casefold(), key)
    for song in songs:
        if song.file:
            continue
        stem, number = song.key.removesuffix(song.path.suffix), 1
        while (name := f"{stem}{f' ({number})' if number > 1 else ''}{suffix(song)}").casefold() in used and used[name.casefold()] != song.key:
            number += 1
        song.file = name
        used[name.casefold()] = song.key
    return [song for song in songs if is_foreign(folder, song.file, ours)]


def current(song: Song, record: dict, folder: Path) -> bool:
    have = record["songs"].get(song.key)
    if not have or (have["file"], have["stamp"], have["made"], have["old"]) != (song.file, song.stamp, song.made, ""):
        return False
    try:
        return (folder / song.file).stat().st_size == have["size"]
    except OSError:
        return False


# ---- Making the songs

def settings(library: Path, library_db: Path, folder: Path, made: str, rate: int) -> str:
    """The beets settings for `convert`. The number of a song is its name there, so it is clear which one it is."""
    kind, _, number = made.partition("-")
    encode = {"opus": f"-c:a libopus -b:a {number}k", "mp3": f"-c:a libmp3lame -b:a {number}k",
              "flac": f"-af aresample={rate}:osf=s16:dither_method=triangular -c:a flac"}[kind]
    return make_config(library, library_db, preview=True) + f"""
convert:
  dest: {json.dumps(str(folder / NEW), ensure_ascii=False)}
  format: groovedex
  formats:
    groovedex:
      command: ffmpeg -nostdin -v error -i $source -y -vn {encode} -fflags +bitexact $dest
      extension: {SUFFIX[kind][1:]}
  paths:
    default: $id
  embed: no
  copy_album_art: no
  quiet: yes
"""


class Covers:
    """A smaller cover. The songs of an album have the same one."""

    def __init__(self) -> None:
        self.known: tuple[bytes, bytes] = b"", b""

    def small(self, path: Path) -> bytes | None:
        if not (data := embedded_cover(MutagenFile(path))):
            return None
        if self.known[0] != data:
            output = io.BytesIO()
            try:
                with Image.open(io.BytesIO(data)) as image:
                    image = image.convert("RGB")
                    image.thumbnail((COVER, COVER))
                    image.save(output, "JPEG", quality=88)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):  # The song is good without it.
                output = io.BytesIO()
            self.known = data, output.getvalue()
        return self.known[1] or None


def encode(songs: list[Song], library: Path, library_db: Path, folder: Path, covers: Covers) -> None:
    """Make these songs, all with the same treatment, as NEW/ID."""
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", encoding="utf-8") as config:
        config.write(settings(library, library_db, folder, songs[0].made, songs[0].rate))
        config.flush()
        # clean_stop: a stop by the system is like Ctrl+C.
        run_beets([*BEET, "-c", config.name, "-p", "clean_stop,convert", "convert", "--yes", "--force", *" , ".join(f"id:{song.id}" for song in songs).split()],
                  stdout=subprocess.DEVNULL)
    for song in songs:
        path = folder / NEW / f"{song.id}{Path(song.file).suffix}"
        if not path.exists():
            continue
        try:
            media, source = MediaFile(path), MediaFile(song.path)
            if abs((media.length or 0) - (source.length or 0)) > LENGTH_GAP:
                raise ValueError("it is not whole")
            media.lyrics = source.lyrics  # Those of the database may be older.
            if cover := covers.small(song.path):
                media.images = [Picture(cover, type=ImageType.front)]
            media.save()
        except (UnreadableFileError, ValueError, OSError) as exc:
            print(f"{song.key}: {exc}")
            path.unlink(missing_ok=True)


def finish(path: Path, to: Path) -> int:
    """Give a whole file its name. On the disk before that: a USB disk may be pulled out at any time."""
    with path.open("rb") as file:
        os.fsync(file.fileno())
        size = os.fstat(file.fileno()).st_size
    to.parent.mkdir(parents=True, exist_ok=True)
    path.replace(to)
    return size


def make(songs: list[Song], library: Path, library_db: Path, folder: Path, record: dict, save) -> None:
    """Make these songs, and say of each one in the record what is there now."""
    covers, done, new = Covers(), 0, folder / NEW
    songs = sorted(songs, key=lambda song: (song.made, song.rate, song.key))
    batches = [group[at:at + BATCH] for _, found in groupby(songs, key=lambda song: (song.made, song.rate)) if (group := list(found)) for at in range(0, len(group), BATCH)]
    for batch in batches:
        shutil.rmtree(new, ignore_errors=True)  # `convert` passes over a file that is there.
        new.mkdir()
        before = {song.key: record["songs"].get(song.key) for song in batch}
        for song in batch:
            have = before[song.key]
            older = next((name for name in (have["old"], have["file"]) if name and name.casefold() != song.file.casefold()), "") if have else ""
            if have and have["old"] and older != have["file"] != song.file:  # A stop left it unfinished, and now it gets a third name.
                remove(folder, have["file"])
            record["songs"][song.key] = {"file": song.file, "stamp": "", "made": song.made, "size": 0, "old": older}
        save()
        if batch[0].made == "copy":
            for song in batch:
                path = new / f"{song.id}{Path(song.file).suffix}"
                try:
                    shutil.copyfile(song.path, path)
                except OSError as exc:  # A bad sector must not keep the others from the copy.
                    if exc.errno in (errno.ENOSPC, errno.EDQUOT, errno.EROFS) or not new.is_dir():
                        raise
                    print(f"{song.key}: {exc.strerror}")
                    path.unlink(missing_ok=True)
        else:
            encode(batch, library, library_db, folder, covers)
        for song in batch:
            if not (path := new / f"{song.id}{Path(song.file).suffix}").exists():
                records.problem("not on the phone", song.path)
                print(f"Could not be made: {song.key}")
                if before[song.key]:
                    record["songs"][song.key] = before[song.key]
                else:
                    del record["songs"][song.key]
                continue
            entry = record["songs"][song.key]
            size = finish(path, folder / song.file)
            if entry["old"] and not is_one_of(folder, entry["old"], [other["file"] for other in record["songs"].values()]):
                remove(folder, entry["old"])
            entry |= {"stamp": song.stamp, "size": size, "old": ""}
            records.data(made=[song.key])
        save()
        done += len(batch)
        records.progress("song", None, done, len(songs))
        print(f"{done} of {plural(len(songs), 'song')}", flush=True)


# ---- Playlists

def left_out(library: Path, library_db: Path) -> set[str]:
    """The songs that do not fit the setting `phone_rule`. Fails before anything is removed if the rule is wrong, or fits none."""
    if not (rule := user_setting("phone_rule")):
        return set()
    known = open_library(library, library_db)
    try:
        fitting = {item.id for item in query.songs(known, rule)}
    except query.WrongQuery as exc:
        raise Failed(f"phone_rule in the settings: {exc} The copy stays as it is.") from exc
    if not fitting:
        raise Failed(f"no song fits phone_rule in the settings ({rule}), so the copy stays as it is")
    return {os.path.relpath(item.filepath, library) for item in known.items() if item.id not in fitting}


def for_copy(text: str, library: Path, record: dict) -> str:
    """The playlist with the names that the songs have in the copy. Songs that are not there are left out."""
    lines, about = [], []
    for line in text.removesuffix("\n").split("\n"):  # Not splitlines: a name may hold what that takes for the end of a line.
        if line.startswith("#TUNEDEX:"):  # Of no use there.
            continue
        if not line.strip() or line.startswith("#"):
            (about if line.startswith("#EXTINF") else lines).append(line)
            continue
        song = record["songs"].get(os.path.relpath(library / line.strip(" \r"), library))
        if song and song["stamp"]:
            lines += [*about, song["file"]]
        about = []
    return "\n".join(lines) + "\n"


def playlists(library: Path, folder: Path, record: dict, save) -> None:
    """All playlists of the library folder, also in the copy."""
    texts, ours = {}, names(record)
    for path in sorted(library.glob("*.m3u*")):
        name = playlist.file_name(path.name)
        if is_foreign(folder, name, ours):
            print(f"{folder / name} is not of groovedex, so it stays. Rename one of the two.")
        elif name.casefold() in {other.casefold() for other in texts}:
            print(f"{path.name} is left out: another playlist has the same name on a phone.")
        else:
            texts[name] = for_copy(path.read_text(encoding="utf-8", errors="replace"), library, record)
    marks = {name: hashlib.sha256(text.encode()).hexdigest() for name, text in texts.items()}
    lists = record["playlists"]
    for name in [name for name in lists if name not in texts]:
        if not is_one_of(folder, name, texts):
            remove(folder, name)
        del lists[name]
    changed = [name for name in texts if lists.get(name) != marks[name] or not (folder / name).exists()]
    lists |= dict.fromkeys(changed, "")
    save()
    for name in changed:
        write_whole(folder / name, texts[name])
        lists[name] = marks[name]
    save()


# ---- The command

@contextlib.contextmanager
def one_at_a_time(library_db: Path) -> Iterator[None]:
    with library_db.with_suffix(".phone.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another copy for the phone runs. This one waits for it.", flush=True)
            fcntl.flock(lock, fcntl.LOCK_EX)
        locks.add(lock)  # beets holds it too.
        yield


def run(library: Path, library_db: Path, sources: Iterable[Path], old: Path | None, folder: Path, quality: str,
        dry_run: bool = False, push: bool = False, assume_yes: bool = False) -> int:
    folder = folder.expanduser().resolve()
    check_phone(folder, library, list(sources), old)
    if push and not (dry_run or assume_yes):
        ask.need("use --yes to send the copy, or --dry-run")
    if not folder.is_dir() or not phone_mount(folder).is_mount():
        raise Failed(f"the phone folder is not there: {folder}. Is its disk connected?")
    if not shutil.which("ffmpeg"):
        raise Failed("ffmpeg is not installed. groovedex needs it to make the songs smaller.")
    device = connected() if push else ""
    need_drive(library, library_db)
    records.data(dry_run=dry_run)
    with one_at_a_time(library_db):
        try:
            code = copy(library, library_db, folder, quality, dry_run)
        except OSError as exc:
            raise Failed(f"cannot write the copy: {exc}") from exc
        finally:
            shutil.rmtree(folder / NEW, ignore_errors=True)
        return send(device, library, folder, dry_run, assume_yes) if push and not code else code


def read(library: Path, folder: Path) -> dict:
    path = folder / RECORD
    return parsed(path.read_text(encoding="utf-8"), library, str(folder)) if path.exists() else {"library": str(library), "songs": {}, "playlists": {}}


def copy(library: Path, library_db: Path, folder: Path, quality: str, dry_run: bool) -> int:
    record = read(library, folder)
    songs, gone = songs_of(library, library_db, quality)
    if not songs:
        raise Failed("the library has no songs, so the copy stays as it is")
    outside = left_out(library, library_db)
    songs, gone = [song for song in songs if song.key not in outside], [key for key in gone if key not in outside]
    for key in gone:
        records.problem("not on the phone", library / key)
        print(f"Not in its place in the library: {key}")
    # Neither in the database nor on the disk: a new database or a part of a drive must not empty the copy.
    known = {song.key for song in songs} | set(gone)
    left = [key for key in record["songs"] if key in outside or key not in known and not os.path.lexists(library / key)]
    taken = {song.key for song in named(songs, record, folder, left)}
    for song in songs:
        if song.key in taken:
            records.problem("not on the phone", song.path)
            print(f"{folder / song.file} is not of groovedex, so it stays, and this song is left out.")
    todo = [song for song in songs if song.key not in taken and not current(song, record, folder)]
    waiting = {song.key for song in todo}
    kept = sum(entry["size"] for key, entry in record["songs"].items() if key not in waiting and key not in left)
    needed = sum(song.expected() for song in todo)
    freed = sum(entry["size"] for key, entry in record["songs"].items() if key in waiting or key in left)
    records.data(removed=[record["songs"][key]["file"] for key in left], size=kept + needed)
    if dry_run:
        print(f"{plural(len(todo), 'song')} would be made, and {len(left)} removed. The copy would have about {size_text(kept + needed)}.")
        records.data(made=[song.key for song in todo])
        return 0
    if needed - freed > (free := shutil.disk_usage(folder).free):
        raise Failed(f"the copy needs {size_text(needed - freed)} more, and {folder} has {size_text(free)}. Nothing was changed.")

    def save() -> None:
        path = folder / f"{RECORD}.new"
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        finish(path, folder / RECORD)
    for key in left:
        for name in (record["songs"][key]["file"], record["songs"][key]["old"]):
            if name:
                remove(folder, name)
    record["songs"] = {key: song for key, song in record["songs"].items() if key not in left}
    save()
    make(todo, library, library_db, folder, record, save)
    playlist.refresh(library, library_db)
    playlists(library, folder, record, save)
    size = sum(song["size"] for song in record["songs"].values())
    records.data(size=size)
    print(f"{'The copy is up to date' if todo or left else 'Nothing to do'}: {plural(len(record['songs']), 'song')}, {size_text(size)}, in {folder}")
    return 0


# ---- To the phone

def adb(*words: str) -> str:
    result = subprocess.run(["adb", *words], capture_output=True, stdin=subprocess.DEVNULL)
    if result.returncode:
        raise Failed(f"the phone does not answer as it should: {(result.stderr or result.stdout).decode(errors='replace').strip() or 'adb failed'}")
    return result.stdout.decode(errors="replace")


def connected() -> str:
    """The number of the only phone."""
    if not shutil.which("adb"):
        raise Failed("adb is not installed. groovedex needs it to send the copy (package android-tools or adb).")
    found = [line.split()[:2] for line in adb("devices").splitlines()[1:] if len(line.split()) > 1]
    if any(state == "unauthorized" for _, state in found):
        raise Failed("the phone does not allow it yet: unlock it, and agree to “USB debugging”")
    ready = [number for number, state in found if state == "device"]
    if len(ready) != 1:
        raise Failed("more than one phone is connected" if ready else "no phone is connected. Switch on “USB debugging” in its developer options, and connect it by USB.")
    return ready[0]


def finished(record: dict) -> dict[str, str]:
    """The files that are whole, each with what tells one state of it from another."""
    return {song["file"]: f"{song['stamp']} {song['made']} {song['size']}" for song in record["songs"].values() if song["stamp"]} | {
        name: mark for name, mark in record["playlists"].items() if mark}


def send(device: str, library: Path, folder: Path, dry_run: bool, assume_yes: bool) -> int:
    """Bring the copy on the phone to the state of the one in the folder."""
    def shell(command: str) -> str:
        return adb("-s", device, "shell", command)

    def on_phone(name: str) -> str:
        return shlex.quote(f"{PHONE}/{name}")

    def put(path: Path, name: str) -> None:
        adb("-s", device, "push", str(path), f"{PHONE}/{name}.part")
        shell(f"mv -f {on_phone(name + '.part')} {on_phone(name)}")
    mine = read(library, folder)
    want = {name: mark for name, mark in finished(mine).items() if (folder / name).exists()}
    # First what is there: only then is it sure that there is no record, or that a name is taken.
    listing = shell(f"if [ -d {PHONE} ]; then cd {PHONE} && find . -type f -exec stat -c '%s %n' {{}} +; fi")
    found = {match[2]: int(match[1]) for line in listing.split("\n") if (match := re.fullmatch(r"(\d+) \./(.+)", line))}
    there = {name.casefold(): size for name, size in found.items()}
    theirs = parsed(shell(f"cat {on_phone(RECORD)}"), library, "On the phone, Music/tunedex") if RECORD in there else {"library": str(library), "songs": {}, "playlists": {}}
    have, ours = {name.casefold(): mark for name, mark in finished(theirs).items()}, names(theirs)
    # An unfinished song keeps its older file on the phone.
    keep = names(mine)
    go = []
    for name, mark in want.items():
        if name.casefold() in there and name.casefold() not in ours:
            records.problem("not on the phone", folder / name)
            print(f"On the phone, Music/tunedex/{name} is not of groovedex, so it stays.")
        elif have.get(name.casefold()) != mark or there.get(name.casefold()) != (folder / name).stat().st_size:
            go.append(name)
    gone = sorted(name for name in {name for song in theirs["songs"].values() for name in (song["file"], song["old"]) if name} | set(theirs["playlists"]) if name.casefold() not in keep)
    about = f"{plural(len(go), 'file')} to send ({size_text(sum((folder / name).stat().st_size for name in go))}), {len(gone)} to delete"
    if dry_run or not go and not gone:
        print(f"The phone: {about}." if dry_run else "The phone is up to date.")
        records.data(sent=len(go), deleted=len(gone))
        return 0
    print(f"The phone: {about}, in Music/tunedex.")
    if not assume_yes:
        ask.confirm("Do it?", "use --yes to send the copy, or --dry-run", "The phone is unchanged.", default=True)

    key_of = {song["file"]: key for key, song in mine["songs"].items()}

    def save() -> None:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as file:
            file.write(json.dumps(theirs, ensure_ascii=False))
            file.flush()
            put(Path(file.name), RECORD)

    def enter(names_: list[str], whole: bool) -> None:
        """Write files into the record on the phone. One that moves to another song leaves the entry of the old one."""
        moved = {name.casefold() for name in names_}
        theirs["songs"] = {key: song for key, song in theirs["songs"].items() if song["file"].casefold() not in moved}
        for name in names_:
            if name in key_of:
                theirs["songs"][key_of[name]] = mine["songs"][key_of[name]] | ({} if whole else {"stamp": ""})
            else:
                theirs["playlists"][name] = mine["playlists"][name] if whole else ""
    shell(f"mkdir -p {PHONE}")
    halves = [name for name in found if name.endswith(".part") and name.removesuffix(".part").casefold() in {*ours, RECORD}]  # A cable was pulled out.
    for at in range(0, len(old := gone + halves), BATCH):
        shell("rm -f " + " ".join(map(on_phone, old[at:at + BATCH])))
    empty = sorted({str(parent) for name in gone for parent in PurePosixPath(name).parents} - {"."}, key=len, reverse=True)
    for at in range(0, len(empty), BATCH):
        shell("rmdir " + " ".join(map(on_phone, empty[at:at + BATCH])) + " 2>/dev/null; true")  # Only those that are empty now.
    deleted = {name.casefold() for name in gone}
    theirs["songs"] = {key: song | {"old": ""} for key, song in theirs["songs"].items() if song["file"].casefold() not in deleted}
    theirs["playlists"] = {name: mark for name, mark in theirs["playlists"].items() if name.casefold() not in deleted}
    save()
    for at in range(0, len(go), BATCH):
        batch = go[at:at + BATCH]
        enter(batch, whole=False)
        save()
        folders = sorted({str(PurePosixPath(name).parent) for name in batch} - {"."})
        if folders:
            shell("mkdir -p " + " ".join(map(on_phone, folders)))
        for number, name in enumerate(batch, at + 1):
            put(folder / name, name)
            records.progress("song", None, number, len(go))
        enter(batch, whole=True)
        save()
        print(f"{min(at + BATCH, len(go))} of {plural(len(go), 'file')} sent", flush=True)
    records.data(sent=len(go), deleted=len(gone))
    print("The phone is up to date.")
    return 0
