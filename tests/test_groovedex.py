"""Tests for groovedex: run `uv run pytest`."""

import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from beetsplug.quality_upgrade import quality
from groovedex import check, config, diff, hires, importer, missing, scan, strays
from groovedex.lyrics import formats, tags
from groovedex.text import strip_edition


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
    import yaml
    preview = config.make_config(Path("/d"), Path("/x.db"), preview=True)
    assert "copy: no" in preview and "move: no" in preview and "write: no" in preview
    normal = config.make_config(Path("/d"), Path("/x.db"))
    assert '"*(HTOA)*"]' in normal
    assert "copy: no" in normal and "reflink: auto" in normal and "write: yes" in normal
    assert "- quality_upgrade" in normal and "replaced_dir:" in normal
    assert "keep_all: no" in normal
    forced = config.make_config(Path("/d"), Path("/x.db"), force=True)
    assert "- quality_upgrade" in forced and "keep_all: yes" in forced  # --force keeps the old files too.
    assert "- exact_art\n  - deezer_art\n  - fetchart" in normal and "cover_art_url, deezer]" in normal
    partial = config.make_config(Path("/d"), Path("/x.db"), partial=True)
    assert "missing_tracks: strong" in partial and "missing_tracks: 0.0" in partial and "extra_tags: [year]\n" in partial
    assert "max_rec" not in normal and "extra_tags: [year, tracks]" in normal
    # --fingerprint must not lower the score of a match.
    weights = yaml.safe_load(config.make_config(Path("/d"), Path("/x.db"), fingerprint=True, partial=True))["match"]["distance_weights"]
    assert weights == {"data_source": 0.0, "missing_tracks": 0.0}
    assert "- lyrics" not in normal and "- keep_lyrics" in normal  # beets takes the first result unchecked.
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
        "\nSkipped, no confident match (run `groovedex import --skipped` to choose one) (1):",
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


def test_overlapping_albums():
    row = lambda album_id, name, title: f"{album_id}\t\t{name}\tTyler\t{title}\t/l/{title}.flac"
    rows = [*(row("1", "CHROMAKOPIA", t) for t in ("St. Chroma", "Noid", "Like Him")),
            row("2", "CHROMAKOPIA +", "St. Chroma"), row("2", "CHROMAKOPIA +", "Like Him (feat. Lola)"),
            row("3", "Estate Sale", "Noid"), row("3", "Estate Sale", "WHARF TALK"),
            row("4", "Other", "Noid") .replace("Tyler", "Muse"),
            row("5", "Live", "Intro"), row("5", "Live", "Outro")]  # Generic titles share nothing.
    assert check.overlapping_albums(rows) == [
        "CHROMAKOPIA +: all its tracks are also in CHROMAKOPIA, `groovedex dedupe` can remove it",
        "Estate Sale: 1 of 2 tracks are also in CHROMAKOPIA"]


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



def test_albums_deep_in_a_discography(tmp_path):
    albums = tmp_path / "Evanescence - Discography" / "Albums"
    for name in ("2000 - Origin/1", "2003 - Fallen (2CD)/CD1/1", "2003 - Fallen (2CD)/CD2/1", "2003 - Fallen (2CD)/Bonus/1",
                 "2006 - The Open Door/1", "2006 - The Open Door/Live/1", "2006 - The Open Door/Demos/1", "2011 - Evanescence/FLAC/1"):
        (albums / name).parent.mkdir(parents=True, exist_ok=True)
        (albums / f"{name}.flac").touch()
    (albums / "2000 - Origin" / "Scans").mkdir()
    assert [album.name for album in scan.album_directories(tmp_path)] == [
        "2000 - Origin", "2003 - Fallen (2CD)", "2006 - The Open Door", "2011 - Evanescence"]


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


def test_playlist_read_and_match(tmp_path):
    from groovedex import playlist
    exported = tmp_path / "road_trip.csv"
    exported.write_text(
        '"Track URI","Track Name","Album Name","Artist Name(s)","Duration (ms)","ISRC"\n'
        '"spotify:track:1","Bored","Adrenaline","Deftones;Some Guest","246000","USMV29500022"\n'
        '"spotify:track:2","Smells Like Teen Spirit - Remastered 2021","Nevermind","Nirvana","301000",""\n'
        '"spotify:track:3","She\'s So Unusual","Unusual","Cyndi Lauper","200000",""\n'
        '"spotify:track:4","Muscle Museum","Showbiz","Muse","220000",""\n', encoding="utf-8")
    wanted = playlist.read_exportify(exported)
    assert [song.title for song in wanted][:2] == ["Bored", "Smells Like Teen Spirit - Remastered 2021"]
    assert wanted[0].duration == 246.0 and wanted[0].isrc == "USMV29500022"
    assert wanted[0].artists == ["Deftones", "Some Guest"]

    def track(title, artist, album, duration, isrcs=(), quality=(16, 44100)):
        return playlist.Track(title, playlist.norm_match(artist), album, duration, set(isrcs),
                              tmp_path / f"{title}.flac", quality)
    library = [
        track("Bored", "Deftones", "Adrenaline", 246.5, ["USMV29500022"]),
        track("Smells Like Teen Spirit", "Nirvana", "Nevermind", 301.0),
        track("Smells Like Teen Spirit", "Nirvana", "Nevermind (Remastered 2021)", 301.2, quality=(24, 96000)),
        track("Muscle Musuem", "Muse", "Showbiz", 221.0),  # Misspelled in the tags.
        track("Muscle Museum", "Some Cover Band", "Covers", 220.0),
    ]
    results = playlist.match(wanted, library)
    assert [how for _, _, how in results] == ["isrc", "title", "", "close title"]
    assert results[1][1].quality == (24, 96000)  # Same album after stripping the edition: best quality.
    assert results[3][1].artist == "muse"

    output = tmp_path / "Road trip.m3u8"
    text = playlist.m3u8_text(output, "Road trip", [(song, found) for song, found, _ in results if found])
    lines = text.splitlines()
    assert lines[:4] == ["#EXTM3U", "#PLAYLIST:Road trip", "#EXTINF:246,Deftones, Some Guest - Bored", "Bored.flac"]


def test_finished_downloads(tmp_path):
    import os
    import time

    from groovedex import playlist
    since = time.time() - 1
    (tmp_path / "Mix.csv").write_text("")  # Firefox: empty until the download is done.
    (tmp_path / "Mix.csv.part").write_text("partial")
    (tmp_path / "Old.csv").write_text("old")  # Downloaded before the command started.
    os.utime(tmp_path / "Old.csv", (since - 100, since - 100))
    assert playlist.finished_downloads(tmp_path, since) == {}
    (tmp_path / "Mix.csv.part").unlink()
    (tmp_path / "Mix.csv").write_text("Track Name\n")
    assert playlist.finished_downloads(tmp_path, since) == {tmp_path / "Mix.csv": 11}


def test_playlist_update():
    from groovedex import playlist
    assert playlist.title_key("Pollution - Album Version (Edited)") == playlist.title_key("Pollution")
    assert playlist.title_key("Song 2 - 2012 Remaster") == playlist.title_key("Song 2")
    assert playlist.title_key("Run - Live") != playlist.title_key("Run")
    assert playlist.title_key("Sour (edited)") == playlist.title_key("Sour [Clean Version]") == playlist.title_key("Sour (Explicit)")
    assert playlist.title_key("Come (Come Clean)") != playlist.title_key("Come")
    assert playlist.title_key("Sour (Radio Edit)") == playlist.title_key("Sour - Radio Edit") == playlist.title_key("Sour")
    from groovedex.text import version_kind
    assert [version_kind(t) for t in ("Sour (edited)", "Pollution - Album Version (Edited)", "Sour - Clean",
                                      "Sour [Radio Edit]", "Sour", "Sour (Explicit)", "Come (Come Clean)")] == [
        "clean", "clean", "clean", "radio", "explicit", "explicit", "explicit"]
    # An unmarked title: MusicBrainz's disambiguation decides.
    assert [version_kind("St. Chroma", d) for d in ("clean", "explicit", "album version – dirty", "single edit", "")] == [
        "clean", "explicit", "explicit", "radio", "explicit"]
    assert version_kind("Sour (edited)", "explicit") == "clean"  # The title wins.
    assert playlist.title_key("Weathered (edit)") == playlist.title_key("Weathered")
    assert version_kind("Weathered (edit)") == version_kind("Weathered (Single Edit)") == "radio"
    # Another take is another song; an edition is not.
    assert playlist.title_key("Dancing (Acoustic Version)") != playlist.title_key("Dancing")
    assert playlist.title_key("Dancing (Live Version)") != playlist.title_key("Dancing")
    assert playlist.title_key("Dancing (2011 Version)") == playlist.title_key("Dancing")
    assert playlist.playlist_name(Path("Road_Trip (1).csv")) == "Road Trip"
    assert playlist.playlist_name(Path("Jam(2).csv")) == "Jam"
    old = "#EXTM3U\n#EXTINF:1,a\nA/1.flac\n#EXTINF:1,b\nB/2.flac\n"
    new = "#EXTM3U\n#EXTINF:1,b\nB/2.flac\n#EXTINF:1,c\nC/3.flac\n"
    assert playlist.playlist_changes(old, new, Path("/m")) == (["c"], ["a"])
    # The same file written with another relative path is no change.
    assert playlist.playlist_changes(old, old.replace("A/1.flac", "A/../A/1.flac"), Path("/m")) == ([], [])


def test_flac_without_lyrics_is_read():
    from mutagen._vorbis import VCommentDict
    from mutagen.flac import FLAC

    class Flac(FLAC):
        def __init__(self):
            self.tags = VCommentDict()  # Raises ValueError for the MP4 key ©lyr.
    assert tags.read_embedded_lyrics(Flac(), Path("a.flac")) == ""


def test_keep_lyrics_reads_unsyncedlyrics(tmp_path):
    import shutil
    import subprocess

    from mutagen.flac import FLAC

    from beetsplug.keep_lyrics import other_lyrics
    if not (shutil.which("flac") and shutil.which("ffmpeg")):
        pytest.skip("needs flac and ffmpeg")
    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                    "-t", "0.1", str(wav)], check=True)
    subprocess.run(["flac", "-s", str(wav), "-o", str(tmp_path / "a.flac")], check=True)
    audio = FLAC(tmp_path / "a.flac")
    audio["UNSYNCEDLYRICS"] = "[00:01.00]line"
    audio.save()
    assert other_lyrics(str(tmp_path / "a.flac")) == "[00:01.00]line"
    assert other_lyrics(str(tmp_path / "missing.flac")) == ""


def library_item(library: Path, name: str, **fields):
    from beets.library import Item
    path = library / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(name)
    item = Item(artist="Muse", title=Path(name).name, **fields)
    item.path = os.fsencode(path)
    return item


def test_quality_upgrade_moves_replaced_files(tmp_path, monkeypatch):
    from beets import config as beets_config
    from beets.importer import tasks

    from beetsplug.quality_upgrade import QualityUpgradePlugin
    library, replaced = tmp_path / "lib", tmp_path / "replaced"
    monkeypatch.setattr(tasks, "resolve_upgrade", tasks.resolve_upgrade)  # Undone after the test.
    beets_config["directory"] = str(library)
    beets_config["quality_upgrade"].set({"replaced_dir": str(replaced), "keep_all": False})
    plugin = QualityUpgradePlugin()
    cd = dict(format="FLAC", bitdepth=16, samplerate=44100)
    old = [library_item(library, "A/a", **cd), library_item(library, "A/b", **cd), library_item(library, "A/c", **cd)]
    new = [library_item(tmp_path, "src/a", format="FLAC", bitdepth=24, samplerate=96000),  # Better.
           library_item(tmp_path, "src/b", **cd),  # Equal: no churn.
           library_item(tmp_path, "src/d", **cd)]  # Not in the library yet.
    kept, superseded = plugin.resolve_upgrade(new, old, ["artist", "title"])
    assert [i.title for i in kept] == ["a", "d"] and superseded == [old[0]]
    for item in old:  # beets removes only the superseded ones; the others must stay put.
        plugin.keep_replaced_file(item)
    assert (replaced / "A/a").exists() and (library / "A/b").exists() and not (library / "A/a").exists()
    # A second replacement of the same file name never overwrites the first.
    again = library_item(library, "A/a")
    plugin.superseded.add(again.path)
    plugin.keep_replaced_file(again)
    assert (replaced / "A/a").read_text() == (replaced / "A/a.1").read_text() == "A/a"

    beets_config["quality_upgrade"]["keep_all"] = True  # --force: every removed file is kept.
    forced = QualityUpgradePlugin()
    forced.keep_replaced_file(old[2])
    assert (replaced / "A/c").exists() and not (library / "A/c").exists()


def test_exact_art_drops_itunes_guesses():
    from beetsplug import exact_art, fetchart
    match = fetchart.MetadataMatch
    candidates = [type("C", (), {"match": m})() for m in (match.EXACT, match.FALLBACK)]
    get = exact_art.without_guesses(lambda self, *a, **k: iter(candidates))
    assert [c.match for c in get(None)] == [match.EXACT]


def test_loose_tracks_in_source_are_listed(tmp_path):
    for rel in ["Album/01.flac", "Album/Bonus/13.flac"]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).touch()
    assert scan.album_directories(tmp_path / "Album") == [tmp_path / "Album/01.flac", tmp_path / "Album/Bonus"]


def test_deezer_art_takes_only_the_same_album():
    from beetsplug.deezer_art import exact_matches
    results = [{"artist": {"name": "Muse"}, "title": "Absolution XX Anniversary", "cover_xl": "xx"},
               {"artist": {"name": "Muse"}, "title": "Sing for Absolution", "cover_xl": "single"},
               {"artist": {"name": "Luke Richards"}, "title": "Absolution", "cover_xl": "other"},
               {"artist": {"name": "MUSE"}, "title": "Absolution", "cover_xl": "right"},
               {"artist": {"name": "Muse"}, "title": "Absolution"}]  # No cover.
    assert exact_matches(results, "Muse", "Absolution") == ["right"]


def test_missing_tracks_become_spotify_links(tmp_path):
    from groovedex import playlist
    assert playlist.spotify_link("spotify:track:4uLU6hMCjMI75M1A2tKUQC") == "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
    assert playlist.spotify_link("spotify:local:Artist:Album:Song:200") is None
    assert playlist.spotify_link("") is None
    song = lambda uri: playlist.Wanted("t", ["a"], "b", None, "", uri)
    links = tmp_path / "Jam - missing.txt"
    assert playlist.write_missing_links(links, [song("spotify:track:A"), song("spotify:local:x:y:z:1")])
    assert links.read_text() == "https://open.spotify.com/track/A\n"
    assert not playlist.write_missing_links(links, []) and not links.exists()  # Nothing missing: old list removed.


def test_group_missing():
    out = ("Foo Fighters - Wasting Light\t3\tDear Rosemary\nFoo Fighters - Wasting Light\t4\tWhite Limo\n"
           "Creed - Human Clay\t1\tAre You Ready?\n\n")
    assert missing.group_missing(out) == [
        "  Creed - Human Clay (1 missing):", "    1. Are You Ready?",
        "  Foo Fighters - Wasting Light (2 missing):", "    3. Dear Rosemary", "    4. White Limo"]


def test_hi_res_one_by_one(tmp_path, monkeypatch, capsys):
    answers = iter(["maybe", "n", "y", "", "q"])  # A wrong answer is asked again.
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(hires, "NO_HIRES_PATH", tmp_path / "no-hires.txt")
    opened = []
    monkeypatch.setattr(hires.webbrowser, "open_new_tab", opened.append)
    albums = [("A", "One", 16), ("B", "Two", 16), ("C", "Three", 16), ("D", "Four", 16), ("E", "Five", 16)]
    recorded = {"Z - Old"}
    hires.check_one_by_one(albums, recorded)
    assert (tmp_path / "no-hires.txt").read_text() == "A - One\n"
    assert len(opened) == 4  # Stopped at the fourth album: the fifth never opened.
    assert "On Qobuz in Hi-Res (1):\n  B - Two" in capsys.readouterr().out


def test_genius_title_header_is_dropped():
    from groovedex.lyrics.providers import clean_genius
    assert clean_genius('[Testo di "27"]\n\n[Strofa 1]\nGuarda che bello') == "[Strofa 1]\nGuarda che bello"
    assert clean_genius('[Testo di "Karaoke" ft. Marta Del Grandi]\n\nCiao') == "Ciao"
    assert clean_genius("[Verse 1]\nIt's bugging me") == "[Verse 1]\nIt's bugging me"
    assert clean_genius('[Testo di "Riverchild"]\n\n[Strumentale]') == "[Instrumental]"


def test_missing_tracks_csv(tmp_path):
    from groovedex import playlist
    out = "Pearl Jam - Ten\t05\tBlack\tPearl Jam\tTen\t5:43\tabc\nbad row\n"
    songs = missing.missing_songs(out)
    assert [(s.title, s.artists, s.album, s.duration) for s in songs] == [("Black", ["Pearl Jam"], "Ten", 343)]
    path = tmp_path / "missing.csv"
    assert playlist.write_missing(path, songs)
    assert path.read_text() == ("Track Name,Artist Name(s),Album Name,Duration (ms),ISRC,Track URI\n"
                                "Black,Pearl Jam,Ten,343000,,\n")
    assert [str(s) for s in playlist.read_exportify(path)] == ["Pearl Jam - Black (Ten)"]  # Readable back.
    assert not playlist.write_missing(path, []) and not path.exists()
    m3u = tmp_path / "missing.m3u8"
    spotify = playlist.Wanted("Jam", ["A", "B"], "X", None, "", "spotify:track:ID")
    assert playlist.write_missing(m3u, [*songs, spotify])
    assert m3u.read_text() == ("#EXTM3U\n#EXTINF:343,Pearl Jam - Black\nhttps://musicbrainz.org/recording/abc\n"
                               "#EXTINF:-1,A, B - Jam\nhttps://open.spotify.com/track/ID\n")


def test_redundant_albums():
    from types import SimpleNamespace

    from groovedex import dedupe
    track = lambda title, total, bits=16: SimpleNamespace(title=title, trackdisambig="", albumtotal=total, format="FLAC",
                                                          bitdepth=bits, samplerate=44100, bitrate=0)
    standard = [track(t, 2) for t in ("A", "B")]
    albums = {1: ("Standard", "X", standard), 2: ("Deluxe", "X", [*(track(t, 3) for t in ("A", "B (feat. Y)")), track("C", 3)]),
              3: ("Single", "X", [track("A", 2, bits=24)]), 4: ("Other artist", "Z", [track("A", 1)])}
    assert dedupe.redundant_albums(albums) == [
        (1, 2, [], []),
        (3, 2, ["Single is incomplete (1 of 2 tracks)", "its copy is better quality: A"], [])]
    # standard: the deluxe edition (the larger release) goes, with its bonus track.
    del albums[3]
    assert dedupe.redundant_albums(albums, prefer="standard") == [(2, 1, [], ["C"])]
    # A deluxe album holding fewer tracks than its standard edition is removed either way: nothing is lost.
    albums = {1: ("Standard", "X", standard), 2: ("Deluxe", "X", [track("A", 3)])}
    assert dedupe.redundant_albums(albums, prefer="standard") == [(2, 1, ["Deluxe is incomplete (1 of 3 tracks)"], [])]


def test_repeated_titles():
    row = lambda album_id, title: f"{album_id}\t\tWolf\tTyler\t{title}\t\t\t/l/{title}.flac"
    rows = [row("1", "Domo 23"), row("1", "Domo23"), row("1", "Skit"), row("1", "Skit"), row("2", "Domo23"),
            row("1", "Weathered"), row("1", "Weathered (edit)")]  # Another version is no copy.
    assert check.repeated_titles(rows) == ["Wolf: 2 copies of Domo 23"]


def test_keep_version():
    from types import SimpleNamespace

    from groovedex import dedupe
    track = lambda title: SimpleNamespace(title=title, trackdisambig="", albumtotal=0, format="FLAC", bitdepth=16, samplerate=44100, bitrate=0)
    albums = {1: ("Explicit", "X", [track("A"), track("B")]),
              2: ("Clean deluxe", "X", [track("A (edited)"), track("B"), track("C")])}
    assert dedupe.redundant_albums(albums) == [(1, 2, [], [])]
    assert dedupe.redundant_albums(albums, keep="explicit") == [(1, 2, ["only it has the explicit version of: A"], [])]
    assert dedupe.redundant_albums(albums, keep="clean") == [(1, 2, [], [])]
    albums[1] = ("Radio", "X", [track("B (Radio Edit)")])
    assert dedupe.redundant_albums(albums, keep="radio") == [(1, 2, ["only it has the radio version of: B (Radio Edit)"], [])]


def test_missing_leaves_out_owned_and_live():
    from types import SimpleNamespace

    from groovedex import missing
    item = lambda title, recording, length=197.0, album="CHROMAKOPIA", path="/l/a.flac": SimpleNamespace(
        title=title, trackdisambig="", mb_trackid=recording, albumartist="Tyler", album=album, length=length, path=path.encode())
    items = [item("St. Chroma", "std-1", path="/l/1.flac"), item("Noid", "std-2", 280.0, path="/l/2.flac"),
             item("Darling, I", "std-3", 253.0, path="/l/3.flac"), item("Sour", "x", 212.9, "Three", "/l/4.flac")]
    row = lambda title, length, recording, disamb="", types="album": "\t".join(
        ["Tyler - CHROMAKOPIA +", "01", title, "Tyler", "CHROMAKOPIA +", length, recording, "Tyler", disamb, types])
    out = "\n".join([
        row("Mother", "3:00", "dlx-0"),                   # Not in the library.
        row("Noid", "4:40", "std-2"),                     # Same recording.
        row("St. Chroma", "3:17", "dlx-1"),               # AcoustID: the standard file is this recording too.
        row("Darling, I", "4:13", "dlx-3"),               # AcoustID knows the file as another recording only.
        row("Sour (edited)", "3:33", "dlx-4"),            # Another version.
        row("Like Him (Live)", "4:38", "dlx-5"),          # Live, by its title.
        row("Balloon", "3:00", "dlx-6", "live, 2025-01-01: Coachella")])  # Live, by its disambiguation.
    lookup = {"/l/1.flac": {"std-1", "dlx-1"}, "/l/3.flac": {"std-3"}}.get
    kept, dropped = missing.leave_out(out, items, lookup=lambda path: lookup(str(path)))
    assert [r.split("\t")[2] for r in kept.splitlines()] == ["Mother", "Darling, I", "Sour (edited)"]
    assert dropped == ["  Tyler - CHROMAKOPIA +: Noid (same recording in CHROMAKOPIA)",
                       "  Tyler - CHROMAKOPIA +: St. Chroma (same audio in CHROMAKOPIA, by AcoustID)",
                       "  Tyler - CHROMAKOPIA +: Like Him (Live) (live)", "  Tyler - CHROMAKOPIA +: Balloon (live)"]
    # Without AcoustID (or when it does not know a file), the same title and length decide.
    kept, dropped = missing.leave_out(out, items, fingerprint=False, live=True)
    assert [r.split("\t")[2] for r in kept.splitlines()] == ["Mother", "Sour (edited)", "Like Him (Live)", "Balloon"]


def test_dedupe_compares_audio():
    from types import SimpleNamespace

    from groovedex import dedupe
    track = lambda title, path: SimpleNamespace(title=title, trackdisambig="", albumtotal=0, format="FLAC", bitdepth=16,
                                                samplerate=44100, bitrate=0, path=path.encode())
    albums = {1: ("Standard", "X", [track("A", "/s/a"), track("B", "/s/b")]),
              2: ("Deluxe", "X", [track("A", "/d/a"), track("B", "/d/b"), track("C", "/d/c")])}
    scores = {("/s/a", "/d/a"): 0.99, ("/s/b", "/d/b"): 0.52}  # B: a live take under the same title.
    compare = lambda first, second: scores[(str(first), str(second))]
    assert dedupe.redundant_albums(albums, compare=compare) == [
        (1, 2, ["its audio is another song than the kept copy: B"], [])]
    assert dedupe.redundant_albums(albums, compare=lambda first, second: None) == [(1, 2, [], [])]  # Unknown: no reason.


def test_live_tracks():
    row = lambda album_id, name, title, disamb="", types="album": "\t".join(
        [album_id, "", name, "Nirvana", title, disamb, types, f"/l/{title}.flac"])
    rows = [row("1", "Nirvana - Nevermind", "Lithium"), row("1", "Nirvana - Nevermind", "Polly (Live)"),
            row("1", "Nirvana - Nevermind", "Breed", "live, 1991-10-31: Paramount Theatre"),
            *(row("2", "Nirvana - Unplugged", t, types="album; live") for t in ("About a Girl", "Polly")),
            row("3", "Nirvana - Bleach", "Love Buzz (Lively mix)")]  # "Lively" is not "live".
    assert check.live_tracks(rows) == ["Nirvana - Nevermind: Polly (Live), Breed",
                                       "Nirvana - Unplugged: all 2 tracks (a live album)"]


def test_missing_keep_version():
    from types import SimpleNamespace

    from groovedex import missing
    items = [SimpleNamespace(title="Noid", trackdisambig="explicit", mb_trackid="std", albumartist="Tyler",
                             album="CHROMAKOPIA", length=280.0, path=b"/l/1.flac")]
    out = "\t".join(["Tyler - CHROMAKOPIA +", "03", "Noid", "Tyler", "CHROMAKOPIA +", "4:40", "dlx", "Tyler", "clean", "album"])
    assert missing.leave_out(out, items, fingerprint=False)[0] == out  # The clean version: not in the library.
    assert missing.leave_out(out, items, fingerprint=False, keep="explicit") == (
        "", ["  Tyler - CHROMAKOPIA +: Noid (you have the explicit version in CHROMAKOPIA)"])
    assert missing.leave_out(out, items, fingerprint=False, keep="clean")[0] == out


def test_import_log_summary_of_one_album_folder():
    log = "duplicate-keep /dl/Creed - Weathered\n"
    assert importer.import_log_summary(log, Path("/dl/Creed - Weathered"))[1:] == ["  /dl/Creed - Weathered"]


def album(name, numbers, total=0, artist="Deftones", path=None, **fields):
    from groovedex.strays import Album, Track
    return Album(artist, name, [Track(1, n, total, f"song {n}") for n in numbers], path and Path(path), **fields)


def test_strays_plan():
    from groovedex.strays import plan
    def names(folders):
        return [str(folder.path) for folder in folders]
    # The stray sorts first, but the larger folder is the album.
    stray, main = album("Wrist", [2], path="A"), album("Wrist", [1, 3], 3, path="B")
    other = album("Gore", [1, 2], 2, path="C")
    result = plan([stray, main, other], [])
    assert (names(result.normal), names(result.incomplete), names(result.strays)) == (["C"], ["B"], ["A"])
    # Two whole editions are two albums; so is an album with holes that nothing fills.
    result = plan([album("Gore (Deluxe)", [1, 2, 3], 3, path="D"), other, main], [])
    assert (names(result.normal), result.incomplete, result.strays) == (["B", "C", "D"], [], [])
    # Songs for an album of the library; a whole copy of a whole album is an upgrade, not a stray.
    library = [album("Wrist", [1, 3], 3, id=1), album("Gore", [1, 2], 2, id=2)]
    result = plan([stray, other], library)
    assert (names(result.normal), names(result.strays)) == (["C"], ["A"])
    # --force replaces an album by an equally large folder, never by a few songs.
    result = plan([stray, main], library, force=True)
    assert (names(result.normal), names(result.strays)) == (["B"], ["A"])
    # Without an artist or album tag nothing is grouped.
    assert not plan([album("", [2], path="A"), album("", [1, 3], path="B")], []).strays


def test_grown_folders_are_imported_again(tmp_path):
    import pickle

    from groovedex import strays
    record, statefile = tmp_path / "x.folders.json", tmp_path / "state.pickle"
    assert strays.grown({"/m/A": ["1", "2"]}, strays.read_contents(record)) == []  # Imported by an older groovedex.
    strays.write_contents(record, {"/m/A": ["1", "2"]})
    strays.write_contents(record, {"/m/A": ["1"]})  # A moved file stays known.
    known = strays.read_contents(record)
    assert strays.grown({"/m/A": ["2"], "/m/B": ["1"]}, known) == []
    assert strays.grown({"/m/A": ["2", "3"]}, known) == [Path("/m/A")]
    history = {(b"/m/A",), (b"/m/B/CD1", b"/m/B/CD2"), (b"/m/C",)}
    statefile.write_bytes(pickle.dumps({"taghistory": history, "tagprogress": {}}))
    strays.forget(statefile, [Path("/m/A"), Path("/m/B")])
    assert pickle.loads(statefile.read_bytes())["taghistory"] == {(b"/m/C",)}


def test_fake_quality_is_detected():
    import numpy as np

    from groovedex.spectrum import judge
    rate = 96000
    noise = np.random.default_rng(1).normal(0, 0.1, rate * 4)
    spectrum = np.fft.rfft(noise)
    spectrum[np.fft.rfftfreq(len(noise), 1 / rate) > 22000] = 0
    upsampled = np.fft.irfft(spectrum)
    def pcm(signal):
        return (np.stack([signal, signal], axis=1) * 2**31).astype("<i4") & ~0xFF
    assert judge(pcm(noise), rate, 24) == []
    assert "upsampled" in judge(pcm(upsampled), rate, 24)[0]
    assert judge(pcm(noise) & ~0xFFFF, rate, 24) == ["24-bit file with only 16-bit audio in it"]
    assert judge(np.zeros((rate, 2), dtype="<i4"), rate, 24) == []  # Silence.


def test_genuine_copy_replaces_a_fake(tmp_path, monkeypatch):
    from beets import config as beets_config
    from beets.importer import tasks

    from beetsplug.quality_upgrade import QualityUpgradePlugin
    from groovedex.spectrum import Verdicts
    monkeypatch.setattr(tasks, "resolve_upgrade", tasks.resolve_upgrade)
    monkeypatch.setattr(Verdicts, "notes", lambda self, path: ["fake"] if "fake" in str(path) else [])
    beets_config["quality_upgrade"].set({"replaced_dir": str(tmp_path / "r"), "keep_all": False, "verdicts": ""})
    plugin = QualityUpgradePlugin()
    high, low = dict(format="FLAC", bitdepth=24, samplerate=96000), dict(format="FLAC", bitdepth=16, samplerate=44100)
    def upgrades(new, old):
        return bool(plugin.resolve_upgrade([new], [old], ["artist", "title"])[0])
    assert upgrades(library_item(tmp_path, "new/a", **low), library_item(tmp_path, "fake/a", **high))
    assert not upgrades(library_item(tmp_path, "fake2/a", **high), library_item(tmp_path, "old/a", **low))
    assert not upgrades(library_item(tmp_path, "fake2/a", **high), library_item(tmp_path, "fake/a", **high))


def test_verdicts_are_kept(tmp_path, monkeypatch):
    from types import SimpleNamespace as T

    from groovedex import spectrum
    calls = []
    monkeypatch.setattr(spectrum, "MutagenFile", lambda path: T(info=T(sample_rate=96000, bits_per_sample=24, length=9.0)))
    monkeypatch.setattr(spectrum, "analyze", lambda path, info: calls.append(path) or ["fake"])
    record, track = tmp_path / "v.audio.json", Path("/m/a.flac")
    verdicts = spectrum.Verdicts(record)
    assert verdicts.notes(track) == verdicts.notes(track) == ["fake"]
    verdicts.set_ok(track, True)
    verdicts.save()
    assert spectrum.Verdicts(record).notes(track) == [] and len(calls) == 1


def test_ui_answers_only_its_own_page(tmp_path, monkeypatch):
    import http.client
    import json
    import threading
    from http.server import ThreadingHTTPServer

    from groovedex import ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    (tmp_path / "src/Album").mkdir(parents=True)
    (tmp_path / "src/Album/1.flac").touch()
    site = ui.Site(tmp_path / "lib", [tmp_path / "src"], None)
    server = ThreadingHTTPServer(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = ui.handler(site, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        connection.request(method, path, body and json.dumps(body), headers)
        response = connection.getresponse()
        return response.status, response.read()
    own = {"X-Groovedex": "1"}
    started = []
    monkeypatch.setattr(site.job, "start", lambda title, work, request=None: started.append(title))
    try:
        status, body = call("GET", "/api/state")  # A library that does not exist yet.
        state = json.loads(body)
        assert status == 200 and state["albums"] == [] and state["left"] is None
        assert [row["name"] for row in state["waiting"]] == ["Album"]
        assert call("GET", "/api/state", Host="evil.example")[0] == 403  # DNS rebinding.
        assert call("POST", "/api/analyze", {"a": 1})[0] == 403  # A form on another website.
        assert b"not a folder" in call("POST", "/api/queue", {"requests": [{"tool": "import", "folders": ["/etc"]}]}, **own)[1]
        assert call("POST", "/api/trash", {"folders": ["/etc"]}, **own)[0] == 400
        assert call("POST", "/api/ok", {"path": "/etc/passwd", "ok": True}, **own)[0] == 400
        assert call("GET", "/spectrum?path=/etc/passwd")[0] == 404
        for name in ("/", "/page.css", "/page.js", "/parts.js", "/settings.js", "/lit.js", "/basecoat.css", "/geist.woff2", "/geist-mono.woff2"):
            assert call("GET", name)[0] == 200, name
        assert call("GET", "/../ui.py")[0] == call("GET", "/vendor/LICENSES.txt")[0] == 404
        for folder in (tmp_path / "src/Album", tmp_path / "other"):  # Only folders of the sources give a cover.
            folder.mkdir(exist_ok=True)
            Image.new("RGB", (9, 9)).save(folder / "cover.jpg")
        assert call("GET", f"/cover?folder={tmp_path}/src/Album")[0] == 200
        assert call("GET", f"/cover?folder={tmp_path}/src/../other")[0] == 404
        assert started == []
        assert call("POST", "/api/queue", {"requests": [{"tool": "import", "folders": [str(tmp_path / "src/Album")]}]}, **own)[0] == 200
        assert started == ["Import"]
    finally:
        server.shutdown()
        server.server_close()


def test_settings_are_saved_in_place(tmp_path, monkeypatch):
    import tomllib
    path = tmp_path / "config.toml"
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    config.save_user_settings({"library": "~/Mu\"sic"})  # A new file.
    assert tomllib.loads(path.read_text()) == {"library": "~/Mu\"sic"}
    path.write_text('# mine\nlibrary = "/a"  # note\nkeep = "clean"\n[other]\nsource = "x"\n')
    config.save_user_settings({"library": "/b", "keep": "", "source": "/s", "genius_token": "t"})
    assert path.read_text().startswith("# mine\n") and path.stat().st_mode & 0o777 == 0o600
    assert tomllib.loads(path.read_text()) == {"library": "/b", "source": "/s", "genius_token": "t", "other": {"source": "x"}}
    path.write_text('source = [  # mine\n  "/x",\n  "/y",\n]\nkeep = "clean"\n')
    assert config.user_sources() == [Path("/x"), Path("/y")]
    config.save_user_settings({"source": ["/y", "/z"]})
    assert path.read_text() == 'source = [  # mine\n  "/y",\n  "/z",\n]\nkeep = "clean"\n'
    path.write_text(broken := 'library = "/a\n')
    for name in ("library", "other"):
        with pytest.raises(ValueError):
            config.save_user_settings({name: "/b"})
    assert path.read_text() == broken


def test_ui_commands(tmp_path, monkeypatch):
    import json

    from groovedex import ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    config.save_user_settings({"genius_token": "secret"})
    for name in ("src/A", "src/B", "elsewhere/C"):
        (tmp_path / name).mkdir(parents=True)
        (tmp_path / name / "1.flac").touch()
    a, b, c = (str(tmp_path / name) for name in ("src/A", "src/B", "elsewhere/C"))
    site = ui.Site(tmp_path / "lib", [tmp_path / "src"], None)
    site.library_db.with_suffix(".import.log").write_text(f"skip {c}\n")  # Skipped by the torrent hook.
    assert "secret" not in json.dumps(site.state())
    ran = []
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **_: ran.append(commands))
    source, library = str(tmp_path / "src"), str(tmp_path / "lib")
    named = f"--library={library}"
    site.start_import({"folders": [a, b], "partial": True, "force": False, "auto": "x"})
    assert ran.pop() == (["import", source, named, "--partial", "--auto", f"--only={a}", f"--only={b}"],)
    site.start_import({"folders": [c, a], "release": "ID"})  # The release is for the album; A joins it.
    assert ran.pop() == (["import", c, named, "--auto", "--release=ID"],
                         ["import", source, named, "--auto", f"--only={a}"])
    (tmp_path / "more" / "D").mkdir(parents=True)
    (tmp_path / "more" / "D" / "1.flac").touch()
    more, d = str(tmp_path / "more"), str(tmp_path / "more" / "D")
    site.save_settings({"library": library, "source": f"{source}\n {more}\n"})
    assert config.user_sources() == [Path(source), Path(more)]
    site.start_import({"folders": [a, d]})  # One run: a song in one source may complete an album in the other.
    assert ran.pop() == (["import", source, named, f"--also={more}", "--auto", f"--only={a}", f"--only={d}"],)
    for wrong in (f"{source}\n{a}", library, "/no/such"):  # Nested, the library itself, missing.
        with pytest.raises(ValueError):
            site.save_settings({"source": wrong})
    for bad in ({"tool": "dedupe", "prefer": "--yes"}, {"tool": "diff", "other": "--help"},
                {"tool": "playlist", "filename": "../x.sh", "content": ""}):
        with pytest.raises(ValueError):
            site.start_tool(bad)
    site.start_tool({"tool": "playlist", "filename": "../../x.csv", "content": "1"})
    assert site.files() == ["x.csv"] and not ran.pop()[0][1].count("..")


def test_chosen_release_config():
    chosen = config.make_config(Path("/d"), Path("/x.db"), chosen=True, auto=True)
    assert "strong_rec_thresh: 1.0" in chosen and "unmatched_tracks: strong" in chosen
    assert "autotag: no" in config.make_config(Path("/d"), Path("/x.db"), as_is=True)


def test_no_hires_can_be_undone(tmp_path, monkeypatch):
    monkeypatch.setattr(hires, "NO_HIRES_PATH", tmp_path / "no-hires.txt")
    hires.record_no_hires(["A - a", "B - b"], set())
    assert hires.mark(["A - a", "C - c"], False) == ["A - a"]
    assert hires.recorded_no_hires() == ["B - b"]


def test_stray_joins_the_right_one_of_two_same_named_albums():
    from groovedex import strays
    def album(id, release, have, total):
        return strays.Album("Weezer", "Weezer", [strays.Track(1, n, total, f"t{n}") for n in have], release=release, id=id)
    blue, green = album(1, "blue", [1, 2, 3, 4, 5, 6, 7, 8, 10], 10), album(2, "green", [1, 2, 3, 5, 6, 7, 8], 8)
    assert strays.album_for(album(0, "", [9], 0), [blue, green]) is blue
    assert strays.album_for(album(0, "", [4], 0), [blue, green]) is green
    assert strays.album_for(album(0, "blue", [4], 0), [blue, green]) is blue  # The release ID decides.


def test_two_albums_with_the_same_name_stay_apart():
    from groovedex import strays
    def album(prefix, numbers, id=0):
        return strays.Album("Weezer", "Weezer", [strays.Track(1, n, 10, f"{prefix}{n}") for n in numbers],
                            path=None if id else Path(f"/{prefix}{len(numbers)}"), id=id)
    blue = album("blue", range(1, 11), id=1)
    for green in (album("green", range(1, 11)), album("green", range(1, 8))):  # Also with holes.
        assert not strays.plan([green], [blue]).strays
    holed = album("blue", range(1, 9), id=1)
    assert strays.plan([album("blue", [9, 10])], [holed]).strays


def test_song_named_after_its_single():
    from groovedex import strays

    holed = strays.Album("Deftones", "SNW", [strays.Track(1, n, 4, f"t{n}") for n in (1, 3)], id=7)
    def single(*songs):
        return strays.Album("Deftones", "Rapture", [strays.Track(1, 1, 1, title, length) for title, length in songs])
    missing = {7: [strays.Track(1, 2, 0, "Rapture", 205), strays.Track(1, 4, 0, "Mein", 240)]}
    rapture = single(("Rapture", 206))
    assert strays.maybe_songs_of(rapture, [holed]) == [holed]
    assert strays.album_missing(rapture, missing) == 7
    for other in (single(("Rapture", 260)), single(("Rapture (Live)", 205)), single(("Rapture", 205), ("B-side", 100))):
        assert strays.album_missing(other, missing) == 0
    assert not strays.maybe_songs_of(single(*[(f"x{n}", 1) for n in range(3)]), [holed])


def test_vinyl_rip_is_known_by_folder_or_tag():
    from types import SimpleNamespace

    from beetsplug.quality_upgrade import is_vinyl_rip
    def vinyl(path, media=""):
        return is_vinyl_rip(SimpleNamespace(path=path, media=media))
    assert vinyl(b"/s/Ohms (24-192 Vinyl, 09)/1.flac") and vinyl(b"/s/Ohms Vinyl/CD1/1.flac")
    assert vinyl(b"/s/Ohms/1.flac", '12" Vinyl')
    assert not vinyl(b"/s/Ohms/Vinyl.flac", "CD")


def test_auto_waits_and_does_not_repeat(tmp_path, monkeypatch):
    import os
    import time

    from groovedex import auto
    album, db = tmp_path / "src" / "A", tmp_path / "x.db"
    album.mkdir(parents=True)
    (album / "1.flac").touch()
    now = time.time()
    assert auto.due([album], db, now) == []  # Still arriving.
    later = now + auto.QUIET + 5
    assert auto.due([album], db, later) == [album]
    auto.strays.write_contents(auto.record_path(db), auto.contents([album]))
    assert auto.due([album], db, later) == []  # Tried, and no sure match.
    assert auto.due([album], db, now + auto.RETRY + 5) == [album]
    (album / "2.flac").touch()
    assert auto.due([album], db, later + 60) == [album]
    # The timer, with a systemctl that only records its arguments.
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, script in (("systemctl", f'echo "$*" >> {tmp_path}/calls\n'), ("groovedex", "")):
        (tools / name).write_text(f"#!/bin/sh\n{script}")
        (tools / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    assert not auto.is_on()
    auto.switch(True)
    assert auto.is_on() and f'ExecStart="{tools}/groovedex" auto' in (auto.unit_dir() / "groovedex-auto.service").read_text()
    auto.switch(False)
    assert "disable --now groovedex-auto.timer" in (tmp_path / "calls").read_text()


def test_queue_of_downloads_survives_a_restart(tmp_path, monkeypatch):
    import threading

    from groovedex import ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    ran, gate = [], threading.Event()

    def run_commands(site, title, *commands, request=None):
        def work(job):
            ran.append(request["albums"][0][0])
            while not gate.wait(0.01) and not job.stopping:
                pass
        site.job.start(title, work, request)
    monkeypatch.setattr(ui.Site, "run_commands", run_commands)
    albums = [{"tool": "repair", "albums": [f"{n}c9f1380-2516-4fc9-a3e6-f9f61941d090"], "title": "è"} for n in "1234"]

    def site():
        one = ui.Site(tmp_path / "library", [], None)
        one.keep_queue()
        return one
    first = site()
    for album in albums:
        first.start_tool(album)
    second = site()  # A second window does not take the queue over.
    assert not second.job.running and second.job.queue_file is None
    first.job.stop(albums[2])  # Taken out of the queue by hand.
    saved = first.job.queue_file
    first.job.close()  # Ctrl+C.
    first.job.thread.join(5)
    assert json.loads(saved.read_text()) == [albums[0], albums[1], albums[3]]
    first.queue_lock.close()
    saved.write_text(json.dumps([{"tool": "repair", "albums": ["no ID"]}, *json.loads(saved.read_text())]))
    ran.clear()
    third = site()
    assert third.job.asked() == [albums[0], albums[1], albums[3]]
    gate.set()
    third.job.thread.join(5)
    [stuck] = third.job.state()["stuck"]
    assert ran == ["1", "2", "4"] and stuck["albums"] == ["no ID"] and stuck["error"] and json.loads(saved.read_text()) == [stuck]
    third.job.stop(stuck)  # Removed by the person.
    gate.clear()
    third.start_tool(albums[0])
    third.job.stop()  # "Stop all" on the page: nothing to continue.
    assert json.loads(saved.read_text()) == []
    third.job.thread.join(5)


def test_loudness_measured_too_late_reaches_the_file(tmp_path, monkeypatch):
    import shutil
    import subprocess

    from beets.library import Item, Library

    from groovedex import importer
    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    db = config.organizer_library_db(tmp_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    song = tmp_path / "1.flac"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", str(song)], check=True)
    library = Library(str(db), directory=str(tmp_path))
    item = Item.from_path(os.fsencode(song))
    library.add(item)
    item.rg_track_gain = -3.0
    item.store()
    importer.write_late_gain(config.write_config(tmp_path, db), library, 0)
    assert Item.from_path(os.fsencode(song)).rg_track_gain == -3.0


def test_albums_still_downloading_are_not_imported(tmp_path, monkeypatch):
    from groovedex import auto, discography, strays
    from groovedex.config import organizer_library_db
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    source, library = tmp_path / "src", tmp_path / "library"
    folders = []
    for artist, name in (("Tyler, The Creator", "Wolf"), ("Muse", "Showbiz")):
        (source / name).mkdir(parents=True)
        (source / name / "01 - Intro.flac").touch()
        folders.append(strays.Album(artist, name, [strays.Track(1, 1, 2, "Intro")], source / name))
    db = organizer_library_db(library)
    discography.record_path(db).write_text(json.dumps({"wolf": [{
        "title": "Wolf", "artist": "Tyler, the Creator", "batches": ["b"], "repairs": 0, "better": None,
        "songs": {"x\\Wolf\\01 - Intro.flac": [1, 1, "Intro", 9.0], "x\\Wolf\\02 - Jamba.flac": [1, 2, "Jamba", 9.0]}}]}))
    assert discography.downloads_of(folders, db) == {source / "Wolf": "wolf"}  # The same song name, another artist.

    def transfer(name, state):
        return {"filename": f"x\\Wolf\\{name}.flac", "batchId": "b", "state": state, "endedAt": "2020-01-01T00:00:00Z"}

    class Slskd:
        transfers = staticmethod(lambda: [transfer("01 - Intro", "Completed, Succeeded"), transfer("02 - Jamba", second)])
    monkeypatch.setattr(discography.soulseek, "connect", Slskd)
    second = "Queued, Remotely"
    assert discography.arriving(folders, library, db, [source]) == {source / "Wolf"}
    tried = []
    monkeypatch.setattr(auto, "QUIET", -5)
    monkeypatch.setattr(auto, "user_setting", lambda name: "key")
    monkeypatch.setattr(auto.strays, "read_folder", lambda path: next(folder for folder in folders if folder.path == path))
    monkeypatch.setattr(auto, "import_and_notify", lambda sources, destination, due, *rest: tried.extend(due) or 0)
    auto.run([source], library, importer.Options(), tmp_path)
    assert tried == [source / "Showbiz"]
    second = "Completed, Errored"  # It will not come: the rest can be imported.
    assert discography.arriving(folders, library, db, [source]) == set()


def test_auto_records_what_it_did(tmp_path, monkeypatch):
    from beets.library import Library

    from groovedex import auto, notify
    from groovedex.config import organizer_library_db
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    destination, album = tmp_path / "library", tmp_path / "src" / "A"
    album.mkdir(parents=True)
    (album / "1.flac").touch()
    db = organizer_library_db(destination)
    db.parent.mkdir(parents=True, exist_ok=True)
    before = auto.next_try([album], db)
    assert not before["tried"] and before["at"] == auto.last_change(album) + auto.QUIET
    monkeypatch.setattr(auto, "QUIET", -5)
    monkeypatch.setattr(notify, "send", lambda text: None)
    monkeypatch.setattr(notify, "not_imported", lambda folders, state: folders)
    monkeypatch.setattr(notify, "run_import", lambda *a: 0)
    options = ([tmp_path / "src"], destination, importer.Options(), tmp_path)
    assert auto.run(*options) == 0
    [run] = auto.read_runs(db)
    assert run["waiting"] == [str(album)] and run["added"] == [] and not run["failed"] and run["log"] == ""
    assert auto.next_try([album], db)["tried"]
    auto.run(*options)  # Nothing new.
    auto.record_run(db, [], [], False)  # Tried again, with the same result.
    assert len(auto.read_runs(db)) == 1
    (album / "2.flac").touch()

    def crash_halfway(*_):
        options[2].started = time.time()
        library = Library(str(db), directory=str(destination))
        library.add_album([library_item(destination, "Deftones/Gore/1", album="Gore", albumartist="Deftones")])
        raise OSError("disk full")
    monkeypatch.setattr(notify, "run_import", crash_halfway)
    with pytest.raises(OSError, match="disk full"):
        auto.run(*options)
    run = auto.read_runs(db)[0]
    assert run["added"] == ["Gore by Deftones"] and run["failed"] and len(auto.read_runs(db)) == 2


def test_singles_wait_only_when_musicbrainz_gives_no_answer(monkeypatch):
    from groovedex import importer, strays
    holed = strays.Album("Deftones", "SNW", [strays.Track(1, n, 4, f"t{n}") for n in (1, 3)], release="r", id=7)
    song, other = (strays.Album("Deftones", title, [strays.Track(1, 1, 1, title, 205)], Path(f"/{title}"))
                   for title in ("Rapture", "Other"))
    def sort(answer):
        monkeypatch.setattr(importer, "missing_by_album", lambda config, ids: answer)
        return importer.sort_singles([song, other], [holed], Path("/x.yaml"))
    assert sort({7: [strays.Track(1, 2, 0, "Rapture", 205)]}) == ([(song, 7)], [other.path], [])
    assert sort({7: []}) == ([], [song.path, other.path], [])
    assert sort({}) == ([], [], [song.path, other.path])


def flac(path: Path, rate: int, **tags) -> Path:
    import subprocess

    from mediafile import MediaFile
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=r={rate}:d=0.2", str(path)], check=True)
    media = MediaFile(path)
    media.update({"albumartist": "Muse", "artist": "Muse", "album": "Drones", "disc": 1} | tags)
    media.save()
    return path


def test_replaced_files_can_be_restored(tmp_path, monkeypatch):
    from beets.library import Item, Library

    from groovedex import replaced
    from groovedex.spectrum import Verdicts
    root, db = tmp_path / "lib", tmp_path / "beets-x.db"
    folder = replaced.replaced_dir(db)
    library = Library(str(db), directory=str(root))
    path = root / "Muse/Drones/01-01 - Psycho.flac"
    verdicts = Verdicts(config.verdicts_path(db))
    verdicts.put(path, {"stamp": "old", "notes": ["fake"], "ok": True})
    verdicts.save()
    old = replaced.keep(flac(path, 44100, title="Psycho", track=1), root, folder, vinyl=True)
    other = replaced.keep(flac(root / "Muse/Drones/01-02 - Mercy.flac", 44100, title="Mercy", track=2), root, folder)
    assert not Verdicts(config.verdicts_path(db)).entries  # Another file takes the path.
    album = library.add_album([Item.from_path(os.fsencode(flac(path, 96000, title="Psycho", track=1)))])

    # A swap: the present copy goes to the replaced files, and what the file does not say comes back.
    assert replaced.restore(library, root, folder, [old]) == {album.id}
    item = library.items().get()
    assert (item.filepath, item.samplerate, item.get("vinyl")) == (path, 44100, "yes")
    assert Verdicts(config.verdicts_path(db)).entries[str(path)]["ok"]
    (aside,) = [file for file in replaced.files(folder) if file != other]

    # A failure leaves the files, the database and the records as they were.
    record = replaced.read_record(folder)
    with monkeypatch.context() as patch, pytest.raises(RuntimeError):
        patch.setattr(Library, "add", lambda *a: (_ for _ in ()).throw(RuntimeError()))
        replaced.restore(library, root, folder, [aside, other])
    assert aside.exists() and other.exists() and replaced.read_record(folder) == record
    assert Verdicts(config.verdicts_path(db)).entries[str(path)]["ok"]
    (item,) = Library(str(db), directory=str(root)).items()
    assert (item.samplerate, item.get("vinyl")) == (44100, "yes")

    # A track that is gone from the library joins its album again.
    assert replaced.restore(library, root, folder, [aside, other]) == {album.id}
    assert sorted((i.title, i.samplerate, i.get("vinyl")) for i in library.items()) == [
        ("Mercy", 44100, None), ("Psycho", 96000, None)]
    # Several files of one folder, which is empty after the first.
    album.load()
    gone = [replaced.keep(item.filepath, root, folder) for item in album.items()]
    album.remove()
    replaced.restore(library, root, folder, gone)
    assert len(library.albums().get().items()) == 2
    replaced.delete(folder, list(replaced.files(folder)))
    assert not list(folder.iterdir()) and not replaced.read_record(folder)


def test_backup_round_trip(tmp_path, monkeypatch):
    from beets.library import Library

    from groovedex import backup
    monkeypatch.setattr(backup, "NO_HIRES_PATH", tmp_path / "no-hires.txt")
    root, db, history = tmp_path / "lib", tmp_path / "x.db", tmp_path / "x.folders.json"
    Library(str(db), directory=str(root)).add_album([library_item(root, "a", album="Drones")])
    history.write_text("{}")
    db.with_suffix(".yaml").write_text("genius_api_key: secret")
    backup.create(root, db, tmp_path / "b.zip")
    Library(str(db), directory=str(root)).albums().get().remove()
    history.write_text("changed")
    backup.restore(root, db, tmp_path / "b.zip")
    assert Library(str(db), directory=str(root)).albums().get().album == "Drones" and history.read_text() == "{}"
    import zipfile
    assert not any(name.endswith(".yaml") for name in zipfile.ZipFile(tmp_path / "b.zip").namelist())
    with pytest.raises(ValueError, match="another library"):
        backup.restore(tmp_path / "other", db, tmp_path / "b.zip")
    with pytest.raises(ValueError, match="not a groovedex backup"):
        backup.restore(root, db, history)


def test_notification_text():
    from groovedex.notify import message
    assert message(0, 0, False) == ""
    assert message(1, 0, False) == "Added music to 1 album"
    assert "2 folders not imported" in message(0, 2, False) and "problems" in message(0, 0, True)


def test_search_words():
    from groovedex.playlist import search_words
    assert search_words("Deftones", "Hearts/Wires") == "Deftones Hearts Wires"
    assert search_words("Björk", "Song (feat. X) (2011 Remaster)") == "Björk Song"


def test_downloads_wait_for_their_turn():
    import threading

    from groovedex import ui
    job, ran, gates = ui.Job(), [], [threading.Event() for _ in range(3)]
    def work(i, fail=False):
        def run(job):
            ran.append(i)
            assert gates[i].wait(5)
            if fail:
                raise OSError("no")
        return run
    job.start("Import", work(0))
    with pytest.raises(ui.Busy):  # Only downloads wait.
        job.start("Import", work(1))
    job.start("Download", work(1, fail=True), {"songs": ["a"]})
    job.start("Download", work(1), {"songs": ["a"]})  # Pressed twice.
    job.start("Download", work(2), {"songs": ["b"]})
    assert job.state()["waiting"] == [{"songs": ["a"]}, {"songs": ["b"]}] and job.state()["request"] is None
    for gate in gates:
        gate.set()
    job.thread.join(5)
    assert ran == [0, 1, 2] and not job.running and job.failed and job.asked() == []  # A failure does not end the queue.
    gates[0].clear()
    job.start("Download", work(0), {"songs": ["a"]})
    job.start("Download", work(1), {"songs": ["b"]})
    job.stop()
    gates[0].set()
    job.thread.join(5)
    assert ran == [0, 1, 2, 0] and not job.running
    ran.clear()
    for gate in gates:
        gate.clear()
    for i, name in enumerate("abc"):
        job.start("Download", work(i), {"songs": [name]})
    job.stop({"songs": ["b"]})  # One that waits leaves the queue; the running one goes on.
    assert not job.stopping and job.state()["waiting"] == [{"songs": ["c"]}]
    job.stop({"songs": ["a"]})  # Only the running one stops.
    assert job.stopping and job.state()["waiting"] == [{"songs": ["c"]}]
    job.stop({"songs": ["gone"]})
    gates[0].set()
    gates[2].set()
    job.thread.join(5)
    assert ran == [0, 2] and not job.running and not job.stopping


def test_ui_changes_only_what_it_lists(tmp_path, monkeypatch):
    import json

    from beets.library import Library

    from groovedex import ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    root = tmp_path / "lib"
    site = ui.Site(root, [], None)
    Library(str(site.library_db), directory=str(root)).add_album([library_item(root, "Muse/Drones/a", album="Drones")])
    [shown] = site.state()["albums"]
    assert [song["number"] for song in shown["songs"]] == [item.track for item in Library(str(site.library_db)).items()]
    assert json.dumps(shown) and shown["genres"] == [] and shown["edition"] == {}
    ran = []
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **_: ran.append(commands))
    folder = str(root / "Muse/Drones")
    site.start_tool({"tool": "remove", "folder": folder})
    assert ran.pop() == (["album", "remove", folder, f"--library={root}", "--yes"],)
    for bad in ({"tool": "remove", "folder": str(root)}, {"tool": "rematch", "folder": "/etc", "release": "x"},
                {"tool": "replaced", "action": "delete", "paths": ["../x"]}, {"tool": "replaced", "action": "delete", "paths": []},
                {"tool": "backup", "restore": "../x.zip"}):
        with pytest.raises(ValueError):
            site.start_tool(bad)


def test_ui_removes_only_the_chosen_duplicates(tmp_path, monkeypatch):
    from beets.library import Library

    from groovedex import ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    root = tmp_path / "lib"
    site = ui.Site(root, [], None)
    library = Library(str(site.library_db), directory=str(root))
    for album, titles in (("Single", "a"), ("Album", "ab"), ("Deluxe", "abc")):
        library.add_album([library_item(root, f"Muse/{album}/{title}", album=album) for title in titles])

    def folder(album):
        return str(root / "Muse" / album)
    ran = []
    monkeypatch.setattr(site, "run_commands", lambda title, *commands, **_: ran.append(commands))
    with pytest.raises(ValueError, match="again"):
        site.start_tool({"tool": "dedupe", "folders": [folder("Album")]})  # Nothing was looked for yet.
    assert site.state()["duplicates"] is None
    with pytest.MonkeyPatch.context() as real:
        real.setattr(site, "run_commands", ui.Site.run_commands.__get__(site))
        site.start_tool({"tool": "dedupe", "no-fingerprint": True})
    site.job.thread.join(20)
    assert not site.job.failed, site.job.lines
    found = {row["folder"]: row for row in site.state()["duplicates"]}
    assert set(found) == {folder("Single"), folder("Album")} and found[folder("Album")]["kept"]["folder"] == folder("Deluxe")
    assert [song["title"] for song in found[folder("Album")]["songs"]] == ["a", "b"]
    site.start_tool({"tool": "dedupe", "folders": [folder("Album")]})
    assert ran.pop() == (["dedupe", f"--library={root}", "--yes", "--no-fingerprint", f"--only={folder('Album')}"],)  # With the options of the search.
    found[folder("Single")]["reasons"].append("Single is incomplete")
    site.start_tool({"tool": "dedupe", "folders": [folder("Single"), folder("Album")]})  # The tick at Single is the person's word for it alone.
    assert ran.pop() == (["dedupe", f"--library={root}", "--yes", "--no-fingerprint", f"--only={folder('Album')}"],
                         ["dedupe", f"--library={root}", "--yes", "--no-fingerprint", "--force", f"--only={folder('Single')}"])
    for bad in ([], [folder("Deluxe")], [folder("Album"), "/etc"]):
        with pytest.raises(ValueError):
            site.start_tool({"tool": "dedupe", "folders": bad})
    library.items("title:c").get().remove()  # The album that would stay has lost a song.
    monkeypatch.setattr(site, "duplicates", list(found.values()))
    assert folder("Album") not in {row["folder"] for row in site.state()["duplicates"]}
    assert ran == []


def test_failed_downloads_can_be_hidden(tmp_path, monkeypatch):
    from groovedex import discography, ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    config.save_user_settings({"slskd_key": "k"})
    site = ui.Site(tmp_path / "lib", [], None)
    site.library_db.parent.mkdir(parents=True, exist_ok=True)
    attempt = {"title": "Gore", "songs": {"x": [1, 1, "x", 1]}, "repairs": 0, "repaired": 0, "batches": ["b"], "better": None, "live": False}
    discography.record_path(site.library_db).write_text(json.dumps({"g": [attempt], "h": [attempt]}))
    transfers = [{"filename": "x", "batchId": "b", "state": "Completed, Errored", "username": "u"}]
    monkeypatch.setattr(discography.soulseek, "connect", lambda: type("Slskd", (), {"transfers": lambda self, timeout=0: transfers})())
    assert set(site.downloads()) == {"g", "h"}
    assert discography.hide(site.library, site.library_db, ["g"], True) == 0
    assert set(site.downloads()) == {"h"}
    downloads = discography.Downloads(site.library, site.library_db, [])
    assert set(downloads.to_repair(transfers)) == {"h"}  # groovedex stops trying it by itself, too.
    with pytest.raises(ValueError):
        discography.hide(site.library, site.library_db, ["other"], True)
    monkeypatch.setattr(downloads, "ask", lambda *args: True)
    downloads.album("g", "Gore", False)
    assert set(site.downloads()) == {"g", "h"}  # Asked for again.


def test_soulseek_takes_only_the_right_song():
    from groovedex.playlist import Wanted
    from groovedex.soulseek import Copy, choose, folder_for, names, progress
    song = Wanted("Hearts/Wires", ["Deftones"], "Gore", 321.0, "")
    good = r"music\Deftones\2016 - Gore\05 - Hearts_Wires.flac"
    assert names(song, good) and names(song, "x/Deftones - Gore - 05 - Hearts-Wires (2020 Remaster).flac")
    for bad in (r"m\Deftones\Gore\05 - Hearts_Wires.mp3", r"m\Deftones\Gore\05 - Hearts_Wires (Live).flac",
                r"m\Deftones\Live in Rome\05 - Hearts_Wires.flac", r"m\Deftones\Gore\Hearts Wires (Remix).flac",
                r"m\Deftones\Gore\Hearts Wires (Clean).flac", r"m\Other\Covers\05 - Hearts_Wires.flac",
                r"m\Deftones\Gore\06 - Pittura Infamante.flac"):
        assert not names(song, bad), bad
    assert not names(Wanted("???", ["Deftones"], "Gore", 321.0, ""), good)

    def copy(filename=good, user="a", bits=16, rate=44100, seconds=321, ready=True, speed=1):
        return Copy(user, filename, 1, bits, rate, seconds, ready, speed)
    vinyl = copy(r"m\Deftones\Gore (24-192 Vinyl)\Hearts Wires.flac", "vinyl", 24, 192000)
    best = choose(song, [vinyl, copy(user="cd"), copy(user="hires", bits=24, rate=96000), copy(user="slow", bits=24, rate=96000, ready=False),
                         copy(r"m\Deftones\Best of\Hearts Wires.flac", "other album", 24, 96000),
                         copy(user="long", seconds=340), copy(user="unknown", seconds=None), copy(user="tried")], {("tried", good)})
    assert [c.user for c in best] == ["hires", "cd", "slow", "other album", "vinyl"]
    assert not choose(Wanted("Hearts/Wires", ["Deftones"], "Gore", None, ""), [copy()], set())
    assert folder_for(song, copy()) == "Deftones Gore Hearts Wires" and folder_for(song, vinyl).endswith(" vinyl")

    def transfer(state, percent=0.0):
        return {"filename": good, "state": state, "percentComplete": percent}
    failed, done, active = transfer("Completed, Errored"), transfer("Completed, Succeeded"), transfer("InProgress", 42.7)
    assert progress(song, []) is None and progress(song, [failed])["state"] == "failed"
    assert progress(song, [failed, done])["state"] == "done"
    assert progress(song, [failed, active]) == {"state": "active", "percent": 42}

    # For a suspect track: the download that brought it does not count, and its format comes last.
    from types import SimpleNamespace as T

    from groovedex.soulseek import suspects_of
    item = T(title="Hearts/Wires", artist="Deftones", albumartist="Deftones", comp=False, album="Gore", length=321.0,
             added=1_800_000_000.0, bitdepth=24, samplerate=96000, filepath=Path("/m/a.flac"))
    assert not suspects_of([item], {}) and not suspects_of([item], {"/m/a.flac": {"notes": ["fake"], "ok": True}})
    [suspect] = suspects_of([item], {"/m/a.flac": {"notes": ["fake"], "ok": False}})
    assert progress(suspect, [done | {"requestedAt": "2027-01-15T07:59:59.1234567"}]) is None  # `added` is 08:00 UTC.
    assert progress(suspect, [done | {"requestedAt": "2027-01-15T08:00:01.1234567"}])["state"] == "done"
    assert [c.user for c in choose(suspect, [vinyl, copy(user="same", bits=24, rate=96000), copy(user="cd")], set())] == ["cd", "same", "vinyl"]


def test_soulseek_download(tmp_path, monkeypatch, capsys):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from groovedex import soulseek, ui
    from groovedex.playlist import Wanted
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(soulseek, "SEARCH_INTERVAL", 0)
    monkeypatch.setattr(soulseek.time, "sleep", lambda s: None)
    calls, asked, downloads = [], [], []
    name = r"m\Deftones\Gore\05 - Hearts_Wires.flac"

    class Fake(BaseHTTPRequestHandler):
        def reply(self, status, value=None):
            self.send_response(status)
            self.end_headers()
            self.wfile.write(b"" if value is None else json.dumps(value).encode())

        def answer(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
            path = self.path.removeprefix("/api/v0/")
            calls.append((self.command, path))
            if self.headers["X-API-Key"] != "right":
                self.reply(401)
            elif (self.command, path) == ("POST", "searches"):
                self.reply(200, {"id": "S"}) if calls.count(("POST", "searches")) > 1 else self.reply(429, "busy")
            elif path == "searches/S/responses":
                self.reply(200, [{"username": user, "hasFreeUploadSlot": True, "uploadSpeed": speed, "queueLength": 0,
                                  "files": [{"filename": name, "size": 7, "length": 321}],
                                  "lockedFiles": [{"filename": name, "size": 9, "length": 321}]}
                                 for user, speed in (("offline", 9), ("refuses", 8), ("gives", 7), ("last", 6))])
            elif path == "searches/S":  # Complete before its results are saved.
                ended = {"endedAt": "now"} if calls.count(("GET", path)) > 1 else {}
                self.reply(204) if self.command == "DELETE" else self.reply(200, {"isComplete": True} | ended)
            elif path == "transfers/downloads/batches":
                asked.append(body)
                if body["username"] == "offline":
                    self.reply(404, "User offline")
                else:
                    self.reply(200, {"failures": [{"message": "no"}] if body["username"] == "refuses" else []})
            else:
                self.reply(200, [{"username": "gives", "directories": [{"files": downloads}]}])
        do_GET = do_POST = do_DELETE = answer

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    songs = [Wanted("Hearts/Wires", ["Deftones"], "Gore", 321.0, "")]
    try:
        with pytest.raises(ValueError, match="slskd_key"):
            soulseek.run(songs)
        config.save_user_settings({"slskd_url": f"http://127.0.0.1:{server.server_port}", "slskd_key": "wrong"})
        assert config.CONFIG_PATH.stat().st_mode & 0o777 == 0o600
        with pytest.raises(ValueError, match="refused the API key"):
            soulseek.run(songs)
        config.save_user_settings({"slskd_key": "right"})
        soulseek.run(songs)
        assert [body["username"] for body in asked] == ["offline", "refuses", "gives"]
        assert asked[-1]["files"] == [{"filename": name, "size": 7}]
        assert asked[-1]["options"] == {"destination": "Deftones Gore Hearts Wires"}
        assert ("DELETE", "searches/S") in calls
        downloads.append({"username": "gives", "filename": name, "state": "Completed, Succeeded"})
        soulseek.run(songs)
        assert len(asked) == 3 and "already downloaded" in capsys.readouterr().out
        soulseek.run(songs, again=True)  # Another copy, not the same one.
        assert asked[-1]["username"] == "last"

        site = ui.Site(tmp_path / "lib", [], None)
        assert '"right"' not in json.dumps(site.state()) and site.state()["settings"]["values"]["slskd_key"] is True
    finally:
        server.shutdown()
        server.server_close()
    with pytest.raises(ValueError, match="does not answer"):
        soulseek.run(songs)


def test_discography_choose():
    from groovedex.discography import Edition, Track, choose, progress
    from groovedex.soulseek import Copy
    titles = ["Hearts/Wires", "Wires", "Gore", "Rubicon"]

    def edition(names, album="Gore", disc=lambda i: 1):
        return Edition(album, "Deftones", "2016", "CD", 1, tuple(Track(disc(i), i, t, 200.0 + i) for i, t in enumerate(names, 1)))

    def share(user, folder, names, bits=16, rate=44100, gap=0, **more):
        return [Copy(user, rf"m\Deftones\{folder}\{i:02d} - {t.replace('/', '_')}.flac", 1, bits, rate, 200 + i + gap,
                     more.get("ready", True), 1) for i, t in enumerate(names, 1)]
    normal, bonus = edition(titles), edition([*titles, "Bonus"])
    copies = [*share("cd", "Gore", titles), *share("hires", "Gore 24", titles, 24, 96000), *share("vinyl", "Gore Vinyl", titles, 24, 192000),
              *share("part", "Gore", titles[:3], 24, 192000), *share("scrap", "Gore", titles[:2], 24, 192000),
              *share("other", "Gore", titles, gap=30), *share("tried", "Gore", titles, 24, 192000)]
    good = choose((normal,), copies, {("tried", r"m\Deftones\Gore\03 - Gore.flac")})
    assert [next(iter(f.files.values())).user for f in good] == ["hires", "cd", "vinyl", "part"]
    # "Wires" also ends "Hearts/Wires": each file is used once, for its own song.
    assert all(copy.filename.endswith(f"{track.title.replace('/', '_')}.flac") for track, copy in good[0].files.items())
    assert [track.title for track in good[-1].lacks()] == ["Rubicon"]
    # Another edition, when nobody has the usual one.
    assert choose((bonus, normal), share("cd", "Gore", titles), set())[0].edition == normal
    # CD1 and CD2 are one album, also with the same file names.
    two = edition(["One", "Two"], disc=lambda i: i)
    files = [Copy("a", rf"m\Deftones\Gore\CD{i}\01 {t}.flac", 1, 16, 44100, 200 + i, True, 1) for i, t in ((1, "One"), (2, "Two"))]
    assert not choose((two,), files, set())[0].lacks()
    live = share("a", "Gore (Live)", [f"{t} (Live)" for t in titles])
    assert not choose((normal,), live, set()) and choose((normal,), live, set(), live=True)

    attempts = [{"batches": ["old"], "songs": {}}, {"batches": ["b"], "songs": {"x": [1, 1, "X", 1.0], "y": [1, 2, "Y", 2.0]}}]

    def transfer(name, state, batch="b"):
        return {"filename": name, "state": state, "batchId": batch, "percentComplete": 50}
    ok, bad = "Completed, Succeeded", "Completed, Errored"
    assert progress(attempts, [transfer("x", ok, None)]) is None  # The same song for another album.
    assert progress(attempts, [transfer("x", ok), transfer("y", "InProgress")]) == {"state": "active", "percent": 75, "left": 1}
    assert progress(attempts, [transfer("x", ok), transfer("y", bad)])["left"] == 1
    assert progress(attempts, [transfer("x", ok)])["state"] == "partial"  # slskd did not take the other one.
    assert progress(attempts, [transfer("x", ok), transfer("y", ok)])["state"] == "done"
    assert progress(attempts, [transfer("x", bad), transfer("y", bad)])["state"] == "failed"


def test_discography_editions(monkeypatch):
    from groovedex import discography
    monkeypatch.setattr(discography, "user_setting", lambda name: "")

    def release(country, formats, titles):
        titles = iter(titles)
        return {"id": country, "title": "Gore", "date": "2016-04-08", "country": country, "artist_credit": [{"name": "Deftones"}], "media": [
            {"format": form, "tracks": [{"position": i + 1, "title": next(titles), "length": 1000, "recording": {"video": False}}
                                        for i in range(n)]} for form, n in formats]}
    releases = [release("XE", [('12" Vinyl', 1), ('12" Vinyl', 1)], "AB"), release("US", [("CD", 2)], "AB"),
                release("JP", [("CD", 3), ("DVD-Video", 1)], "ABCV")]
    # Fewer at a time than asked for.
    monkeypatch.setattr(discography, "_get", lambda path, offset, **k: {"release_count": 3, "releases": releases[offset:offset + 2]})
    group = "7527f6c2-d762-4b88-b5e2-9244f1e34c46"
    usual, japan = discography.editions(group)
    assert usual.releases == 2 and [t.disc for t in usual.tracks] == [1, 1] and len(japan.tracks) == 3 and usual.release == "US"
    monkeypatch.setattr(discography, "user_setting", lambda name: "deluxe")
    assert len(discography.editions(group)[0].tracks) == 3
    with pytest.raises(ValueError, match="not a MusicBrainz ID"):
        discography.editions("--config=x")


def test_discography_download(tmp_path, monkeypatch, capsys):
    from datetime import UTC, datetime, timedelta

    from groovedex import discography, soulseek
    from groovedex.discography import Edition, Track
    from groovedex.soulseek import Slskd, SlskdError
    monkeypatch.setattr(soulseek, "SEARCH_INTERVAL", 0)
    album = Edition("Deftones", "Deftones", "2003", "CD", 1,
                    tuple(Track(d, n, t, 200.0) for d, n, t in ((1, 1, "Hexagram"), (1, 2, "Minerva"), (2, 1, "Lucky You"))))
    monkeypatch.setattr(discography, "editions", lambda group: (album,))
    asked, searches, transfers = [], [], []
    people = {"offline": (24, 96000), "gives": (24, 48000), "next": (16, 44100), "third": (16, 44100)}
    ok, bad = "Completed, Succeeded", "Completed, Errored"

    class Fake(Slskd):
        def search(self, text):
            searches.append(text)
            return [soulseek.Copy(user, rf"m\Deftones\{user}\CD{t.disc}\0{t.number} {t.title}.flac", 1, *hz, 200, True, 1)
                    for user, hz in people.items() for t in album.tracks] if "*eftones" in text else []

        def transfers(self):
            return list(transfers)

        def download(self, copies, folder, batch=None):
            if copies[0].user == "offline":
                raise SlskdError("User offline", 404)
            asked.append((copies[0].user, folder, [c.filename.split("\\")[-1] for c in copies]))
            transfers.extend({"username": c.user, "filename": c.filename, "batchId": batch, "state": "InProgress"} for c in copies)

    def end(state, title="", minutes=0):
        for file in transfers:
            if title in file["filename"] and (file["state"] == "InProgress" or title):
                file.update(state=state, endedAt=(datetime.now(UTC) - timedelta(minutes=minutes)).isoformat())
    monkeypatch.setattr(soulseek, "connect", lambda: Fake("", ""))
    source, library, library_db = tmp_path / "source", tmp_path / "lib", tmp_path / "new" / "x.db"
    source.mkdir()

    def ask():
        discography.download([{"id": "g", "title": "Deftones", "kind": "Albums"}], library, library_db, [source])

    def last():
        return discography.read_record(library_db)["g"][-1]

    def an_hour_later(hours=1.1):
        record = discography.read_record(library_db)
        record["g"][-1]["repaired"] = time.time() - hours * 3600
        discography.record_path(library_db).write_text(json.dumps(record))
    ask()
    assert searches == ["Deftones 2003", "*eftones 2003"]  # Soulseek gives nothing for that name.
    assert asked == [("gives", "Deftones Deftones 2003/CD1", ["01 Hexagram.flac", "02 Minerva.flac"]),
                     ("gives", "Deftones Deftones 2003/CD2", ["01 Lucky You.flac"])]
    ask()
    discography.repair(library, library_db, [source])
    assert len(asked) == 2  # Still downloading.

    # One song fails: only that one is downloaded again, from someone else.
    end(ok)
    end(bad, "Minerva")
    discography.repair(library, library_db, [source])
    assert asked[2:] == [("next", "Deftones Deftones Minerva", ["02 Minerva.flac"])]
    assert len(last()["songs"]) == 3 and last()["repairs"] == 1
    end(ok)
    assert discography.progress([last()], transfers)["state"] == "done"

    # The virus check held one back: slskd has it, the source does not.
    for name in ("Deftones Deftones 2003/CD1/01 Hexagram", "Deftones Deftones Minerva/02 Minerva", "Other/01 Lucky You"):
        (source / name).parent.mkdir(parents=True)
        (source / f"{name}.flac").write_bytes(b"")  # The last is a song of another album.
    lucky_file = source / "Deftones Deftones 2003" / "CD2" / "01 Lucky You.flac"
    lucky_file.parent.mkdir()
    an_hour_later()
    discography.repair(library, library_db, [source])
    assert len(asked) == 3  # It may still be in the check.

    def status(*sources):
        return discography.Downloads(library, library_db, [source, *sources]).status("g", transfers)
    assert (status()["state"], status()["checking"], status()["songs"]) == ("checking", 1, 3)
    end(ok, "", 90)
    for file in transfers:
        file["endedAt"] = (datetime.now(UTC) - timedelta(minutes=90)).isoformat()
    discography.repair(library, library_db, [source, tmp_path / "unplugged"])
    assert len(asked) == 3  # Without all sources nobody knows.
    assert status(tmp_path / "unplugged")["state"] == "done"
    assert (status()["state"], status()["left"], status()["checking"]) == ("held", 1, 0)
    lucky_file.write_bytes(b"")
    assert status()["state"] == "done"
    lucky_file.unlink()
    (source / "Other" / "01 Lucky You.flac").unlink()
    lucky = next(file for file in transfers if "Lucky" in file["filename"])
    assert discography.Downloads(library, library_db, [source]).song_status({"state": "done", "percent": 0, "file": lucky}) == {"state": "held", "percent": 0}
    discography.repair(library, library_db, [source])
    assert asked[3:] == [("next", "Deftones Deftones Lucky You", ["01 Lucky You.flac"])]

    # No end of tries: three times once an hour, then once a day.
    end(bad)
    discography.repair(library, library_db, [source])
    assert len(asked) == 4
    an_hour_later()
    discography.repair(library, library_db, [source])
    assert asked[4][0] == "third"
    end(bad)
    an_hour_later()
    discography.repair(library, library_db, [source])
    assert len(asked) == 5
    people["fourth"] = (16, 44100)
    assert discography.retry(["g"], library, library_db, [source]) == 0  # Unless the person asks for it.
    assert asked.pop()[0] == "fourth" and last()["repairs"] == 1
    end(bad)
    assert discography.retry(["g"], library, library_db, [source]) == 1  # Nobody is left.
    with pytest.raises(ValueError, match="not downloaded before"):
        discography.retry(["x"], library, library_db, [source])
    del people["fourth"]
    lucky_file.write_bytes(b"")

    # All of it fails: the whole album from the next person, in a folder of its own.
    discography.record_path(library_db).unlink()
    transfers.clear()
    asked.clear()
    ask()
    end(bad)
    discography.repair(library, library_db, [source])
    assert [(user, folder) for user, folder, _ in asked[2:]] == [("next", "Deftones Deftones 2003 copy 2/CD1"), ("next", "Deftones Deftones 2003 copy 2/CD2")]
    for file in transfers:
        file.update(state=ok, endedAt="2026-01-01T00:00:00.1234567Z") if file["state"] == "InProgress" else None
    for name in ("CD1/01 Hexagram", "CD1/02 Minerva", "CD2/01 Lucky You"):
        (source / "Deftones Deftones 2003 copy 2" / name).parent.mkdir(parents=True, exist_ok=True)
        (source / "Deftones Deftones 2003 copy 2" / f"{name}.flac").touch()
    discography.repair(library, library_db, [source])
    assert len(asked) == 4 and last()["settled"]

    # Better than the library: 24/44.1 is beaten by 24/48, and 24/48 by nobody who can send.
    transfers.clear()  # "gives" failed above.
    downloads = discography.Downloads(library, library_db, [source])
    asked.clear()
    assert downloads.album("h", "Deftones", False, [1, 1, 1, 24, 44100]) and asked[0][0] == "gives"
    assert downloads.album("i", "Deftones", False, [1, 0, 1, 24, 192000])  # A fake one loses to any.
    del people["offline"]
    assert not downloads.album("j", "Deftones", False, [1, 1, 1, 24, 48000])
    assert "nobody shares a better copy" in capsys.readouterr().out


def test_downloads_know_their_own_folders(tmp_path, monkeypatch):
    from groovedex import discography, soulseek, strays
    from groovedex.soulseek import Copy, SlskdError
    monkeypatch.setattr(discography, "editions", lambda group: (discography.Edition("Showbiz", "Muse", "1999", "CD", 1, (
        discography.Track(1, 1, "Intro", 200.0), discography.Track(1, 2, "Uno", 200.0))),))
    transfers, answers = [], []

    class Fake(soulseek.Slskd):
        find = staticmethod(lambda artist, words: [
            Copy(user, rf"m\Muse\Showbiz\0{n} {t}.flac", 1, 16, 44100, 200, True, 1) for user in "ab" for n, t in ((1, "Intro"), (2, "Uno"))])

        def transfers(self):
            return list(transfers)

        def download(self, copies, folder, batch=None):
            transfers.extend({"username": c.user, "filename": c.filename, "batchId": batch, "state": "Completed, Succeeded",
                              "endedAt": "2020-01-01T00:00:00Z"} for c in copies)
            if answers:
                raise answers.pop()
    monkeypatch.setattr(soulseek, "connect", lambda: Fake("", ""))
    source, library, db = tmp_path / "source", tmp_path / "library", tmp_path / "x.db"
    downloads = discography.Downloads(library, db, [source])
    assert downloads.album("11111111-a", "Showbiz", False) and downloads.album("22222222-b", "Showbiz", False)
    record = discography.read_record(db)
    assert [record[group][-1]["folders"] for group in record] == [["Muse Showbiz 1999"], ["Muse Showbiz 1999 22222222"]]

    # Known by the folder, however the uploader writes the artist.
    folder = source / "Muse Showbiz 1999"
    folder.mkdir(parents=True)
    for name in ("01 Intro", "02 Uno"):
        (folder / f"{name}.flac").touch()
    read = [strays.Album("MUSE (UK)", "Showbiz", [], folder)]
    assert discography.downloads_of(read, db) == {folder: "11111111-a"}
    downloads = discography.Downloads(library, db, [source])
    assert downloads.status("11111111-a", transfers)["state"] == "done" and downloads.status("22222222-b", transfers)["state"] == "held"
    # One transfer was cleared from slskd's list after its song came: it is not lost.
    assert downloads.lost("11111111-a", record["11111111-a"][-1], transfers[1:]) == []
    assert discography.unsettled(read, db) == {folder}

    # Without an answer slskd may have the album: the record stays. After a refusal it goes.
    answers[:] = [SlskdError("timed out")]
    with pytest.raises(SlskdError):
        downloads.album("33333333-c", "Showbiz", False)
    assert discography.read_record(db)["33333333-c"][-1]["batches"]
    transfers.clear()
    answers[:] = [SlskdError("offline", 404), SlskdError("offline", 404)]
    assert not downloads.album("44444444-d", "Showbiz", False)
    assert "44444444-d" not in discography.read_record(db)


def test_soulseek_blocked_artist(monkeypatch):
    from groovedex.soulseek import Slskd
    asked = []
    monkeypatch.setattr(Slskd, "search", lambda self, text: asked.append(text) or ([text] if "*" in text else []))
    slskd = Slskd("", "")
    assert slskd.find("Deftones", "Hearts/Wires") == ["*eftones Hearts Wires"]
    slskd.find("Deftones", "Gore")  # Known by now.
    assert asked == ["Deftones Hearts Wires", "*eftones Hearts Wires", "*eftones Gore"]
    monkeypatch.setattr(Slskd, "search", lambda self, text: [text])
    assert slskd.find("Pink Floyd", "Animals") == ["Pink Floyd Animals"]


def test_artist_picture(monkeypatch):
    from groovedex import discography
    links = [{"type": "image", "url": {"resource": "https://commons.wikimedia.org/wiki/File:Nirvana_around_1992.jpg"}}]
    monkeypatch.setattr(discography, "_get", lambda path, **k: {"url_relations": links})
    ids = ("5b11f4ce-a62d-471e-81fc-a69a8278c7da", "7527f6c2-d762-4b88-b5e2-9244f1e34c46")
    assert discography.picture(ids[0]) == "https://commons.wikimedia.org/wiki/Special:FilePath/Nirvana_around_1992.jpg?width=240"
    links.clear()
    assert discography.picture(ids[1]) == ""


def test_musicbrainz_answers_are_saved(tmp_path, monkeypatch):
    from requests.exceptions import ConnectionError as Offline

    from groovedex import discography
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    muse = "9c9f1380-2516-4fc9-a3e6-f9f61941d090"
    titles, asked = ["Showbiz"], []

    class Api:
        api_root = ""

        def get_json(self, url, params):
            asked.append(url)
            if not titles:
                raise Offline
            params["fmt"] = "json"
            return {"release_group_count": 1, "release_groups": [{"id": "g", "title": titles[0], "primary_type": "Album"}]}
    monkeypatch.setattr(discography, "_api", Api)
    assert discography.albums_by(muse) == discography.albums_by(muse) and len(asked) == 1
    assert time.time() - discography.albums_time(muse) < 60
    titles[0] = "Absolution"
    assert discography.albums_by(muse)[0]["title"] == "Showbiz"
    assert discography.albums_by(muse, fresh=True)[0]["title"] == "Absolution" == discography.albums_by(muse)[0]["title"]
    # Too old: asked again, but an old list is better than none.
    monkeypatch.setattr(discography, "KEEP_ANSWERS", 0)
    titles.clear()
    assert discography.albums_by(muse)[0]["title"] == "Absolution" and len(asked) == 3
    with pytest.raises(ValueError, match="did not answer"):
        discography.albums_by(muse, fresh=True)
    for name in ("Muse", "Deftones", "Muse"):
        discography.remember_artist({"id": muse if name == "Muse" else muse.replace("9c", "8c"), "name": name, "details": []})
    assert [artist["name"] for artist in discography.recent_artists()] == ["Muse", "Deftones"]


def test_downloaded_album_knows_its_release(tmp_path, monkeypatch):
    from groovedex import discography, strays
    from groovedex.discography import Edition, Track
    titles = ("Sunburn", "Escape", "Overdue")
    normal = Edition("Showbiz", "Muse", "1999", "CD", 1, tuple(Track(1, i, t, 200.0) for i, t in enumerate(titles, 1)), "normal")
    longer = normal._replace(tracks=(*normal.tracks, Track(1, 4, "Spiral Static", 200.0)), release="longer")
    monkeypatch.setattr(discography, "editions", lambda group: (longer, normal))
    library_db = tmp_path / "x.db"

    def folder(name, *files, artist="Muse"):
        for file in files:
            (tmp_path / name).mkdir(exist_ok=True)
            (tmp_path / name / f"{file}.flac").write_bytes(b"")
        return strays.Album(artist, "Showbiz", [strays.Track(1, 1, 13, file) for file in files], tmp_path / name)
    # Numbered by a longer edition, and one song came later from someone else.
    album, song = folder("album", "1. Sunburn", "11. Escape"), folder("song", "Muse - Overdue")
    other = folder("other", "1. Sunburn", "2. New Born")
    assert discography.releases_of([album, song], library_db) == {}  # Nothing downloaded.
    discography.record_path(library_db).write_text(json.dumps({"g": [{"songs": {
        "m\\Showbiz\\1. Sunburn.flac": normal.tracks[0], "m\\Showbiz\\11. Escape.flac": normal.tracks[1],
        "x/Muse - Overdue.flac": normal.tracks[2]}}]}))
    assert discography.releases_of([song, other, album], library_db) == {album.path: "normal", song.path: "normal"}
    assert discography.releases_of([album, other], library_db) == {}  # A song is still to come.
    # Another album name in the tags does not matter then: the song joins its release.
    song.name, album.release, song.release = "Overdue", "normal", "normal"
    plan = strays.plan([song, album], [])
    assert (plan.strays, plan.incomplete) == ([song], [album])
    album.artist = "Someone Else"
    assert discography.releases_of([album, song], library_db) == {}


def test_ttml_times_and_roles():
    from groovedex.lyrics.formats import is_word_synced, parse_ttml_time, ttml_to_enhanced_lrc
    assert [parse_ttml_time(value) for value in ("9.731", "1:02.345", "1.5s", "250ms", "x")] == [9731, 62345, 1500, 250, None]
    ttml = """<tt xmlns:ttm="t"><body><p begin="9.731"><span begin="9.731">Hello</span>
        <span begin="10.2">world</span><span ttm:role="x-translation">Ciao</span></p></body></tt>"""
    lyrics, words = ttml_to_enhanced_lrc(ttml)
    assert words and lyrics == "[00:09.73]<00:09.73>Hello <00:10.20>world"
    assert is_word_synced(lyrics) and is_word_synced(f"[ti:X]\n{lyrics}")
    assert not is_word_synced(f"Hello there\n{lyrics}")  # Written by an older version: to be fetched again.


def test_apple_id_is_of_the_same_song(monkeypatch):
    from groovedex.lyrics import providers

    def itunes(*songs, title="Another Brick in the Wall, Pt. 1", **more):
        rows = [{"trackId": i, "trackName": name, "artistName": "Pink Floyd", "trackTimeMillis": seconds * 1000} | more for i, (name, seconds) in enumerate(songs, 1)]
        monkeypatch.setattr(providers, "http_get", lambda *args, **options: (json.dumps({"results": rows}).encode(), {}))
        return providers.lookup_apple_track_id(providers.Song(title, "Pink Floyd", "", 190))
    assert itunes(("Another Brick in the Wall, Pt. 2", 190)) is None
    assert itunes(("Another Brick in the Wall, Pt. 1", 460), ("Another Brick in the Wall, Pt. 1", 191)) == "2"
    assert itunes(("Money", 190), title="Money", trackExplicitness="cleaned") is None
    assert itunes(("Money", 190), title="Money (Clean)", trackExplicitness="cleaned") == "1"


def test_lyrics_sync_touches_only_changed_files(tmp_path, monkeypatch):
    from groovedex import lyrics
    calls = []
    monkeypatch.setattr(lyrics, "run_beets", lambda command, **options: calls.append(command) or 0)
    monkeypatch.setattr(lyrics, "upgrade_track_lyrics", lambda path, *rest: ("word" if path.stem == "a" else "none", []))
    for name in "ab":
        (tmp_path / f"{name}.flac").touch()
    assert lyrics.lyrics_pass(tmp_path / "c.yaml", [tmp_path / "a.flac", tmp_path / "b.flac"], 1, False)
    assert [command[-1] for command in calls] == [f"path:{tmp_path}/a.flac"]
    monkeypatch.setattr(lyrics, "upgrade_track_lyrics", lambda *args: ("none", []))
    assert lyrics.lyrics_pass(tmp_path / "c.yaml", [tmp_path / "a.flac"], 1, False) and len(calls) == 1  # Never the whole library.


def test_other_recordings_are_not_editions():
    from groovedex.text import is_live, norm_match, strip_edition
    assert strip_edition("1989 (Taylor's Version)") == "1989 (Taylor's Version)" and strip_edition("Help! (2009 Version) [Deluxe]") == "Help!"
    assert norm_match("÷") != norm_match("×") and norm_match("かき") != norm_match("かぎ") and norm_match("Beyoncé") == "beyonce"
    for title in ("X (Live)", "X (Live at Wembley)", "X [Live 1993]", "X - Live", "X (Acoustic, Live)", "X (2011 Live Version)"):
        assert is_live(title), title
    for title in ("Song (Where We Live)", "Alive (Live Your Life)", "Live Forever"):
        assert not is_live(title), title


def test_verdict_needs_a_working_ffmpeg_and_follows_the_audio(tmp_path, monkeypatch):
    import subprocess

    from mutagen.flac import FLAC

    from groovedex import spectrum
    track, record = tmp_path / "a.flac", tmp_path / "v.json"

    def noise(seed):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=d=2:r=44100:seed={seed}", str(track)], check=True)
    noise(1)
    results = [None, ["fake"], []]
    monkeypatch.setattr(spectrum, "analyze", lambda *args: results.pop(0))
    verdicts = spectrum.Verdicts(record)
    assert verdicts.notes(track) == [] and not verdicts.entries  # ffmpeg failed: look again.
    assert verdicts.notes(track) == ["fake"]
    audio = FLAC(track)
    audio["title"] = "New tag"
    audio.save()
    assert verdicts.notes(track) == ["fake"] and len(results) == 1
    noise(2)  # As long as the first.
    assert verdicts.notes(track) == [] and not results


def test_check_survives_an_odd_file(tmp_path, monkeypatch, capsys):
    import subprocess

    from mutagen.oggopus import OggOpus

    from groovedex import check
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    library = tmp_path / "library"
    library.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(library / "a.opus")], check=True)
    audio = OggOpus(library / "a.opus")
    audio["metadata_block_picture"] = "no base64!"
    audio.save()
    (tmp_path / "out.flac").write_bytes(b"x")
    (library / "b.flac").symlink_to(tmp_path / "out.flac")
    assert check.check_tracks(library, decode=False) == 1
    out = capsys.readouterr().out
    assert "unreadable: 2" in out and "decode errors: not checked" in out


def noise(path: Path, bits: int = 16, seconds: int = 1, **tags) -> None:
    from mediafile import MediaFile
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"anoisesrc=d={seconds}:r=44100:a=0.3",
                    "-sample_fmt", "s32" if bits == 24 else "s16", str(path)], check=True)
    media = MediaFile(path)
    for name, value in ({"artist": "Art", "albumartist": "Art", "album": "Alb", "year": 2001} | tags).items():
        setattr(media, name, value)
    media.save()


def real_import(tmp_path: Path, *folders: Path, plugins: str = "quality_upgrade,inline", **options) -> subprocess.Popen:
    """beets itself, with the settings of groovedex, but without network."""
    from groovedex.config import BEET, make_config
    settings = tmp_path / "run.yaml"
    settings.write_text(make_config(tmp_path / "lib", tmp_path / "b.db", as_is=True, auto=True, **options))
    return subprocess.Popen([*BEET, "-c", str(settings), "-p", plugins, "import", *map(str, folders)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env={**os.environ, "BEETSDIR": str(tmp_path)})


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
@pytest.mark.parametrize("force", [False, True])
def test_two_copies_in_one_import_leave_the_sources_alone(tmp_path, force):
    from beets.library import Library
    for name, bits in (("A", 16), ("B", 24)):
        for number, title in enumerate(("One", "Two"), 1):
            noise(tmp_path / name / f"{number}.flac", bits, title=title, track=number)
    run = real_import(tmp_path, tmp_path / "A", tmp_path / "B", force=force)
    assert run.wait(60) == 0, run.stdout.read()
    assert len(list((tmp_path / "A").iterdir())) == len(list((tmp_path / "B").iterdir())) == 2
    items = list(Library(str(tmp_path / "b.db"), directory=str(tmp_path / "lib")).items())
    assert [item.bitdepth for item in items] == [24, 24] and all(item.filepath.is_relative_to(tmp_path / "lib") for item in items)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_better_copy_of_one_intro_keeps_the_other(tmp_path):
    from beets.library import Library
    for number, title in enumerate(("Intro", "Song", "Intro"), 1):
        noise(tmp_path / "A" / f"{number}.flac", title=title, track=number)
    noise(tmp_path / "B" / "1.flac", 24, title="Intro", track=1)
    for folder in "AB":
        assert real_import(tmp_path, tmp_path / folder).wait(60) == 0
    items = Library(str(tmp_path / "b.db"), directory=str(tmp_path / "lib")).items()
    assert sorted((item.track, item.bitdepth) for item in items) == [(1, 24), (2, 16), (3, 16)]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_import_goes_on_after_a_failed_copy(tmp_path):
    from beets.library import Library
    noise(tmp_path / "A" / "1.flac", title="One", track=1)
    noise(tmp_path / "A" / "2.flac", title="Two", track=2)
    noise(tmp_path / "B" / "1.flac", 24, title="One", track=1)
    assert real_import(tmp_path, tmp_path / "A").wait(60) == 0
    database = tmp_path / "b.db"
    # As if the import of B had stopped between the database and the copy.
    library = Library(str(database), directory=str(tmp_path / "lib"))
    item = next(item for item in library.items() if item.track == 1)
    item.filepath.unlink()
    item.path = os.fsencode(tmp_path / "B" / "1.flac")
    item.store()
    assert [track.number for track in strays.library_albums(database, tmp_path / "lib")[0].tracks] == [2]
    assert real_import(tmp_path, tmp_path / "B").wait(60) == 0
    items = list(Library(str(database), directory=str(tmp_path / "lib")).items())
    assert sorted((item.track, item.bitdepth) for item in items) == [(1, 24), (2, 16)]
    assert all(item.filepath.is_file() and item.filepath.is_relative_to(tmp_path / "lib") for item in items)
    assert (tmp_path / "B" / "1.flac").is_file()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_stop_ends_an_import_that_measures_the_loudness(tmp_path):
    import signal
    for number in range(32):
        noise(tmp_path / f"A{number}" / "1.flac", seconds=60, title="One", track=1, album=f"Alb{number}")
    run = real_import(tmp_path, *(tmp_path / f"A{number}" for number in range(32)),
                      plugins="quality_upgrade,inline,replaygain,clean_stop")
    deadline = time.time() + 30
    while not list((tmp_path / "lib").rglob("*.flac")) and time.time() < deadline:
        time.sleep(0.02)
    run.send_signal(signal.SIGINT)
    try:
        run.communicate(timeout=20)
    finally:
        run.kill()
    assert len(list((tmp_path / "lib").rglob("*.flac"))) < 32


def test_the_quality_of_most_songs_comes_first():
    from groovedex.dedupe import quality_of
    cd, hires, mp3 = (16, 44100, "FLAC"), (24, 96000, "FLAC"), (0, 44100, "MP3")
    assert quality_of([hires, cd, cd]) == "16/44.1, 24/96" and quality_of([cd, hires, hires]) == "24/96, 16/44.1"
    assert quality_of(iter([mp3, cd, hires])) == "24/96, 16/44.1, MP3"  # As many of each: the best first.
    assert quality_of([hires, (24, 96000, "ALAC"), cd, cd, cd, (24, 96000, "FLAC"), (24, 96000, "ALAC")]) == "24/96, 16/44.1" and quality_of([]) == ""


def test_lyrics_with_their_times():
    lines = formats.timed_lines("\n[ar:Muse]\n[00:02.50]<00:02.50>First <00:03.00>line<00:03.90>\n[00:05.00]\n[00:12.00][00:06.00]Twice\n\n")
    assert lines == [{"at": 2.5, "parts": [[2.5, "First "], [3.0, "line"]]}, {"at": 5.0, "parts": []}, {"at": 6.0, "parts": [[None, "Twice"]]}, {"at": 12.0, "parts": [[None, "Twice"]]}]
    assert formats.timed_lines("One\n\n[Chorus]\nTwo\n") == [{"at": None, "parts": [[None, text]] if text else []} for text in ("One", "", "[Chorus]", "Two")]
    assert formats.timed_lines("Untimed\n[01:00.00]Timed")[0]["at"] is None and formats.timed_lines("") == formats.timed_lines(" \n") == []


def test_job_sends_only_new_lines_and_a_stop_is_no_failure():
    from groovedex import ui
    job, gate = ui.Job(), threading.Event()

    def work(job):
        job.lines.append("one")
        gate.wait(5)
        return 1
    job.start("Download", work, {"songs": ["a"], "title": "A"})
    while not job.lines:
        time.sleep(0.01)
    state = job.state()
    job.lines.append("two")
    assert job.state(state["number"], 1)["lines"] == ["two"] and job.state(99, 1)["lines"] == ["one", "two"]
    job.start("Download", work, {"songs": ["a"], "title": "Another title"})  # The same download.
    assert not job.waiting
    job.stop()
    job.start("Download", lambda job: 0, {"songs": ["b"]})  # Asked for while the other one stops.
    gate.set()
    job.thread.join(5)
    assert not job.failed and not job.running
    job.close()
    with pytest.raises(ui.Busy):
        job.start("Import", work)


def test_strays_and_history(tmp_path):
    import pickle
    track = strays.Track
    lone = strays.Album("Art", "Alb", [track(1, 1, 0, "One")], Path("/a"))
    single = strays.Album("Art", "One", [track(1, 1, 0, "One")], Path("/b"))
    plan = strays.plan([lone, single], [strays.Album("Art", "Alb", [track(1, i, 3, str(i)) for i in (2, 3)], release="x", id=1)])
    assert plan.strays == [lone] and plan.normal == [single]
    for name in ("Box/A", "Box/B"):
        (tmp_path / name).mkdir(parents=True)
        (tmp_path / name / "1.flac").touch()
    history = tmp_path / "s.pickle"
    history.write_bytes(pickle.dumps({"taghistory": {(os.fsencode(tmp_path / "Box/A"),)}}))
    assert importer.not_imported([tmp_path / "Box"], history) == [tmp_path / "Box"]  # B is not in yet.
    strays.remember(history, [tmp_path / "Box"])
    assert importer.not_imported([tmp_path / "Box"], history) == []
    (tmp_path / "Foo; Bar").mkdir()
    assert importer.skipped_albums(f"skip {tmp_path}/Foo; Bar\n") == [tmp_path / "Foo; Bar"]


def test_a_download_stuck_in_a_queue_is_given_up(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from groovedex import discography, soulseek
    from groovedex.playlist import Wanted
    monkeypatch.setattr(discography, "editions", lambda group: (discography.Edition("Showbiz", "Muse", "1999", "CD", 1, (
        discography.Track(1, 1, "Sunburn", 200.0), discography.Track(1, 2, "Uno", 200.0))),))
    transfers, cancelled, people = [], [], ["a"]

    def copy(user, n, t):
        return soulseek.Copy(user, rf"m\Muse\Showbiz\0{n} {t}.flac", 1, 16, 44100, 200, True, 1)

    class Fake(soulseek.Slskd):
        find = staticmethod(lambda artist, words: [copy(user, n, t) for user in people for n, t in ((1, "Sunburn"), (2, "Uno"))])

        def transfers(self):
            return list(transfers)

        def download(self, copies, folder, batch=None):
            transfers.extend({"id": f"{c.user}{len(transfers)}", "username": c.user, "filename": c.filename, "batchId": batch,
                              "state": "Queued, Remotely", "requestedAt": datetime.now(UTC).isoformat()} for c in copies)

        def call(self, method, path, *args, **kwargs):
            assert method == "DELETE"
            cancelled.append(path)
            if len(cancelled) == 1:
                raise soulseek.SlskdError("gone", 404)
    monkeypatch.setattr(soulseek, "connect", lambda: Fake("", ""))
    source, library, db = tmp_path / "source", tmp_path / "library", tmp_path / "x.db"
    source.mkdir()

    def age(file, hours):
        file["requestedAt"] = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    assert discography.Downloads(library, db, [source]).album("g", "Showbiz", False)
    age(transfers[0], 23)
    assert not soulseek.stuck(transfers[0]) and not soulseek.stuck({"state": "Queued, Remotely"})
    age(transfers[0], 25)
    assert soulseek.stuck(transfers[0]) and not soulseek.stuck(transfers[0] | {"state": "InProgress"})
    assert not soulseek.stuck(transfers[0] | {"state": "Queued, Locally"})  # slskd itself holds it back.

    discography.repair(library, db, [source])
    assert len(transfers) == 2 and not cancelled  # Nobody else has it: the place in the queue stays.
    people.append("b c/")
    record = discography.read_record(db)
    record["g"][-1]["repaired"] = 0
    discography.record_path(db).write_text(json.dumps(record))
    discography.repair(library, db, [source])
    assert [file["username"] for file in transfers] == ["a", "a", "b c/"]
    assert cancelled == ["transfers/downloads/a/a0"]  # That slskd no longer knows it is no problem.

    # The same for a single song.
    transfers[:] = transfers[1:2]
    age(transfers[0], 30)
    transfers[0]["username"] = "x y/"
    assert soulseek.progress(Wanted("Uno", ["Muse"], "Showbiz", 200.0, ""), transfers) == {"state": "failed", "percent": 0}
    soulseek.run([Wanted("Uno", ["Muse"], "Showbiz", 200.0, "")])
    assert len(transfers) == 2 and cancelled[1:] == ["transfers/downloads/x%20y%2F/a1"]


def test_import_needs_space(tmp_path, monkeypatch):
    from types import SimpleNamespace
    folder, library = tmp_path / "a", tmp_path / "lib"
    folder.mkdir()
    library.mkdir()
    (folder / "1.flac").write_bytes(b"x" * 1000)
    assert importer.lacks_space([folder], library, False) == ""
    monkeypatch.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(free=10))
    monkeypatch.setattr(importer, "clones", lambda *args: False)
    assert "Not enough space" in importer.lacks_space([folder], library, False)
    assert importer.lacks_space([folder], library, True) == ""  # A move on the same disk.
    monkeypatch.setattr(importer, "clones", lambda *args: True)
    assert importer.lacks_space([folder], library, False) == ""


def test_the_page_reads_the_library_once_and_again_after_a_change(tmp_path, monkeypatch):
    from beets.library import Item, Library

    from groovedex import ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    site = ui.Site(tmp_path / "lib", [], None)
    assert site.read() == ([], ([], [], 0)) and site.items() == []
    site.library_db.parent.mkdir(parents=True, exist_ok=True)

    def add(title):
        Library(str(site.library_db), directory=str(tmp_path / "lib")).add_album(
            [Item(title=title, album=title, albumartist="B", path=os.fsencode(tmp_path / "lib" / f"{title}.flac"))])
        os.utime(site.library_db, (time.time() - 60, time.time() - 60 + len(title)))
    add("One")
    first = site.read()
    songs = site.items()
    assert [item.title for item in songs] == ["One"] and site.read() is first and site.items() is songs
    add("Three")
    assert {item.title for item in site.items()} == {"One", "Three"} == {album["album"] for album in site.read()[1][0]}
    changed = site.read()
    site.verdicts_record.write_text("{}")  # Just now: it may change again within the same tick.
    assert site.read() is not changed and site.read() is not site.read()


def test_repair_gives_way_to_an_import():
    from groovedex import ui
    job, ran = ui.Job(), []

    def repair(job):
        ran.append("repair")
        while not job.stopping:
            time.sleep(0.01)
        return 1
    gate = threading.Event()
    job.start(ui.REPAIR, repair)
    assert not job.occupied()
    job.start("Download", lambda job: ran.append("download"), {"songs": ["a"]})
    job.start("Import", lambda job: ran.append("import") or not gate.wait(5))
    with pytest.raises(ui.Busy, match="Another task is running"):
        job.start("Import", repair)
    assert job.asked() == [{"songs": ["a"]}] and job.state()["waiting"] == [{"songs": ["a"]}]
    gate.set()
    job.thread.join(5)
    assert ran == ["repair", "import", "download"] and not job.running and not job.failed


def test_a_long_log_is_shortened(monkeypatch):
    from groovedex import ui
    monkeypatch.setattr(ui, "LOG_LINES", 3)
    job, gates = ui.Job(), [threading.Event(), threading.Event()]

    def work(name, gate):
        def run(job):
            for i in range(4):
                job.say(f"{name}{i}")
            gate.wait(5)
        return run
    job.start("Download", work("a", gates[0]), {"songs": ["a"]})
    job.start("Download", work("b", gates[1]), {"songs": ["b"]})
    while "a3" not in job.lines:
        time.sleep(0.01)
    seen = job.state()
    assert (seen["first"], seen["lines"]) == (1, ["a1", "a2", "a3"])
    gates[0].set()
    while "b3" not in job.lines:
        time.sleep(0.01)
    assert job.lines == ["b1", "b2", "b3"]
    assert job.state(seen["number"], 4)["lines"] == ["b1", "b2", "b3"]  # Never more than the limit.
    assert job.state(seen["number"], 8)["lines"] == ["b3"] and job.state(seen["number"], 9)["lines"] == []
    gates[1].set()
    job.thread.join(5)


def test_several_downloads_are_queued_at_once(tmp_path, monkeypatch):
    from groovedex import ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    started = []
    monkeypatch.setattr(ui.Site, "run_commands", lambda site, title, *commands, request=None, **k: started.append(request))
    site = ui.Site(tmp_path / "lib", [], None)
    good = {"tool": "repair", "albums": ["1c9f1380-2516-4fc9-a3e6-f9f61941d090"]}
    bad = [{"tool": "backup"}, {"tool": "repair", "albums": ["x"]}, {}]
    refused = site.queue([good, *bad, good])
    assert started == [good, good] and [entry["request"] for entry in refused] == bad and all(entry["error"] for entry in refused)


def test_song_made_from_a_lossy_file():
    import numpy as np

    from groovedex.spectrum import judge

    def pcm(rate, drop):
        spectrum = np.fft.rfft(np.random.default_rng(1).normal(0, 0.1, rate * 4))
        spectrum[np.fft.rfftfreq(rate * 4, 1 / rate) > 20000] *= 10 ** (-drop / 20)
        signal = np.fft.irfft(spectrum)
        return (np.stack([signal, signal], axis=1) * 2**31).astype("<i4")
    assert "made from a lossy file: the sound stops at 20" in judge(pcm(44100, 30), 44100, 16)[0]
    assert judge(pcm(44100, 20), 44100, 16) == [] and judge(pcm(96000, 30), 96000, 24) == []
    assert "upsampled" in judge(pcm(96000, 60), 96000, 24)[0]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_analyze_reads_real_files(tmp_path, monkeypatch):
    from mutagen.flac import FLAC

    from groovedex import spectrum
    real, lossy, fake = tmp_path / "real.flac", tmp_path / "a.mp3", tmp_path / "fake.flac"
    noise(real, seconds=6)
    for old, new, options in ((real, lossy, ["-b:a", "320k"]), (lossy, fake, ["-sample_fmt", "s16"])):
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(old), *options, str(new)], check=True)
    assert spectrum.analyze(real, FLAC(real).info) == []
    assert "made from a lossy file" in spectrum.analyze(fake, FLAC(fake).info)[0]

    # A song that passed with the old limit is looked at again, once.
    verdicts = spectrum.Verdicts(tmp_path / "v.json")
    assert verdicts.notes(fake)
    entry = verdicts.entries[str(fake)]
    verdicts.entries[str(fake)] = {"stamp": entry["stamp"], "notes": [], "ok": False}
    assert verdicts.notes(fake) and verdicts.entries[str(fake)] == entry
    monkeypatch.setenv("PATH", str(tmp_path))
    assert spectrum.analyze(real, FLAC(real).info) is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_lyrics_reach_the_files(tmp_path, monkeypatch):
    from mutagen.flac import FLAC
    from mutagen.id3 import ID3

    from groovedex import lyrics
    words = "[00:01.00]<00:01.00>One <00:01.50>two\n[00:03.20]Line only"
    flac, mp3 = tmp_path / "a.flac", tmp_path / "a.mp3"
    noise(flac, title="Song")
    noise(mp3, title="Song")
    assert tags.write_embedded_lyrics(flac, words, "Test") and tags.write_embedded_lyrics(mp3, words, "Test")
    assert FLAC(flac)["lyrics"] == [words] and FLAC(flac)["lyrics_source"] == ["Test"] and FLAC(flac)["title"] == ["Song"]
    [timed] = ID3(mp3).getall("SYLT")
    assert timed.text == [("One ", 1000), ("two", 1500), ("Line only", 3200)]
    assert str(ID3(mp3)["USLT::eng"]) == words

    def no_network(*args):
        raise AssertionError("asked for lyrics")
    monkeypatch.setattr(lyrics, "search", no_network)
    for path in (flac, mp3):  # Word for word already: nothing is better.
        assert lyrics.upgrade_track_lyrics(path, 1, 1, False)[0] == "kept"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_lyrics_pass_keeps_the_entries_of_missing_files(tmp_path, monkeypatch):
    from beets.library import Library

    from groovedex import lyrics
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    folder, library = tmp_path / "A", tmp_path / "lib"
    for number, title in enumerate(("One", "Two"), 1):
        noise(folder / f"{number}.flac", title=title, track=number)
    assert real_import(tmp_path, folder).wait(60) == 0
    db = config.organizer_library_db(library)
    db.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(tmp_path / "b.db", db)
    songs = sorted(library.rglob("*.flac"))

    def worker(paths, jobs, force, upgraded, dry_run):
        tags.write_embedded_lyrics(songs[0], "[00:01.00]New", "Test")
        os.utime(songs[0], (time.time() + 5,) * 2)  # beets compares whole seconds.
        songs[1].unlink()
        upgraded.extend(songs)
    monkeypatch.setattr(lyrics, "lyrics_worker", worker)
    lyrics.lyrics_pass(config.write_config(library, db), songs, 1, False)
    items = sorted(Library(str(db), directory=str(library)).items(), key=lambda item: item.track)
    assert [item.title for item in items] == ["One", "Two"] and items[0].lyrics == "[00:01.00]New"


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("flac"), reason="needs ffmpeg and flac")
def test_check_tells_a_good_library_from_a_bad_one(tmp_path, monkeypatch, capsys):
    from beets.library import Library
    from mediafile import Image as Cover
    from mediafile import MediaFile

    from groovedex import cli
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    picture = io.BytesIO()
    Image.new("RGB", (1000, 1000)).save(picture, "JPEG")
    for number, title in enumerate(("One", "Two"), 1):
        song = tmp_path / "A" / f"{number}.flac"
        noise(song, title=title, track=number, rg_track_gain=-3.0, rg_album_gain=-3.0, rg_track_peak=0.5, rg_album_peak=0.5)
        media = MediaFile(song)
        media.images = [Cover(picture.getvalue())]
        media.save()
    assert real_import(tmp_path, tmp_path / "A").wait(60) == 0
    library = tmp_path / "lib"
    db = config.organizer_library_db(library)
    db.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(tmp_path / "b.db", db)

    def run(*options):
        monkeypatch.setattr(sys, "argv", ["groovedex", "check", "--library", str(library), *options])
        code = cli.main()
        return code, capsys.readouterr().out
    code, out = run()
    assert code == 0, out
    assert "decode errors: 0" in out

    # Damaged in the middle: only decoding tells.
    song = sorted(library.rglob("*.flac"))[0]
    good = song.read_bytes()
    song.write_bytes(good[:-20000] + bytes(5000) + good[-15000:])
    code, out = run()
    assert code == 1 and "decode errors (1)" in out
    code, out = run("--fast")
    assert code == 0 and "decode errors: not checked" in out
    song.write_bytes(good)

    entries = Library(str(db), directory=str(library))
    item = next(iter(entries.items()))
    old = item.path
    item.path = os.fsencode(tmp_path / "A" / "1.flac")  # An import that stopped before the copy.
    item.store()
    code, out = run("--fast")
    assert code == 1 and "never copied to the library, import the album again (1)" in out and "not in the beets database (1)" in out
    item.path = old
    item.store()
    song.unlink()
    code, out = run("--fast")
    assert code == 1 and "the file is gone (1)" in out


def test_ctrl_c_drops_the_waiting_tasks():
    from groovedex.pool import thread_pool
    ran, gate = [], threading.Event()

    def work(number):
        ran.append(number)
        gate.wait(5)
        ran.append("ended")
    with pytest.raises(KeyboardInterrupt), thread_pool(1) as pool:
        futures = [pool.submit(work, number) for number in range(3)]
        while not ran:
            time.sleep(0.01)
        threading.Timer(0.2, gate.set).start()
        raise KeyboardInterrupt
    assert ran == [0, "ended"] and all(future.cancelled() for future in futures[1:])


def test_copies_of_album_songs_need_no_choice():
    from groovedex.strays import Album, Track, copies
    album = Album("Tyler, The Creator", "Flower Boy", [Track(1, 7, 14, "Garden Shed", 223.9), Track(1, 10, 14, "911 / Mr. Lonely", 255.7)])

    def song(title, seconds):
        return Album("Tyler, The Creator", "Flower Boy", [Track(1, 10, 14, title, seconds)])
    assert copies(song("911 _ Mr. Lonely", 255.7), album) and copies(song("Garden Shed", 226.4), album)
    assert not copies(song("Garden Shed", 240), album) and not copies(song("Garden Shed (Live)", 223.9), album)
    assert not copies(song("Boredom", 223.9), album) and not copies(Album("a", "b", []), album)
    here, there = config.make_config(Path("/d"), Path("/x.db")), config.make_config(Path("/d"), Path("/x.db"), partial=True, target=3)
    assert "album_id: 0.0" not in here and "album_id: 0.0\n    track_id: 0.0" in there


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_folder_without_a_better_song_is_done(tmp_path):
    for folder in "AB":
        noise(tmp_path / folder / "1.flac", title="One", track=1)
        assert real_import(tmp_path, tmp_path / folder).wait(60) == 0
    assert len(list((tmp_path / "lib").rglob("*.flac"))) == 1
    assert importer.not_imported([tmp_path / "A", tmp_path / "B"], (tmp_path / "b.db").with_suffix(".state.pickle")) == []


def test_imports_wait_for_their_turn(tmp_path, monkeypatch):
    from groovedex import ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    for name in "ABC":
        (tmp_path / "src" / name).mkdir(parents=True)
        (tmp_path / "src" / name / "1.flac").touch()
    ran, started, gate = [], threading.Event(), threading.Event()

    class Command:
        """In place of groovedex itself: runs until it is allowed to end."""
        pid, stdout, stderr = 0, ('{"type": "result", "outcome": "ok", "error": null, "data": {"added": [], "skipped": [], "videos": [], "dry_run": false}}',), ()

        def __init__(self, command, **options):
            ran.append([word.rpartition("/")[2] for word in command if word.startswith(("--only=", "--album="))])
            started.set()

        def wait(self):
            gate.wait(5)
            return 0
    monkeypatch.setattr(ui.subprocess, "Popen", Command)
    monkeypatch.setattr(ui.Job, "interrupt", staticmethod(lambda process: None))

    def wants(name, **options):
        return {"tool": "import", "folders": [str(tmp_path / "src" / name)], "title": name} | options

    def site():
        one = ui.Site(tmp_path / "library", [tmp_path / "src"], None)
        one.keep_queue()
        return one
    first, download = site(), {"tool": "repair", "albums": ["1c9f1380-2516-4fc9-a3e6-f9f61941d090"]}
    assert first.queue([wants("A"), download, wants("B"), wants("B", title="again"), wants("C", partial=True)]) == []
    assert [request.get("title") for request in first.job.asked()] == ["A", "B", "C", None]  # Before the downloads.
    with pytest.raises(ui.Busy):
        first.start_tool({"tool": "lyrics"})
    with pytest.raises(ValueError, match="in the queue"):
        first.trash([str(tmp_path / "src" / "B")])
    first.job.stop(wants("B"))
    assert started.wait(5)
    first.job.close()  # Ctrl+C.
    gate.set()
    first.job.thread.join(5)
    first.queue_lock.close()
    assert ran == [["A"]]
    second = site()  # The import that was cut off goes on, then the others.
    second.job.thread.join(5)
    assert ran[1:] == [["A"], ["C"], ["--only=1c9f1380-2516-4fc9-a3e6-f9f61941d090"]] and second.job.asked() == []

    # The repair that groovedex starts by itself gives way to them.
    gate.clear()
    ran.clear()
    second.job.start(ui.REPAIR, lambda job: ran.append("repair") or gate.wait(5) and 0)
    second.start_tool(download)
    second.start_tool(wants("A"))
    second.start_tool(wants("B"))
    assert second.job.stopping and [request.get("title") for request in second.job.asked()] == ["A", "B", None]
    gate.set()
    second.job.thread.join(5)
    assert ran[:3] == ["repair", ["A"], ["B"]] and not second.job.failed


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_page_knows_which_folders_hold_songs_of_an_album(tmp_path, monkeypatch):
    from groovedex import ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    for number, title in ((1, "Airbag"), (2, "Paranoid Android")):
        noise(tmp_path / "src" / "Album" / f"{number}.flac", title=title, track=number, tracktotal=3)
    noise(tmp_path / "src" / "Let Down" / "3.flac", title="Let Down", track=3, tracktotal=3)
    [row] = ui.Site(tmp_path / "library", [tmp_path / "src"], None).state()["waiting"]
    song = str(tmp_path / "src" / "Let Down")
    assert row["folders"] == [str(tmp_path / "src" / "Album"), song] and row["parts"] == {song: ["Let Down"]} and row["holes"] == []


def test_folders_leave_the_list(tmp_path, monkeypatch, capfd):

    from groovedex import auto, discography, inbox, records, ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    source, trash = tmp_path / "src", tmp_path / "trash"
    trash.mkdir()
    for name in ("A", "B", "C", "D/CD 1", "D/CD 2"):
        (source / name).mkdir(parents=True)
        (source / name / "1.flac").touch()
    site = ui.Site(tmp_path / "library", [source], None)
    a, b, c, d = (str(source / name) for name in "ABCD")

    def names(key="waiting"):
        return [row["name"] for row in site.state()[key]]
    assert names() == ["A", "B", "C", "D"] and names("hidden") == []
    inbox.hide(site.library_db, [source], [source / 'A'], True)
    assert names() == ["B", "C", "D"] and site.state()["hidden"] == [{"folder": a, "name": "A"}]
    offered = []
    monkeypatch.setattr(auto, "due", lambda pending, *rest: offered.extend(pending))
    auto.run([source], tmp_path / "library", None, tmp_path)
    assert [folder.name for folder in offered] == ["B", "C", "D"]
    discography.wanted_again(site.library_db, {"a song"})  # Shows hidden downloads again, not folders.
    assert names("hidden") == ["A"]
    inbox.hide(site.library_db, [source], [source / 'A'], False)
    assert names() == ["A", "B", "C", "D"]

    moved = []

    def send2trash(folder):
        if str(folder) == c:
            raise OSError("no trash here")
        moved.append(shutil.move(folder, trash))
    monkeypatch.setattr(inbox, "send2trash", send2trash)
    monkeypatch.setattr(discography, "downloads_of", lambda folders, db: {folder.path: f"group {folder.path.name}" for folder in folders})

    def trash_them(*folders, sources=(source,)):
        return inbox.trash(site.library, site.library_db, list(sources), [Path(folder) for folder in folders], yes=True, dry_run=False)
    assert trash_them(b, d) == 0
    assert names() == ["A", "C"] and len(moved) == 2
    with records.recording("inbox --trash", True):
        trash_them(c)
        assert records.result(0) == 1
    assert "no trash here" in capfd.readouterr().out
    # What is gone is not downloaded again; what is still there is not forgotten.
    assert discography.read_hidden(site.library_db) == {"group B", "group D"}
    (source / "A" / "2.flac.part").touch()
    for bad, why, kind in ((a, "still downloading", config.Failed), (source, "not a folder", ValueError), (tmp_path, "not a folder", ValueError)):
        with pytest.raises(kind, match=why):
            trash_them(bad)
    with pytest.raises(config.Failed, match="other albums"):  # The source is the album.
        trash_them(c, sources=[source / "C"])
    assert (source / "C" / "1.flac").exists()


def test_only_flac_is_downloaded():
    from groovedex import soulseek
    from groovedex.playlist import Wanted
    song = Wanted("Tinfoil", ["Linkin Park"], "Living Things", 71.0, "")
    flac, *others = (soulseek.Copy("u", rf"m\Linkin Park\Living Things\11. Tinfoil.{kind}", 1, bits, rate, 71, True, 1)
                     for kind, bits, rate in (("FLAC", 16, 44100), ("wav", 32, 192000), ("ape", 24, 96000), ("mp3", 0, 44100)))
    assert soulseek.choose(song, [*others, flac], set()) == [flac] and soulseek.choose(song, others, set()) == []


def test_what_nobody_shares_is_looked_for_every_day(tmp_path, monkeypatch, capsys):
    from beets.library import Item, Library

    from groovedex import discography, soulseek, ui
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.toml")
    config.save_user_settings({"slskd_key": "k"})
    monkeypatch.setattr(discography, "editions", lambda group: (discography.Edition("Showbiz", "Muse", "1999", "CD", 1, (
        discography.Track(1, 1, "Sunburn", 200.0),)),))
    shared, transfers, searches = [], [], []

    class Fake(soulseek.Slskd):
        def find(self, artist, words):
            searches.append(words)
            return [soulseek.Copy("a", rf"m\Muse\Showbiz\01 {t}.flac", 1, 16, 44100, 200, True, 1) for t in shared]

        def transfers(self, timeout=0):
            return list(transfers)

        def download(self, copies, folder, batch=None):
            transfers.extend({"id": "1", "username": c.user, "filename": c.filename, "batchId": batch, "state": "InProgress"} for c in copies)
    monkeypatch.setattr(soulseek, "connect", lambda: Fake("", ""))
    source = tmp_path / "src"
    source.mkdir()
    site = ui.Site(tmp_path / "lib", [source], None)
    db, one, two = site.library_db, "1c9f1380-2516-4fc9-a3e6-f9f61941d090", "2c9f1380-2516-4fc9-a3e6-f9f61941d090"
    db.parent.mkdir(parents=True, exist_ok=True)
    Library(str(db), directory=str(site.library)).add_album([Item(title="Other", album="Showbiz", albumartist="Muse", path=os.fsencode(site.library / "o.flac"))])
    site.outputs.mkdir(parents=True)
    site.library.mkdir()
    (site.outputs / "missing.csv").write_text('"Track Name","Artist Name(s)","Album Name","Duration (ms)"\n"Fillip","Muse","Showbiz","200000"\n')
    [song] = [row["id"] for row in site.wanted()]

    def a_day_later():
        looking = discography.read_looking(db)
        discography.looking_path(db).write_text(json.dumps({name: entry | {"last": time.time() - 25 * 3600} for name, entry in looking.items()}))

    def repair():
        searches.clear()
        assert discography.repair(site.library, db, [source]) == 0
        return searches
    discography.download([{"id": group, "title": "Showbiz", "kind": "Albums"} for group in (one, two)], site.library, db, [source])
    monkeypatch.setattr(sys, "argv", ["groovedex", "download", "--from", str(site.outputs / "missing.csv"), "--library", str(site.library)])
    from groovedex import cli
    assert cli.main() == 1  # Nobody shares it.
    assert [(row["id"], row["title"], row["artist"], row["album"]) for row in site.state()["looking"]] == [
        (one, "Showbiz", "Muse", None), (two, "Showbiz", "Muse", None), (song, "Fillip", "Muse", "Showbiz")]
    assert repair() == []  # Not before a day has passed.
    a_day_later()
    assert len(repair()) == 3 and repair() == [] and len(discography.read_looking(db)) == 3
    discography.hide(site.library, db, [two], True)  # "Stop looking".
    a_day_later()
    shared[:] = ["Sunburn", "Fillip"]
    assert len(repair()) == 2 and discography.read_looking(db) == {}
    assert {file["filename"][-10:] for file in transfers} == {"nburn.flac", "illip.flac"}

    # By hand, before the day is over; and what came in another way is dropped.
    transfers.clear()
    discography.record_path(db).unlink()
    shared.clear()
    discography.download([{"id": one, "title": "Showbiz", "kind": "Albums"}], site.library, db, [source])
    assert discography.retry([one], site.library, db, [source]) == 1 and one in discography.read_looking(db)
    shared[:] = ["Sunburn"]
    assert discography.retry([one], site.library, db, [source]) == 0 and discography.read_looking(db) == {}
    discography.keep_looking(db, song, {"title": "Fillip", "artist": "Muse", "album": "Showbiz"})
    (site.outputs / "missing.csv").unlink()
    a_day_later()
    assert repair() == [] and discography.read_looking(db) == {}


# ---- Smart playlists

def test_smart_playlists(tmp_path, capsys):
    from beets.library import Library

    from groovedex import playlist
    root, db = tmp_path / "lib", tmp_path / "beets-x.db"
    library = Library(str(db), directory=str(root))
    now = time.time()
    for album, artist, added, bits, genres in (("Old", "Zu", now - 90 * 86400, 24, ["Rock", "Drum/Bass"]), ("New", "Muse", now - 86400, 16, ["Rock"]), ("Newer", "Air", now - 60, 24, ["rock", ""])):
        items = [library_item(root, f"{artist}/{album}/{track}.flac", album=album, albumartist=artist, track=track, disc=1, length=60, bitdepth=bits, added=added, genres=genres) for track in (2, 1)]
        library.add_album(items)
        for item in items:
            item.added = added
            item.store()
    (root / "24-bit.m3u8").write_text("#EXTM3U\nmine\n")

    def songs(name):
        return [line for line in (root / f"{name}.m3u8").read_text().splitlines() if not line.startswith("#")]
    playlist.refresh(root, db)
    assert [path.name for path in root.glob("*.m3u8")] == ["24-bit.m3u8"]  # Not before the person asks for them.
    assert playlist.smart(root, db, dry_run=True) == 0 and len(list(root.glob("*.m3u8"))) == 1
    playlist.smart(root, db)
    assert songs(playlist.LATEST) == ["Air/Newer/1.flac", "Air/Newer/2.flac", "Muse/New/1.flac", "Muse/New/2.flac"]
    assert songs("Genre - rock") == ["Air/Newer/1.flac", "Air/Newer/2.flac", "Muse/New/1.flac", "Muse/New/2.flac", "Zu/Old/1.flac", "Zu/Old/2.flac"]  # `Rock` is the same file on a phone.
    assert songs("Genre - Drum-Bass") == ["Zu/Old/1.flac", "Zu/Old/2.flac"] and songs("24-bit") == ["mine"] and "playlist of yours" in capsys.readouterr().out
    (root / "24-bit.m3u8").unlink()
    for item in library.items("album:Old"):
        item.remove()
    for item in library.items():
        item.added = now - 60 * 86400
        item.store()
    playlist.refresh(root, db)
    assert {path.stem for path in root.glob("*.m3u8")} == {"24-bit", "Genre - rock", playlist.LATEST} and songs(playlist.LATEST) == []
    assert playlist.is_smart(root / "24-bit.m3u8") and capsys.readouterr().out == ""
    shutil.copy(root / "Genre - rock.m3u8", root / "Road trip.m3u8")  # The person keeps one, under another name.
    playlist.refresh(root, db)
    assert (root / "Road trip.m3u8").exists() and not playlist.is_smart(root / "Road trip.m3u8")
    csv_path = tmp_path / "24-bit.csv"
    csv_path.write_text('"Track Name","Artist Name(s)","Album Name"\n"1.flac","Muse","New"\n')
    with pytest.raises(ValueError, match="smart playlist"):
        playlist.run(csv_path, root, db, None, None, assume_yes=True)
    for path in filter(playlist.is_smart, list(root.glob("*.m3u8"))):
        path.unlink()
    playlist.refresh(root, db)
    assert [path.name for path in root.glob("*.m3u8")] == ["Road trip.m3u8"]  # Deleting them ends it.


def test_an_import_brings_smart_playlists_up_to_date(tmp_path, monkeypatch):
    from beets.library import Library

    from groovedex import importer, playlist
    root, db = tmp_path / "lib", tmp_path / "beets-x.db"
    library = Library(str(db), directory=str(root))
    playlist_of = root / f"{playlist.LATEST}.m3u8"
    library.add_album([library_item(root, "A/1.flac", album="A", length=60)])
    playlist.smart(root, db)
    library.add_album([library_item(root, "B/2.flac", album="B", length=60)])
    options = importer.Options(no_lyrics=True, no_check=True)
    assert importer.finish_new_tracks(options, root, db, root, root, 0.0, interrupted=False, failed=False) == 0
    assert "B/2.flac" in playlist_of.read_text()
