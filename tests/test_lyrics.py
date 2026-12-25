"""Lyrics: accuracy always wins, then the timing. No test uses the network."""

import json

import pytest
from test_groovedex import noise

from groovedex import lyrics
from groovedex.lyrics import providers, tags
from groovedex.lyrics.proof import INSTRUMENTAL, Found, Song, best, level, names_song, same_text

SONG = Song("Psycho", "Muse", "Drones", 60)
LINES = ["Love it will get you nowhere", "You are on your own", "Lost in the wild tonight", "So come to me my friend now",
         "And I will show you the way"]
OTHER = ["Never gonna give you up", "Never gonna let you down", "Never gonna run around and", "Desert you my old darling",
         "Never gonna make you cry today"]


def plain(lines=LINES):
    return "\n".join(lines)


def timed(lines=LINES, words=False, shift=0, step=10):
    out = []
    for number, line in enumerate(lines):
        at = f"00:{shift + number * step:02d}"
        out.append(f"[{at}.00]" + (" ".join(f"<{at}.{n:02d}>{word}" for n, word in enumerate(line.split())) if words else line))
    return "\n".join(out)


def word(lines=LINES, **options):
    return timed(lines, words=True, **options)


def found(origin, text, exact=False):
    return Found(origin, origin, text, exact)


def test_levels_and_same_text():
    assert [level(text) for text in (word(), timed(), plain(), " ")] == [3, 2, 1, 0]
    assert same_text(word(), plain()) and not same_text(plain(), plain(OTHER))
    assert same_text(plain(), "[Verse 1]\n" + plain()) and not same_text(plain(LINES[:2]), plain())
    assert same_text("La la la", "la, la la") and not same_text("La la la", "Na na")  # Too short for pieces.
    assert same_text(INSTRUMENTAL, INSTRUMENTAL) and not same_text(INSTRUMENTAL, plain()) and not same_text("", plain())


def test_two_sources_must_agree():
    assert best(SONG, [found("a", word())]) is None  # Alone, and it does not say for what song.
    assert best(SONG, [found("a", word()), found("a", plain(), True)]).lyrics == plain()  # Two servers, one origin.
    assert best(SONG, [found("a", word()), found("b", word(OTHER))]) is None
    assert best(SONG, [found("a", word()), found("b", plain())]) is None  # Both may mean another "Psycho".
    sure = best(SONG, [found("a", word(), True), found("b", plain())])
    assert sure.origin == "a" and level(sure.lyrics) == 3
    # Two against one, and two against two.
    assert best(SONG, [found("c", word(OTHER)), found("a", word(), True), found("b", plain())]).origin == "a"
    assert best(SONG, [found("c", word(OTHER)), found("d", plain(OTHER)), found("a", word(), True), found("b", plain())]) is None


def test_the_only_source_must_name_the_song():
    assert best(SONG, [found("genius", plain(), True)]).lyrics == plain()
    assert best(SONG, [found("genius", plain(), True), found("b", plain(OTHER))]) is None
    assert best(SONG, [found("lrclib", INSTRUMENTAL, True)]).lyrics == INSTRUMENTAL
    assert best(SONG, [found("lrclib", INSTRUMENTAL, True), found("b", plain())]) is None


def test_proven_text_beats_better_but_doubtful_times():
    # The text is right, but the times may be those of the original, or of the album version.
    sure = best(SONG, [found("a", word()), found("genius", plain(), True)])
    assert level(sure.lyrics) == 1 and same_text(sure.lyrics, plain())
    assert level(best(SONG, [found("a", word()), found("b", timed(), True)]).lyrics) == 3  # The same times twice.
    sure = best(SONG, [found("a", word(shift=9)), found("b", timed(), True)])
    assert (sure.origin, level(sure.lyrics)) == ("b", 2)
    late = Song("Psycho", "Muse", "Drones", 30)  # The lyrics go on after the song has ended.
    assert level(best(late, [found("a", word(), True), found("b", plain())]).lyrics) == 1


def test_other_versions_need_a_source_that_names_them():
    for title in ("Psycho (Live at Wembley)", "Psycho (Clean)", "Psycho (Radio Edit)"):
        song = Song(title, "Muse", "", 60)
        assert best(song, [found("a", word()), found("b", timed())]) is None
        assert best(song, [found("a", word(), True), found("b", timed())]).origin == "a"


def test_censored_lyrics_only_confirm():
    masked = [LINES[0] + " f***", *LINES[1:]]
    assert best(SONG, [found("kugou", word(masked), True)]) is None
    assert best(SONG, [found("kugou", word(masked)), found("lrclib", timed(), True)]).origin == "lrclib"


def test_wrong_lyrics_in_the_file_need_two_against_them():
    wrong = found("file", plain(OTHER))
    assert best(SONG, [found("a", word(), True)], wrong) is None
    assert best(SONG, [found("a", word(), True), found("b", plain())], wrong).origin == "a"
    # Lyrics in the file confirm one source.
    assert level(best(SONG, [found("a", word(), True)], found("file", plain())).lyrics) == 3


@pytest.mark.parametrize(("title", "artist", "same"), [
    ("Psycho", "Muse", True), ("PSYCHO (2015 Remaster)", "muse", True), ("Psycho (feat. X)", "Muse feat. X", True),
    ("Psycho", "Muse & X", False), ("Psycho", "Post Malone", False), ("Psycho (Live)", "Muse", False), ("Psycho (Acoustic)", "Muse", False),
    ("Psycho (Clean)", "Muse", False), ("Psycho, Pt. 2", "Muse", False)])
def test_names_song(title, artist, same):
    assert names_song(SONG, title, artist) is same


def test_guests_are_written_in_many_ways():
    song = Song("Stan", "Eminem feat. Dido")
    for artist in ("Eminem", "Eminem, Dido", "Eminem & Dido", "Eminem ft. Dido", "Dido feat. Eminem"):
        assert names_song(song, "Stan", artist)
    assert not names_song(song, "Stan", "Dido") and names_song(Song("X", "Earth, Wind & Fire"), "X", "Earth, Wind & Fire")
    assert not names_song(Song("X", "Tyler, The Creator"), "X", "Tyler")


@pytest.fixture
def answers(monkeypatch):
    """Answers of the servers, by a part of the address."""
    known, asked = {}, []

    def http_get(url, **_):
        asked.append(url)
        return next((((json.dumps(answer) if not isinstance(answer, str) else answer).encode(), {"Content-Type": "application/json"})
                     for part, answer in known.items() if part in url), None)
    monkeypatch.setattr(providers, "http_get", http_get)
    monkeypatch.setattr(lyrics, "user_setting", lambda name: "")
    monkeypatch.setattr(lyrics.time, "sleep", lambda seconds: None)
    known["asked"] = asked
    return known


def mux(title="Psycho", artist="Muse", duration=60, lines=LINES, level="word"):
    return {"track": {"title": title, "artist": artist, "duration": duration}, "meta": {"level": level}, "lines": [
        {"text": line, "start": n * 10000, **({"words": [{"text": f"{part} ", "start": n * 10000 + i * 10} for i, part in enumerate(line.split())]}
                                             if level == "word" else {})} for n, line in enumerate(lines)]}


def lrclib(title="Psycho", artist="Muse", duration=60, lines=LINES, **more):
    return {"trackName": title, "artistName": artist, "duration": duration, "instrumental": False,
            "plainLyrics": plain(lines), "syncedLyrics": timed(lines)} | more


def test_sources_say_what_song_they_mean(answers):
    answers["sources=deezer"] = mux()
    deezer = providers.fetch_lrcmux(SONG, "deezer")
    assert deezer.exact and deezer.lyrics == word() and deezer.origin == "deezer"
    answers["sources=kugou"] = mux()  # The song that it names is the one of Deezer.
    assert not providers.fetch_lrcmux(SONG, "kugou").exact
    answers["sources=deezer"] = mux("Psycho", "Post Malone")
    assert providers.fetch_lrcmux(SONG, "deezer") is None
    answers["sources=deezer"] = mux(duration=80)
    assert not providers.fetch_lrcmux(SONG, "deezer").exact

    answers["lrclib.net"] = [lrclib("Psycho (Live)"), lrclib(artist="Post Malone", lines=OTHER), lrclib(duration=90), lrclib(duration=61)]
    one = providers.fetch_lrclib(SONG)
    assert one.exact and one.lyrics == timed()
    answers["lrclib.net"] = [lrclib(duration=90)]  # Another length: the text can still confirm.
    assert not providers.fetch_lrclib(SONG).exact
    answers["lrclib.net"] = [lrclib(instrumental=True, plainLyrics=None, syncedLyrics=None)]
    assert providers.fetch_lrclib(SONG).lyrics == INSTRUMENTAL
    answers["lrclib.net"] = []
    assert providers.fetch_lrclib(SONG) is None
    answers["lyrics.ovh"] = {"lyrics": "Paroles de la chanson Psycho par Muse\r\n" + plain().replace("\n", "\n\n")}
    assert providers.fetch_ovh(SONG).lyrics.startswith(LINES[0]) and not providers.fetch_ovh(SONG).exact


def test_paxsenix_writes_its_lyrics_in_content():
    ttml = '<tt><body><p begin="1s"><span begin="1s">Hi</span></p></body></tt>'
    assert providers.response_ttml(json.dumps({"content": ttml, "type": "TTML"}).encode(), {}) == ttml


def song_file(tmp_path, text="", title="Psycho", artist="Muse", source="Test"):
    path = tmp_path / "a.flac"
    noise(path, seconds=60, title=title, artist=artist, album="Drones")
    if text:
        tags.write_embedded_lyrics(path, text, source)
    return path


def read(path):
    from mutagen import File
    return tags.read_embedded_lyrics(File(path), path)


def test_search_stops_at_the_first_proof(answers, tmp_path):
    answers["sources=deezer"], answers["lrclib.net"] = mux(), [lrclib()]
    path = song_file(tmp_path)
    assert lyrics.upgrade_track_lyrics(path, 1, 1, False)[0] in ("word", "line", "plain")
    assert read(path) == word() and len(answers["asked"]) == 2


def test_force_never_brings_doubtful_lyrics(answers, tmp_path):
    right = song_file(tmp_path, word())
    answers["sources=deezer"] = mux(lines=OTHER)  # One source, though it names the song.
    status, log = lyrics.upgrade_track_lyrics(right, 1, 1, True)
    assert status == "kept" and read(right) == word() and "sure" in " ".join(log)
    assert lyrics.upgrade_track_lyrics(right, 1, 1, False)[0] == "kept"
    answers["lyrics.ovh"] = {"lyrics": plain(OTHER)}  # Two against the file: it was wrong.
    assert lyrics.upgrade_track_lyrics(right, 1, 1, True)[0] == "word" and read(right) == word(OTHER)


def test_better_times_never_go_for_worse_ones(answers, tmp_path):
    path = song_file(tmp_path, word())
    answers["lrclib.net"], answers["lyrics.ovh"] = [lrclib()], {"lyrics": plain()}
    assert lyrics.upgrade_track_lyrics(path, 1, 1, True)[0] == "kept" and read(path) == word()


def test_a_song_without_lyrics_stays_without_doubtful_ones(answers, tmp_path):
    path = song_file(tmp_path)
    answers["sources=kugou"] = mux(lines=OTHER)
    assert lyrics.upgrade_track_lyrics(path, 1, 1, False)[0] == "none" and not read(path)
    answers["lrclib.net"] = [lrclib(syncedLyrics=None)]  # Two different texts.
    assert lyrics.upgrade_track_lyrics(path, 1, 1, True)[0] == "none" and not read(path)
    del answers["sources=kugou"]
    assert lyrics.upgrade_track_lyrics(path, 1, 1, False)[0] == "plain" and read(path) == plain()


def test_lyrics_of_the_same_origin_do_not_confirm_themselves(answers, tmp_path):
    path = song_file(tmp_path, plain(), source="KuGou")
    answers["sources=kugou"] = mux()
    assert lyrics.upgrade_track_lyrics(path, 1, 1, False)[0] == "kept" and read(path) == plain()


def test_a_server_that_fails_is_left_alone_for_a_while(monkeypatch):
    import requests
    asked = []

    def get(url, **_):
        asked.append(url)
        raise requests.ConnectTimeout("no")
    monkeypatch.setattr(providers.requests, "get", get)
    monkeypatch.setattr(providers, "_pauses", {})
    monkeypatch.setattr(providers, "_failures", {})
    for _ in range(10):
        assert providers.http_get("https://down.example/x") is None
    assert len(asked) == providers.MAX_FAILURES


def test_credits_of_qq_are_not_sung():
    from groovedex.lyrics.formats import qrc_to_enhanced_lrc
    rows = ["CORSO (Explicit) - Tyler, The Creator", "Artist：tyler", "Songs Title：corso", "Lyrics by：Tyler Okonma", "Composed by：Tyler Okonma",
            "作词：Tyler", "Music makes me lose control", "Written in the stars"]
    qrc = "\n".join(f"[{n * 1000 + 5},900]{row}({n * 1000 + 5},900)" for n, row in enumerate(rows))
    lines = qrc_to_enhanced_lrc(f'<QrcInfos><Lyric LyricContent="{qrc}"/></QrcInfos>', "CORSO", "Tyler, The Creator").splitlines()
    assert [line.split(">")[1] for line in lines] == rows[-2:]


def test_a_server_that_is_busy_gets_the_time_it_asks_for(monkeypatch):
    answer = type("Answer", (), {"status_code": 429, "headers": {"Retry-After": "7"}, "ok": False})
    monkeypatch.setattr(providers.requests, "get", lambda *_, **__: answer)
    monkeypatch.setattr(providers, "_pauses", {})
    before = providers.time.monotonic()
    assert providers.http_get("https://busy.example/x") is None
    assert 6 < providers._pauses["busy.example"] - before < 9
