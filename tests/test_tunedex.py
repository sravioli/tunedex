"""Tests for tunedex: run `uv run pytest`."""

import io
from pathlib import Path

from beetsplug.quality_upgrade import quality
from PIL import Image

from tunedex import check, config, diff, hires, importer, scan
from tunedex.lyrics import formats, tags
from tunedex.text import strip_edition


def test_qrc_keeps_chorus_that_repeats_title():
    body = "\n".join([
        "[0,1000]Lucky You(0,500) - Deftones(500,500)",
        "[1000,1000]Lyrics by(1000,500) X(1500,500)",
        "[2000,1000]First(2000,500) line(2500,500)",
        "[3000,1000]Lucky(3000,500) You(3500,500)",
    ])
    lrc = formats.qrc_to_enhanced_lrc(f'<QrcInfos><Lyric LyricContent="{body}"/></QrcInfos>', "Lucky You", "Deftones")
    lines = lrc.splitlines()
    assert len(lines) == 2, lines
    assert lines[0] == "[00:02.00]<00:02.00>First<00:02.50> line"
    assert lines[1] == "[00:03.00]<00:03.00>Lucky<00:03.50> You"


def test_ttml_word_timing():
    ttml = ('<tt xmlns="http://www.w3.org/ns/ttml"><body><div>'
            '<p begin="1.5s"><span begin="1.5s">Hello</span> <span begin="2s">world</span></p>'
            '</div></body></tt>')
    assert formats.ttml_to_enhanced_lrc(ttml) == ("[00:01.50]<00:01.50>Hello <00:02.00>world", True)


def test_m4a_lyrics_are_read():
    class Audio:
        tags = {"\xa9lyr": ["[00:01.00]<00:01.00>hi"]}
    assert formats.is_word_synced(tags.read_embedded_lyrics(Audio(), Path("a.m4a")))


def image_bytes(size: tuple[int, int], image_format: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size).save(buffer, image_format)
    return buffer.getvalue()


PNG_1200x1000 = image_bytes((1200, 1000), "PNG")
JPEG_400x300 = image_bytes((400, 300), "JPEG")


def test_image_size():
    assert check.image_size(PNG_1200x1000) == (1200, 1000)
    assert check.image_size(JPEG_400x300) == (400, 300)
    assert check.image_size(b"not an image") is None


def test_track_report_across_formats():
    class Picture:
        data = PNG_1200x1000

    class Flac:
        tags = {"TITLE": ["t"], "ARTIST": ["a"], "ALBUM": ["b"], "TRACKNUMBER": ["1"],
                "MUSICBRAINZ_ALBUMID": ["x"], "REPLAYGAIN_TRACK_GAIN": ["-1 dB"],
                "REPLAYGAIN_ALBUM_GAIN": ["-1 dB"], "LYRICS": ["[00:01.00]line"]}
        pictures = [Picture()]
    report = check.track_report(Flac(), Path("a.flac"))
    assert report == {"track_gain": True, "album_gain": True, "cover": True, "cover_size": (1200, 1000),
                      "lyrics": "line", "musicbrainz": True, "missing_tags": [], "junk": False}, report

    class M4a:
        tags = {"\xa9nam": ["t"], "----:com.apple.iTunes:replaygain_track_gain": [b"-1 dB"],
                "----:com.apple.iTunes:MusicBrainz Album Id": [b"x"], "covr": [JPEG_400x300],
                "\xa9cmt": ["Downloaded from PMEDIA"]}
    report = check.track_report(M4a(), Path("a.m4a"))
    assert report == {"track_gain": True, "album_gain": False, "cover": True, "cover_size": (400, 300),
                      "lyrics": "none", "musicbrainz": True,
                      "missing_tags": ["artist", "album", "track number"], "junk": True}, report


def test_config_flags():
    preview = config.make_config(Path("/d"), Path("/x.db"), preview=True)
    assert "copy: no" in preview and "move: no" in preview and "write: no" in preview
    normal = config.make_config(Path("/d"), Path("/x.db"))
    assert "copy: no" in normal and "reflink: auto" in normal and "write: yes" in normal
    assert "- quality_upgrade" in normal and "replaced_dir:" in normal
    assert "- quality_upgrade" not in config.make_config(Path("/d"), Path("/x.db"), force=True)
    moved = config.make_config(Path("/d"), Path("/x.db"), move=True)
    assert "move: yes" in moved and "reflink: no" in moved
    assert "reflink: no" in preview
    assert "incremental_skip_later: yes" in normal


def test_quality_ranking():
    from types import SimpleNamespace as T
    flac16 = T(format="FLAC", bitdepth=16, samplerate=44100, bitrate=600_000)
    flac16_bigger = T(format="FLAC", bitdepth=16, samplerate=44100, bitrate=900_000)
    flac24 = T(format="FLAC", bitdepth=24, samplerate=96000, bitrate=2_500_000)
    mp3 = T(format="MP3", bitdepth=0, samplerate=44100, bitrate=320_000)
    mp3_low = T(format="MP3", bitdepth=0, samplerate=44100, bitrate=128_000)
    assert quality(flac24) > quality(flac16) > quality(mp3) > quality(mp3_low)
    assert quality(flac16_bigger) == quality(flac16)  # Same quality: no churn.
    assert quality(flac16) > quality(T(format="MP3", bitdepth=0, samplerate=44100, bitrate=999_000))


def test_hires_candidates():
    rows = ["Muse\tSunburn\t16", "Muse\tSunburn\t16", "Deftones\tWhite Pony\t24",
            "Deftones\tWhite Pony\t16", "Incubus\tMorning View\t", ""]
    assert hires.hires_candidates(rows) == [("Incubus", "Morning View", 0), ("Muse", "Sunburn", 16)]
    assert hires.qobuz_search_url("Muse", "Sunburn").endswith("search?q=Muse+Sunburn")


def test_import_log_summary():
    log = "\n".join([
        "import started Tue Dec 15 12:10:57 2026",
        "skip /src/Muse/Origin of Symmetry",
        "duplicate-keep /src/Deftones/Gore",
        "asis /other/Album; /other/Album/CD2",
    ])
    assert importer.import_log_summary(log, Path("/src")) == [
        "\nSkipped, no confident match (run `tunedex retry` to choose one) (1):",
        "  Muse/Origin of Symmetry",
        "\nImported as-is, without a MusicBrainz match (1):",
        "  /other/Album",
        "\nAlready in the library: a track replaced the old one only if better quality (1):",
        "  Deftones/Gore",
    ]


def test_incomplete_albums():
    rows = ["45\t11\tMuse - Origin of Symmetry\t/l/a.flac",
            *[f"46\t2\tMuse - Showbiz\t/l/{n}.flac" for n in (1, 2)],
            "47\t\tNo Total\t/l/x.flac"]
    assert check.incomplete_albums(rows) == ["Muse - Origin of Symmetry: 1 of 11 tracks"]


def test_strip_edition():
    assert strip_edition("Nevermind (Remastered 2021)") == "Nevermind"
    assert strip_edition("S.C.I.E.N.C.E. [Explicit] (Deluxe Edition)") == "S.C.I.E.N.C.E."
    assert strip_edition("Origin of Symmetry (XX Anniversary RemiXX)") == "Origin of Symmetry"
    assert strip_edition("Steal This Album!") == "Steal This Album!"
    assert strip_edition("(Remastered)") == ""


def test_diff_libraries():
    hi, cd = (1, 24, 96000, 0), (1, 16, 44100, 0)
    a = {("muse", "showbiz"): {"name": "Muse - Showbiz", "tracks": {"sunburn": "Sunburn", "fillip": "Fillip"}, "quality": cd},
         ("muse", "absolution"): {"name": "Muse - Absolution", "tracks": {"apocalypse": "Apocalypse"}, "quality": cd}}
    b = {("muse", "showbiz"): {"name": "Muse - Showbiz (Remastered)", "tracks": {"sunburn": "Sunburn"}, "quality": hi},
         ("tool", "lateralus"): {"name": "Tool - Lateralus", "tracks": {"parabola": "Parabola"}, "quality": (0, 0, 0, 320_000)}}
    assert diff.diff_libraries(a, b, "A", "B") == [
        "\nOnly in A (1):", "  Muse - Absolution (1 tracks, 16-bit/44.1 kHz)",
        "\nOnly in B (1):", "  Tool - Lateralus (1 tracks, lossy 320 kbps)",
        "\nIn both, but tracks differ (1):", "  Muse - Showbiz: missing in B: Fillip",
        "\nBetter quality in B (1):", "  Muse - Showbiz: 16-bit/44.1 kHz vs 24-bit/96 kHz",
        "\n2 album(s) in A, 2 in B, 1 in both.",
    ]


def test_album_directories(tmp_path):
    root = tmp_path
    for rel in ["Muse/Showbiz/01.flac", "Muse/Absolution/CD1/01.flac", "Muse/Absolution/CD2/01.flac",
                "Tool/01.flac", "Album/CD1/01.flac", "Album/CD2/01.flac"]:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).touch()
    assert scan.album_directories(root) == [root / "Album", root / "Muse/Absolution",
                                          root / "Muse/Showbiz", root / "Tool"]
    assert scan.album_directories(root / "Album") == [root / "Album"]  # one multi-disc album
    assert scan.album_directories(root / "Tool") == [root / "Tool"]  # one album, tracks directly
    assert not scan.still_downloading(root / "Album")
    (root / "Album/CD2/02.flac.!qB").touch()
    assert scan.still_downloading(root / "Album")
    log = (f"import started Tue\nskip {root}/Album/CD1; {root}/Album/CD2\n"
           f"skip {root}/Gone\nasis {root}/Tool\nskip {root}/Muse/Showbiz\nskip {root}/Album\n")
    assert importer.skipped_albums(log) == [root / "Album", root / "Muse/Showbiz"]



def test_parse_album_numbers():
    assert hires.parse_album_numbers("4 1,4", 5) == [1, 4]
    assert hires.parse_album_numbers("", 5) == []
    assert hires.parse_album_numbers("6", 5) is None
    assert hires.parse_album_numbers("0 x", 5) is None



def test_not_imported(tmp_path):
    import os
    import pickle
    statefile = tmp_path / "state.pickle"
    history = {(os.fsencode("/m/Muse/Showbiz"),), (os.fsencode("/m/Tool/Album/CD1"), os.fsencode("/m/Tool/Album/CD2"))}
    statefile.write_bytes(pickle.dumps({"taghistory": history, "tagprogress": {}}))
    albums = [Path("/m/Muse/Showbiz"), Path("/m/Tool/Album"), Path("/m/Muse/Absolution")]
    assert importer.not_imported(albums, statefile) == [Path("/m/Muse/Absolution")]
    assert importer.not_imported(albums, tmp_path / "missing.pickle") == albums
