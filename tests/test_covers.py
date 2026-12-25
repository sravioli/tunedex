"""The covers of the library (007, story 5). The sources are made up."""

import io
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from beets.library import Item
from mediafile import MediaFile
from PIL import Image
from test_groovedex import noise

from groovedex import albums, config, covers, fields, records, replaced

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def picture(path: Path, size: int, color: str, kind: str = "JPEG") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (size, size), color).save(path, kind)
    return path


class Source:
    """As a source of fetchart: `files` are what it has, an exception is what it does."""

    def __init__(self, name, *files):
        self.NAME, self.files = name, files

    def get(self, album, plugin, paths):
        for file in self.files:
            if isinstance(file, Exception):
                raise file
            yield SimpleNamespace(path=None, url=f"https://covers/{file.name}", file=file)

    def fetch_image(self, candidate, plugin):
        candidate.path = os.fsencode(candidate.file)

    def cleanup(self, candidate):
        pass


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    folder = root / "Art/2001 - Alb"
    noise(folder / "01-01 - One.flac", title="One", track=1)
    library = fields.open_library(root, db)
    album = library.add_album([Item.from_path(os.fsencode(folder / "01-01 - One.flac"))])
    album.artpath = os.fsencode(picture(folder / "cover.jpg", 500, "red"))
    album.store()
    return SimpleNamespace(root=root, db=db, folder=folder, tmp=tmp_path, data=config.organizer_data_dir(),
                           album=lambda: fields.open_library(root, db).albums().get())


def color(data: bytes) -> str:
    red, _, blue = Image.open(io.BytesIO(data)).convert("RGB").getpixel((5, 5))
    return "red" if red > 200 else "blue" if blue > 200 else "other"


def embedded(world) -> str:
    return color(MediaFile(world.folder / "01-01 - One.flac").art)


def test_the_list_then_one_of_it_and_back(world, monkeypatch, capfd):
    big = picture(world.tmp / "big.png", 3500, "blue", "PNG")
    broken = world.tmp / "broken.jpg"
    broken.write_bytes(b"\xff\xd8 no picture")
    plugin = SimpleNamespace(sources=[Source("Down", requests.ConnectionError("no route")), Source("Shop", broken, big), Source("Again", big), Source("Else", picture(world.tmp / "small.jpg", 600, "green"))])
    monkeypatch.setattr(covers, "fetcher", lambda *_: plugin)
    before = {path: path.read_bytes() for path in world.root.rglob("*") if path.is_file()}
    with records.recording("album cover", True):
        assert covers.run(world.root, world.db, world.data, world.folder, None, None) == 0
        records.result(0)
    listed = json.loads(capfd.readouterr().out.splitlines()[-1])["data"]["covers"]
    assert listed == [{"number": 1, "source": "Shop", "width": 3000, "height": 3000, "link": "https://covers/big.png"},
                      {"number": 2, "source": "Else", "width": 600, "height": 600, "link": "https://covers/small.jpg"}]
    assert before == {path: path.read_bytes() for path in world.root.rglob("*") if path.is_file()}

    assert covers.run(world.root, world.db, world.data, world.folder, 1, None) == 0
    assert color(world.album().art_filepath.read_bytes()) == embedded(world) == "blue" and world.album().art_source == "Shop"
    kept = replaced.replaced_dir(world.db)
    [old] = replaced.covers(kept)
    assert color(old.read_bytes()) == "red" and not replaced.files(kept)
    capfd.readouterr()
    albums.manage_replaced(world.root, world.db, world.data, [], [], yes=False)
    assert f"{old.relative_to(kept)} (cover)" in capfd.readouterr().out
    assert albums.manage_replaced(world.root, world.db, world.data, [old], [], yes=True) == 0
    assert color(world.album().art_filepath.read_bytes()) == embedded(world) == "red"
    assert [color(path.read_bytes()) for path in replaced.covers(kept)] == ["blue"]
    with pytest.raises(ValueError, match="no cover 7"):
        covers.run(world.root, world.db, world.data, world.folder, 7, None)


def test_your_own_cover(world, monkeypatch):
    mine = picture(world.tmp / "mine.jpg", 1200, "blue")
    assert covers.run(world.root, world.db, world.data, world.folder, None, str(mine)) == 0
    assert embedded(world) == "blue" and mine.exists()
    (world.tmp / "text.jpg").write_text("no")
    for wrong, said in ((world.tmp / "text.jpg", "not a picture"), (world.tmp / "gone.jpg", "no such file"), ("http://x/y.jpg", "https")):
        with pytest.raises(ValueError, match=said):
            covers.run(world.root, world.db, world.data, world.folder, None, str(wrong))
    assert embedded(world) == "blue" and world.album().art_filepath.exists()

    class Answer(io.BytesIO):
        def raise_for_status(self): ...

        def iter_content(self, size):
            yield from iter(lambda: self.read(size), b"")
    red = picture(world.tmp / "red.jpg", 1100, "red").read_bytes()
    monkeypatch.setattr(covers.requests, "get", lambda link, **_: Answer(red))
    assert covers.run(world.root, world.db, world.data, world.folder, None, "https://x/red.jpg") == 0 and embedded(world) == "red"
    monkeypatch.setattr(covers, "MAX_DOWNLOAD", 100)
    with pytest.raises(config.Failed, match="larger than"):
        covers.run(world.root, world.db, world.data, world.folder, None, "https://x/red.jpg")


def test_albums_without_a_good_cover(world, capfd):
    noise(world.root / "Art/2002 - None/1.flac", title="Two", track=1, album="None")
    library = fields.open_library(world.root, world.db)
    library.add_album([Item.from_path(os.fsencode(world.root / "Art/2002 - None/1.flac"))])
    plugin = SimpleNamespace(sources=[Source("Small", picture(world.tmp / "s.jpg", 700, "green")), Source("Shop", picture(world.tmp / "b.jpg", 1500, "blue"))])
    assert covers.missing(world.root, world.db, world.data, plugin) == 0
    assert [color(album.art_filepath.read_bytes()) for album in fields.open_library(world.root, world.db).albums()] == ["blue", "blue"]
    assert len(replaced.covers(replaced.replaced_dir(world.db))) == 1
    capfd.readouterr()
    covers.missing(world.root, world.db, world.data, SimpleNamespace(sources=[]))
    assert "Looked for 0 album(s)" in capfd.readouterr().out


def test_a_cover_that_is_only_in_the_songs_is_kept_too(world):
    album = world.album()
    media = MediaFile(world.folder / "01-01 - One.flac")
    media.art = album.art_filepath.read_bytes()
    media.save()
    album.art_filepath.unlink()
    covers.run(world.root, world.db, world.data, world.folder, None, str(picture(world.tmp / "mine.jpg", 1200, "blue")))
    [old] = replaced.covers(replaced.replaced_dir(world.db))
    assert color(old.read_bytes()) == "red" and embedded(world) == "blue"


def test_a_removed_album_comes_back_with_its_cover(world):
    assert albums.remove(world.root, world.db, world.data, world.folder, yes=True) == 0 and not world.folder.exists()
    assert albums.manage_replaced(world.root, world.db, world.data, [Path("Art")], [], yes=True) == 0
    assert color(world.album().art_filepath.read_bytes()) == "red" and world.album().art_filepath.parent == world.folder
    assert not replaced.covers(replaced.replaced_dir(world.db))


def test_beets_still_has_the_sources_that_we_list():
    """`sources` is internal to fetchart. If this fails after an update of beets, `groovedex album cover` finds nothing."""
    import subprocess
    import sys
    code = """
from pathlib import Path
from groovedex import covers
plugin = covers.fetcher(Path("/tmp/none/lib"), Path("/tmp/none/x.db"))
print(*dict.fromkeys(source.ID for source in plugin.sources), all(callable(source.get) and callable(source.fetch_image) and source.NAME for source in plugin.sources))"""
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert run.stdout.split() == ["filesystem", "coverart", "itunes", "amazon", "albumart", "cover_art_url", "deezer", "True"], run.stderr
