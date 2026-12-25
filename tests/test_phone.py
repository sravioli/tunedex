"""The copy for the phone, with real files, and a stand-in for `adb`."""

import errno
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from beets.library import Item, Library
from mediafile import Image as Picture
from mediafile import MediaFile
from PIL import Image

from groovedex import cli, config, phone, playlist

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def picture(side: int) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (side, side), "teal").save(output, "PNG")
    return output.getvalue()


@pytest.fixture(scope="session")
def sounds(tmp_path_factory):
    """One file of each kind that the tests need."""
    folder = tmp_path_factory.mktemp("sounds")
    for name, rate, more in (("hires.flac", 96000, ["-sample_fmt", "s32"]), ("cd.flac", 44100, ["-sample_fmt", "s16"]), ("lossy.mp3", 44100, ["-b:a", "128k"])):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=r={rate}:d=1", *more, str(folder / name)], check=True)
        media = MediaFile(folder / name)
        media.update({"albumartist": "Low", "artist": "Low", "album": "Songs", "disc": 1, "rg_track_gain": -7.5, "rg_album_gain": -6.0, "lyrics": "[00:01.00]La",
                      "images": [Picture(picture(1500))]})
        media.save()
    return folder


@pytest.fixture
def world(tmp_path, monkeypatch, sounds, capfd):
    """A library with a 24-bit song, a CD song and an MP3, and a folder for the phone."""
    root, to = tmp_path / "lib", tmp_path / "phone"
    to.mkdir()
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    monkeypatch.setattr(cli, "CONFIG_PATH", tmp_path / "config.toml")
    db = config.organizer_library_db(root)
    db.parent.mkdir(parents=True, exist_ok=True)

    def add(name: str, sound: str, **fields) -> Path:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(sounds / sound, path)
        item = Item.from_path(os.fsencode(path))
        item.update({"title": path.stem} | fields)
        item.write()
        Library(str(db), directory=str(root)).add_album([item])
        return path

    def run(*words) -> tuple[int, str, dict]:
        monkeypatch.setattr(sys, "argv", ["groovedex", "phone", *words, "--json"])
        capfd.readouterr()
        try:
            code = cli.main() or 0
        except SystemExit as exc:
            code = exc.code or 0
        out, err = capfd.readouterr()
        lines = [json.loads(line) for line in out.splitlines()]
        return code, err + "".join(line.get("text") or "" for line in lines), lines[-1].get("data", {}) if lines else {}

    def there() -> set[str]:
        return {str(path.relative_to(to)) for path in to.rglob("*") if path.is_file()} - {phone.RECORD}
    for name, sound in (("Low/A.flac", "hires.flac"), ("Low/B.flac", "cd.flac"), ("Low/C.mp3", "lossy.mp3")):
        add(name, sound)
    config.save_user_settings({"library": str(root), "phone": str(to)})
    return SimpleNamespace(root=root, to=to, db=db, add=add, run=run, there=there, set=lambda **values: config.save_user_settings(values),
                           record=lambda: json.loads((to / phone.RECORD).read_text()), library=lambda: Library(str(db), directory=str(root)))


def state(folder: Path) -> dict[Path, tuple[int, int]]:
    return {path: (path.stat().st_mtime_ns, path.stat().st_size) for path in folder.rglob("*") if path.is_file()}


# ---- The songs

@pytest.mark.parametrize(("quality", "names", "form"), [
    ("", {"Low/A.opus", "Low/B.opus", "Low/C.mp3"}, ("Opus", 48000, 0)),
    ("opus-96", {"Low/A.opus", "Low/B.opus", "Low/C.mp3"}, ("Opus", 48000, 0)),
    ("mp3-320", {"Low/A.mp3", "Low/B.mp3", "Low/C.mp3"}, ("MP3", 48000, 0)),
    ("flac-16", {"Low/A.flac", "Low/B.flac", "Low/C.mp3"}, ("FLAC", 48000, 16)),
    ("original", {"Low/A.flac", "Low/B.flac", "Low/C.mp3"}, ("FLAC", 96000, 24))])
def test_each_quality(world, quality, names, form):
    world.set(phone_quality=quality)
    before = state(world.root)
    os.utime(world.root / "Low/A.flac")
    before |= state(world.root)
    media = MediaFile(world.root / "Low/A.flac")
    media.lyrics = "[00:01.00]Newer than the database"
    media.save()
    before |= state(world.root)
    code, said, data = world.run()
    assert (code, world.there()) == (0, names), said
    assert sorted(data["made"]) == ["Low/A.flac", "Low/B.flac", "Low/C.mp3"] and data["size"] == sum((world.to / name).stat().st_size for name in names)
    song = MediaFile(world.to / next(name for name in names if "/A." in name))
    assert (song.format, song.samplerate, song.bitdepth or 0) == form
    assert (song.title, song.albumartist, song.album, song.lyrics) == ("A", "Low", "Songs", "[00:01.00]Newer than the database")
    assert (song.rg_track_gain, song.rg_album_gain) == (-7.5, -6.0)
    assert Image.open(io.BytesIO(song.art)).size == ((1500, 1500) if quality == "original" else (1000, 1000))
    copied = {"original": ("A.flac", "B.flac", "C.mp3"), "flac-16": ("B.flac", "C.mp3")}.get(quality, ("C.mp3",))
    assert all((world.to / "Low" / name).read_bytes() == (world.root / "Low" / name).read_bytes() for name in copied)
    assert state(world.root) == before


def test_how_a_song_is_made():
    def of(format_, bits, rate, quality):
        return phone.target(SimpleNamespace(format=format_, bitdepth=bits, samplerate=rate), quality)
    assert [of("FLAC", 24, rate, "flac-16")[1] for rate in (44100, 48000, 88200, 96000, 176400, 192000)] == [44100, 48000, 44100, 48000, 44100, 48000]
    assert of("FLAC", 16, 44100, "flac-16") == of("MP3", 0, 44100, "opus-96") == of("AAC", 16, 96000, "flac-16") == of("FLAC", 24, 96000, "original") == ("copy", 0)
    assert of("ALAC", 16, 44100, "flac-16") == ("flac-16", 44100) and of("WavPack", 24, 96000, "opus-96") == ("opus-96", 0)


def test_the_size_that_is_expected():
    """SC-002: 47 hours in Opus 160 have less than 4 GB."""
    songs = [phone.Song("", 0, Path(), 47 * 3600 / 700, "opus-160", 0, "", 0)] * 700
    assert 3e9 < sum(song.expected() for song in songs) < 4e9


def test_names_that_are_the_same_there(world):
    world.add("Low/A.mp3", "lossy.mp3")
    world.add("low/b.flac", "cd.flac")
    world.set(phone_quality="mp3-320")
    assert world.run()[0] == 0
    assert world.there() == {"Low/A.mp3", "Low/A (2).mp3", "Low/B.mp3", "low/b (2).mp3", "Low/C.mp3"}
    before = world.there(), world.record()
    assert world.run()[2]["made"] == [] and (world.there(), world.record()) == before  # Each keeps its name.


# ---- What has changed

def test_only_what_has_changed(world):
    world.run()
    before = state(world.to)
    assert world.run()[0::2] == (0, {"made": [], "removed": [], "size": world.run()[2]["size"], "sent": 0, "deleted": 0, "dry_run": False}) and state(world.to).keys() == before.keys()
    os.utime(world.root / "Low/A.flac")
    world.add("Low/D.flac", "cd.flac")
    world.library().items("title:B").get().remove()
    (world.root / "Low/B.flac").unlink()
    (world.to / "Low/C.mp3").write_bytes(b"cut")  # The disk was pulled out.
    code, _, data = world.run()
    assert (code, sorted(data["made"]), data["removed"]) == (0, ["Low/A.flac", "Low/C.mp3", "Low/D.flac"], ["Low/B.opus"])
    assert world.there() == {"Low/A.opus", "Low/C.mp3", "Low/D.opus"}
    (world.to / "Low/A.opus").unlink()
    assert world.run()[2]["made"] == ["Low/A.flac"]


def test_another_quality_and_back(world):
    world.run()
    lossy = (world.to / "Low/C.mp3").stat().st_mtime_ns
    for quality, suffix in (("flac-16", "flac"), ("opus-96", "opus"), ("opus-160", "opus")):
        world.set(phone_quality=quality)
        assert world.run()[2]["made"] == ["Low/A.flac", "Low/B.flac"] or quality == "flac-16"
        assert world.there() == {f"Low/A.{suffix}", f"Low/B.{suffix}", "Low/C.mp3"}
    assert (world.to / "Low/C.mp3").stat().st_mtime_ns == lossy


def test_files_of_the_person_stay(world):
    (world.to / "Low").mkdir()
    (world.to / "Low/A.opus").write_text("mine")
    (world.to / "photo.jpg").write_text("mine")
    code, said, data = world.run()
    assert code == 1 and "Low/A.opus is not of groovedex" in said and sorted(data["made"]) == ["Low/B.flac", "Low/C.mp3"]
    assert (world.to / "Low/A.opus").read_text() == (world.to / "photo.jpg").read_text() == "mine"
    for item in world.library().items():
        item.remove()
    world.add("Else/E.flac", "cd.flac")
    for name in ("A.flac", "B.flac", "C.mp3"):
        (world.root / "Low" / name).unlink()
    assert world.run()[0] == 0 and world.there() == {"Low/A.opus", "photo.jpg", "Else/E.opus"}


@pytest.mark.parametrize("change", [
    {"library": "/other"}, {"songs": {"a": {"file": "../../x", "stamp": "", "made": "copy", "size": 0, "old": ""}}},
    {"songs": {"a": {"file": "a", "stamp": "", "made": "copy", "size": 0, "old": "/etc/x"}}}, {"playlists": {"../x.m3u8": ""}}, {"songs": []}])
def test_a_record_that_cannot_be_right(world, change):
    world.run()
    (world.to / phone.RECORD).write_text(json.dumps(world.record() | change))
    before = state(world.to)
    code, said, _ = world.run()
    assert code == (2 if "library" in change else 1) and ("empty folder" if "library" in change else "damaged") in said and state(world.to) == before


def test_a_library_that_is_not_all_there(world):
    world.run()
    (world.root / "Low/A.flac").rename(world.root / "gone")
    code, said, _ = world.run()
    assert code == 1 and "Low/A.flac" in said and "Low/A.opus" in world.there()  # In the database without its file.
    (world.root / "gone").rename(world.root / "Low/A.flac")
    for item in world.library().items():
        item.remove()
    assert world.run()[0] == 1 and len(world.there()) == 3  # No songs.
    world.add("Low/New.flac", "cd.flac")
    assert world.run()[0] == 0 and len(world.there()) == 4  # A new database, and the files of the others are still there.
    shutil.rmtree(world.root)
    world.root.mkdir()
    assert world.run()[0] == 1 and len(world.there()) == 4  # Its drive.


# ---- Stops and failures

class Stop(BaseException):
    pass


def test_a_stop_at_any_moment(world, monkeypatch):
    """SC-003: after each step that changes the folder, in turn. Then a whole run brings the same as one without a stop."""
    world.run()
    whole = {name for name in world.there()}
    world.set(phone_quality="flac-16")
    wanted, stops, real = {"Low/A.flac", "Low/B.flac", "Low/C.mp3"}, 0, (phone.finish, phone.remove, phone.encode)
    for at in range(1, 40):
        left = [at]

        def step(function, left=left):
            def then(*arguments):
                result = function(*arguments)
                left[0] -= 1
                if not left[0]:
                    raise Stop
                return result
            return then
        for name, function in zip(("finish", "remove", "encode"), real, strict=True):
            monkeypatch.setattr(phone, name, step(function))
        try:
            world.run()
        except Stop:
            stops += 1
            assert not (world.to / phone.NEW).exists()
            for name in world.there():
                if Path(name).suffix != ".new":
                    assert MediaFile(world.to / name).length == pytest.approx(1, abs=0.1), name
        for name, function in zip(("finish", "remove", "encode"), real, strict=True):
            monkeypatch.setattr(phone, name, function)
        assert world.run()[0] == 0 and {name for name in world.there() if not name.endswith(".new")} == wanted, at
        if left[0] > 0:
            break
        world.set(phone_quality="")
        assert world.run()[0] == 0 and {name for name in world.there() if not name.endswith(".new")} == whole, at
        world.set(phone_quality="flac-16")
    assert stops > 5


def test_a_stop_and_then_another_quality(world, monkeypatch):
    world.run()
    world.set(phone_quality="flac-16")
    remove = phone.remove
    monkeypatch.setattr(phone, "remove", lambda *_: (_ for _ in ()).throw(Stop))
    with pytest.raises(Stop):
        world.run()
    monkeypatch.setattr(phone, "remove", remove)
    world.set(phone_quality="mp3-320")
    assert world.run()[0] == 0 and world.there() == {"Low/A.mp3", "Low/B.mp3", "Low/C.mp3"}


def test_what_a_killed_run_left(world):
    (world.to / phone.NEW).mkdir()
    for number in (1, 2):
        shutil.copy(world.root / "Low/C.mp3", world.to / phone.NEW / f"{number}.opus")
    assert world.run()[0] == 0 and MediaFile(world.to / "Low/A.opus").format == "Opus" and not (world.to / phone.NEW).exists()


def test_a_song_that_cannot_be_read(world):
    world.run()
    old = (world.to / "Low/A.opus").read_bytes()
    (world.root / "Low/A.flac").write_bytes(b"noise")
    world.set(phone_quality="mp3-320")
    code, said, data = world.run()
    assert code == 1 and "Low/A.flac" in said and data["made"] == ["Low/B.flac"]
    assert (world.to / "Low/A.opus").read_bytes() == old and world.there() == {"Low/A.opus", "Low/B.mp3", "Low/C.mp3"}


def test_a_song_that_is_not_whole(world, monkeypatch):
    settings = phone.settings
    monkeypatch.setattr(phone, "LENGTH_GAP", 0.3)
    monkeypatch.setattr(phone, "settings", lambda *more: settings(*more).replace("-vn", "-vn -t 0.4") if more[3].startswith("opus") else settings(*more))
    code, said, _ = world.run()
    assert code == 1 and "not whole" in said and world.there() == {"Low/C.mp3"}


def test_a_length_that_the_database_does_not_know(world, monkeypatch):
    monkeypatch.setattr(phone, "LENGTH_GAP", 0.3)
    item = world.library().items("title:A").get()
    item.length = 0
    item.store()
    assert world.run()[0] == 0 and "Low/A.opus" in world.there()


def test_a_cover_that_cannot_be_read(world):
    media = MediaFile(world.root / "Low/A.flac")
    media.images = [Picture(b"\x89PNG\r\n\x1a\nnoise")]
    media.save()
    assert world.run()[0] == 0 and MediaFile(world.to / "Low/A.opus").title == "A"


def test_a_bad_sector_and_a_full_disk(world, monkeypatch):
    world.add("Low/D.mp3", "lossy.mp3")
    copy = shutil.copyfile

    def failing(number):
        def then(source, to):
            if source.name == "C.mp3":
                Path(to).write_bytes(b"half")
                raise OSError(number, os.strerror(number))
            return copy(source, to)
        return then
    monkeypatch.setattr(phone.shutil, "copyfile", failing(errno.EIO))
    code, said, _ = world.run()
    assert code == 1 and "Low/C.mp3" in said and world.there() == {"Low/A.opus", "Low/B.opus", "Low/D.mp3"}
    monkeypatch.setattr(phone.shutil, "copyfile", failing(errno.ENOSPC))
    code, said, _ = world.run()
    assert code == 1 and "cannot write the copy" in said and "Low/C.mp3" not in world.there()


def test_names_that_differ_only_in_case(world):
    """On a disk that tells them apart. Nothing is taken for ours that is not, and nothing of ours is left behind."""
    world.run()
    (world.to / "LOW").mkdir()
    (world.to / "LOW/C.mp3").write_text("mine")
    item = world.library().items("title:C").get()
    (world.root / "LOW").mkdir()
    (world.root / "Low/C.mp3").rename(world.root / "LOW/C.mp3")
    item.path = os.fsencode(world.root / "LOW/C.mp3")
    item.store()
    (world.root / "mix.m3u8").write_text("#EXTM3U\nLow/A.flac\n")
    code, said, _ = world.run()
    assert code == 1 and "LOW/C.mp3 is not of groovedex" in said and (world.to / "LOW/C.mp3").read_text() == "mine" and "mix.m3u8" in world.there()
    (world.to / "LOW/C.mp3").unlink()
    (world.root / "mix.m3u8").rename(world.root / "Mix.m3u8")
    assert world.run()[0] == 0 and world.there() == {"Low/A.opus", "Low/B.opus", "LOW/C.mp3", "Mix.m3u8"}


def test_a_new_song_does_not_take_the_name_of_one_that_failed(world):
    world.run()
    (world.root / "Low/A.flac").write_bytes(b"noise")
    world.add("Low/A.opus", "lossy.mp3")  # Wants the name that the older copy of the other song has.
    world.set(phone_quality="mp3-320")
    old = (world.to / "Low/A.opus").read_bytes()
    assert world.run()[0] == 1 and (world.to / "Low/A.opus").read_bytes() == old and "Low/A (2).opus" in world.there()


def test_what_ends_it_before_the_first_song(world, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(phone.shutil, "disk_usage", lambda _: SimpleNamespace(free=1000))
        assert "needs" in world.run()[1] and not world.there()
    with monkeypatch.context() as patch:
        patch.setattr(phone.shutil, "which", lambda name: None)
        code, said, _ = world.run()
        assert code == 1 and "ffmpeg" in said
    with monkeypatch.context() as patch:
        patch.setattr(phone, "phone_mount", lambda _: world.to)  # Once a mount, now only a folder.
        code, said, _ = world.run()
        assert code == 1 and "disk connected" in said
    world.to.rmdir()
    assert world.run()[0] == 1 and not world.to.exists()
    world.set(phone="")
    assert world.run()[0] == 2
    world.set(phone=str(world.root / "Low"))
    assert world.run()[0] == 2


def test_a_dry_run_changes_nothing(world):
    code, said, data = world.run("--dry-run")
    assert code == 0 and "3 songs would be made" in said and len(data["made"]) == 3 and data["dry_run"] is True and 0 < data["size"] < 1e6
    assert list(world.to.iterdir()) == []


def test_two_at_once(world):
    code = "import sys; from groovedex import cli; sys.argv = ['groovedex', 'phone']; sys.exit(cli.main())"
    from groovedex.phone import one_at_a_time
    with one_at_a_time(world.db):
        config_home = world.to.parent / "xdg/groovedex"
        config_home.mkdir(parents=True)
        shutil.copy(config.CONFIG_PATH, config_home / "config.toml")
        other = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=os.environ | {"XDG_CONFIG_HOME": str(config_home.parent)})
        assert "waits" in other.stdout.readline() and not world.there()
    other.communicate(timeout=60)
    assert other.returncode == 0 and len(world.there()) == 3


def test_a_thousand_songs_that_are_there(world, monkeypatch):
    """SC-001, without the time of the encoder."""
    library, seconds = world.library(), __import__("time").monotonic
    data = (world.root / "Low/C.mp3").read_bytes()
    with library.transaction():
        for number in range(1000):
            path = world.root / f"Many/{number}.mp3"
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data[:2000])
            library.add(Item(path=os.fsencode(path), title=str(number), format="MP3", length=1))
    assert world.run()[0] == 0
    start = seconds()
    assert world.run()[2]["made"] == [] and seconds() - start < 5


# ---- Playlists

def test_the_playlists_of_the_library(world):
    (world.root / "Mine.m3u8").write_text("#EXTM3U\n#PLAYLIST:Mine\n#EXTINF:1,Low - A\nLow/A.flac\n#EXTINF:1,Low - X\nLow/X.flac\n#EXTINF:1,Low - C\nLow/C.mp3\n")
    (world.root / "What?.m3u8").write_text("#EXTM3U\nLow/B.flac\n")
    (world.root / "Theirs.m3u8").write_text("#EXTM3U\nLow/B.flac\n")
    (world.to / "Theirs.m3u8").write_text("mine")
    code, said, _ = world.run()
    assert code == 0 and "Theirs.m3u8 is not of groovedex" in said and (world.to / "Theirs.m3u8").read_text() == "mine"
    assert (world.to / "Mine.m3u8").read_text() == "#EXTM3U\n#PLAYLIST:Mine\n#EXTINF:1,Low - A\nLow/A.opus\n#EXTINF:1,Low - C\nLow/C.mp3\n"
    assert (world.to / "What-.m3u8").read_text() == "#EXTM3U\nLow/B.opus\n"
    (world.root / "Mine.m3u8").unlink()
    world.set(phone_quality="flac-16")
    world.run()
    assert not (world.to / "Mine.m3u8").exists() and (world.to / "What-.m3u8").read_text() == "#EXTM3U\nLow/B.flac\n"


def test_two_playlists_with_one_name(world):
    for name in ("A?.m3u8", "A*.m3u8"):
        (world.root / name).write_text("#EXTM3U\nLow/B.flac\n")
    code, said, _ = world.run()
    assert code == 0 and "A-.m3u8" in world.there() and "left out" in said and "A?.m3u8" in said


def test_names_with_other_ends_of_a_line(world, cable):
    path = world.add("Low/One\u2028two\x85.mp3", "lossy.mp3")
    (world.root / "Mine.m3u8").write_text(f"#EXTM3U\n{path.relative_to(world.root)}\n")
    assert cable.send()[0] == 0 and cable.send()[2]["sent"] == 0
    assert (world.to / "Mine.m3u8").read_text() == f"#EXTM3U\n{path.relative_to(world.root)}\n"


def test_smart_playlists_are_current_in_the_copy(world):
    playlist.smart(world.root, world.db)
    world.add("Low/New.flac", "hires.flac")
    world.run()
    assert "Low/New.opus" in (world.to / "24-bit.m3u8").read_text() and "Low/New.flac" in (world.root / "24-bit.m3u8").read_text()


def test_only_songs_that_fit_the_rule(world):
    world.run()
    everything = world.there()
    config.save_user_settings(config.read_settings() | {"phone_rule": "bitdepth:24"})
    code, _, data = world.run()
    fitting = world.there()
    assert code == 0 and fitting < everything and len(data["removed"]) == len(everything) - len(fitting)
    for rule, said in (("bitdept:24", "Did you mean 'bitdepth'"), ("year:1800", "no song fits")):
        config.save_user_settings(config.read_settings() | {"phone_rule": rule})
        code, text, _ = world.run()
        assert code == 1 and said in text and world.there() == fitting, rule
    config.save_user_settings(config.read_settings() | {"phone_rule": ""})
    assert world.run()[0] == 0 and world.there() == everything


# ---- To the phone

ADB = """#!/bin/sh
echo "$@" >> "$FAKE/calls"
if [ "$1" = devices ]; then printf 'List of devices attached\\n'; cat "$FAKE/devices"; exit 0; fi
shift 2; what=$1; shift
if [ -f "$FAKE/left" ]; then left=$(($(cat "$FAKE/left") - 1)); echo $left > "$FAKE/left"; [ $left -lt 0 ] && { echo "device offline" >&2; exit 1; }; fi
case $what in
  shell) exec sh -c "$(printf %s "$1" | sed "s#/sdcard/#$FAKE/sdcard/#g")" ;;
  push) cp "$1" "$(printf %s "$2" | sed "s#^/sdcard/#$FAKE/sdcard/#")" ;;
esac
"""


@pytest.fixture
def cable(world, tmp_path, monkeypatch):
    fake = tmp_path / "fake"
    (fake / "bin").mkdir(parents=True)
    (fake / "sdcard/Music").mkdir(parents=True)
    (fake / "bin/adb").write_text(ADB)
    (fake / "bin/adb").chmod(0o755)
    (fake / "devices").write_text("ABC123\tdevice\n")
    monkeypatch.setenv("FAKE", str(fake))
    monkeypatch.setenv("PATH", f"{fake / 'bin'}:{os.environ['PATH']}")
    on = fake / "sdcard/Music/tunedex"
    return SimpleNamespace(fake=fake, on=on, there=lambda: {str(path.relative_to(on)) for path in on.rglob("*") if path.is_file()} - {phone.RECORD},
                           send=lambda *words: world.run("--push", *(words or ["--yes"])))


def test_send_and_send_again(world, cable):
    world.add("Low/It's $HOME `x` \"q\" & (y).flac", "cd.flac")
    (world.root / "Mine.m3u8").write_text("#EXTM3U\nLow/A.flac\n")
    code, said, data = cable.send()
    assert (code, data["sent"], data["deleted"]) == (0, 5, 0), said
    assert cable.there() == world.there() and all((cable.on / name).read_bytes() == (world.to / name).read_bytes() for name in world.there())
    (cable.on / "own.mp3").write_text("mine")
    (cable.on / "Else").mkdir()
    assert cable.send()[2]["sent"] == 0
    os.utime(world.root / "Low/A.flac")
    (world.root / "Low/B.flac").unlink()
    world.library().items("title:B").get().remove()
    (cable.on / "Low/C.mp3").write_bytes(b"cut")
    code, _, data = cable.send("--dry-run")
    assert (code, data["dry_run"]) == (0, True) and "Low/B.opus" in cable.there()
    code, _, data = cable.send()
    assert (code, data["sent"], data["deleted"]) == (0, 2, 1) and cable.there() == world.there() | {"own.mp3"} and (cable.on / "Else").is_dir()


def test_another_quality_on_the_phone(world, cable):
    cable.send()
    world.set(phone_quality="mp3-320")
    assert cable.send()[2]["deleted"] == 2 and cable.there() == {"Low/A.mp3", "Low/B.mp3", "Low/C.mp3"} and cable.send()[2]["sent"] == 0


def test_a_song_without_its_file_and_its_copy(world, cable):
    cable.send()
    (world.root / "Low/A.flac").unlink()
    (world.to / "Low/A.opus").unlink()
    world.add("Low/D.flac", "cd.flac")
    code, _, data = cable.send()
    assert (code, data["sent"], data["deleted"]) == (1, 1, 0) and {"Low/A.opus", "Low/D.opus"} <= cable.there()


def test_a_file_of_the_person_on_the_phone(world, cable):
    (cable.on / "low").mkdir(parents=True)
    (cable.on / "low/a.opus").write_text("mine")  # A phone knows no upper and lower case.
    code, said, data = cable.send()
    assert code == 1 and "is not of groovedex" in said and data["sent"] == 2 and (cable.on / "low/a.opus").read_text() == "mine" and not (cable.on / "Low/A.opus").exists()


@pytest.mark.parametrize(("devices", "word"), [("", "no phone"), ("A\tdevice\nB\tdevice\n", "more than one"), ("A\tunauthorized\n", "does not allow"), ("A\toffline\n", "no phone")])
def test_no_phone_that_can_be_used(world, cable, devices, word):
    (cable.fake / "devices").write_text(devices)
    code, said, _ = cable.send()
    assert code == 1 and word in said and not world.there()  # Said before the first song is made.


def test_no_adb_and_nobody_to_ask(world, cable, monkeypatch):
    assert cable.send("--json")[0] == 2 and not world.there()
    which = shutil.which
    monkeypatch.setattr(phone.shutil, "which", lambda name: name != "adb" and which(name))
    code, said, _ = cable.send()
    assert code == 1 and "adb is not installed" in said


def test_a_cable_that_is_pulled_out(world, cable):
    """After each call of adb, in turn. No half song has its name, and the next run ends well."""
    for at in range(40):
        world.set(phone_quality="mp3-320" if at % 2 else "")
        (cable.fake / "left").write_text(str(at))
        code, said, _ = cable.send()
        (cable.fake / "left").unlink()
        if code == 0:
            break
        assert "device offline" in said
        for name in cable.there():
            if not name.endswith(".part") and name.endswith((".mp3", ".opus")):
                assert MediaFile(cable.on / name).length == pytest.approx(1, abs=0.1)
        assert cable.send()[0] == 0 and cable.there() == world.there(), at
    assert at > 8


def test_an_error_is_not_an_empty_phone(world, cable):
    cable.send()
    (cable.fake / "left").write_text("1")  # The list comes, the record does not.
    code, said, _ = cable.send()
    assert code == 1 and "does not answer" in said and cable.there() == world.there()
