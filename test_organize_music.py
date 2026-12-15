"""Self-check for organize_music.py: run `python3 test_organize_music.py`."""

from pathlib import Path

import organize_music as om


def test_qrc_keeps_chorus_that_repeats_title():
    body = "\n".join([
        "[0,1000]Lucky You(0,500) - Deftones(500,500)",
        "[1000,1000]Lyrics by(1000,500) X(1500,500)",
        "[2000,1000]First(2000,500) line(2500,500)",
        "[3000,1000]Lucky(3000,500) You(3500,500)",
    ])
    lrc = om.qrc_to_enhanced_lrc(f'<QrcInfos><Lyric LyricContent="{body}"/></QrcInfos>', "Lucky You", "Deftones")
    lines = lrc.splitlines()
    assert len(lines) == 2, lines
    assert lines[0] == "[00:02.00]<00:02.00>First<00:02.50> line"
    assert lines[1] == "[00:03.00]<00:03.00>Lucky<00:03.50> You"


def test_ttml_word_timing():
    ttml = ('<tt xmlns="http://www.w3.org/ns/ttml"><body><div>'
            '<p begin="1.5s"><span begin="1.5s">Hello</span> <span begin="2s">world</span></p>'
            '</div></body></tt>')
    assert om.ttml_to_enhanced_lrc(ttml) == ("[00:01.50]<00:01.50>Hello <00:02.00>world", True)


def test_m4a_lyrics_are_read():
    class Audio:
        tags = {"\xa9lyr": ["[00:01.00]<00:01.00>hi"]}
    assert om.is_word_synced(om.read_embedded_lyrics(Audio(), Path("a.m4a")))


def test_config_flags():
    preview = om.make_config(Path("/d"), Path("/x.db"), preview=True)
    assert "copy: no" in preview and "move: no" in preview and "write: no" in preview
    normal = om.make_config(Path("/d"), Path("/x.db"))
    assert "copy: yes" in normal and "write: yes" in normal
    assert "incremental_skip_later: yes" in normal


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
