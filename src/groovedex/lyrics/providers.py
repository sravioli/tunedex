"""Lyrics servers. Each `fetch_` function asks one, and says whether its answer is for that very recording."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
from collections.abc import Mapping
from importlib.metadata import version

import requests
from beets import config as beets_config
from beets import logging

from beetsplug import lyrics as beets_lyrics

from .formats import format_lrc_time, qrc_to_enhanced_lrc, ttml_to_enhanced_lrc
from .proof import INSTRUMENTAL, Found, Song, names_song, same_length

# These servers are deliberately best-effort: unofficial ones can change or refuse without notice.
MAX_FAILURES = 3  # In a row: then the server is down, and each try costs seconds.
PAUSE = 60.0  # Seconds without a server that refuses us: most count the requests per minute.
_failures: dict[str, int] = {}
_pauses: dict[str, float] = {}  # Until when, by host.
LYRICS_USER_AGENT = f"groovedex/{version('groovedex')}"


BETTER_LYRICS_HOSTS = (
    # Current documented API, followed by its legacy-compatible host.
    "https://api.betterlyrics.org",
    "https://lyrics-api.boidu.dev",
)


LYRICSPLUS_SOURCES = "apple,lyricsplus,musixmatch,spotify,qq,deezer,musixmatch-word"


def _pause(host: str, seconds: float, why: str) -> None:
    if host not in _pauses:
        print(f"  Warning: {host} {why}. Songs may get fewer lyrics: run `groovedex lyrics` again later.", file=sys.stderr, flush=True)
    _pauses[host] = time.monotonic() + seconds


def http_get(url: str, *, headers: dict[str, str] | None = None, timeout: float = 7.0) -> tuple[bytes, Mapping[str, str]] | None:
    host = urllib.parse.urlsplit(url).netloc
    if time.monotonic() < _pauses.get(host, 0):  # Asking again only prolongs the limit.
        return None
    request_headers = {"User-Agent": LYRICS_USER_AGENT, "Accept": "application/json, application/xml, text/xml, text/plain, */*"}
    try:
        response = requests.get(url, headers=request_headers | (headers or {}), timeout=timeout)
    except (requests.RequestException, ValueError):
        response = None
    if response is None or response.status_code >= 500 or response.status_code == 402:  # 402: Vercel has switched it off.
        _failures[host] = _failures.get(host, 0) + 1
        if _failures[host] >= MAX_FAILURES:
            _pause(host, float("inf"), "does not work, it is left out")
        return None
    _failures[host] = 0
    if response.status_code in (403, 429):
        wait = response.headers.get("Retry-After", "")
        _pause(host, float(wait) if wait.isdigit() else PAUSE, f"answered HTTP {response.status_code} (rate limit?)")
        return None
    return (response.content, response.headers) if response.ok else None


def get_json(url: str, **options):
    response = http_get(url, **options)
    try:
        return json.loads(response[0].decode("utf-8-sig", errors="replace")) if response else None
    except json.JSONDecodeError:
        return None


def response_ttml(payload: bytes, headers: dict[str, str]) -> str | None:
    """Accept raw TTML or the common JSON wrappers used by lyric APIs."""
    text = payload.decode("utf-8-sig", errors="replace").strip()
    content_type = headers.get("Content-Type", "")
    if "json" in content_type.lower() or text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
        if isinstance(data, dict):
            candidates = [data.get("ttml"), data.get("ttmlContent"), data.get("lyrics"), data.get("content")]
            for key in ("data", "result", "payload"):
                nested = data.get(key)
                if isinstance(nested, dict):
                    candidates.extend((nested.get("ttml"), nested.get("ttmlContent"), nested.get("lyrics")))
            for candidate in candidates:
                if isinstance(candidate, str) and "<" in candidate and ("<tt" in candidate or "<body" in candidate):
                    return candidate
        return None
    if "<tt" in text or "<body" in text:
        return text
    return None


def _ttml(response, source: str, origin: str, exact: bool = False) -> Found | None:
    converted = ttml_to_enhanced_lrc(ttml) if response and (ttml := response_ttml(*response)) else None
    return Found(source, origin, converted[0], exact) if converted else None


def fetch_lrcmux(song: Song, origin: str) -> Found | None:
    """Deezer and KuGou. It looks the song up at Deezer, so only for those lyrics its names say what they are for."""
    data = get_json("https://api.lrcmux.dev/get?" + urllib.parse.urlencode({
        "artist": song.artist, "title": song.title, "duration": round(song.duration), "format": "json", "level": "word", "sources": origin}))
    track = data.get("track") if isinstance(data, dict) else None
    if not track or not names_song(song, str(track.get("title")), str(track.get("artist"))):
        return None
    lines = []
    for line in data.get("lines") or []:
        words = "".join(f"<{format_lrc_time(word['start'])}>{word['text']}" for word in line.get("words") or [])
        text = words.strip() or str(line.get("text") or "").strip()
        if text:
            lines.append(f"[{format_lrc_time(line['start'])}]{text}" if line.get("start") is not None else text)
    exact = origin == "deezer" and same_length(song, track.get("duration") or 0)
    return Found({"deezer": "Deezer", "kugou": "KuGou"}[origin], origin, "\n".join(lines), exact) if lines else None


def fetch_lrclib(song: Song) -> Found | None:
    rows = get_json("https://lrclib.net/api/search?" + urllib.parse.urlencode({"track_name": song.title, "artist_name": song.artist}))
    rows = [row for row in rows or [] if isinstance(row, dict) and names_song(song, str(row.get("trackName")), str(row.get("artistName")))
            and (row.get("instrumental") or row.get("syncedLyrics") or row.get("plainLyrics"))]
    if not rows:
        return None

    def rank(row: dict) -> tuple:
        length = row.get("duration") or 0
        return not same_length(song, length), not row.get("syncedLyrics"), abs(song.duration - length)
    row = min(rows, key=rank)
    text = INSTRUMENTAL if row.get("instrumental") else row.get("syncedLyrics") or row["plainLyrics"]
    return Found("LRCLIB", "lrclib", text.strip(), same_length(song, row.get("duration") or 0))


def lookup_apple_track_id(song: Song) -> str | None:
    """The Apple Music ID of the song, by the public iTunes Search API."""
    data = get_json("https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": f"{song.title} {song.artist}", "entity": "song", "limit": 25, "country": "us"}), timeout=6)
    rows = [row for row in (data or {}).get("results", []) if isinstance(row, dict) and row.get("trackId")
            and same_length(song, (row.get("trackTimeMillis") or 0) / 1000)
            and names_song(song, str(row.get("trackName")), str(row.get("artistName")), clean=row.get("trackExplicitness") == "cleaned")]
    return str(min(rows, key=lambda row: abs(song.duration - row["trackTimeMillis"] / 1000))["trackId"]) if rows else None


def fetch_zarz(track_id: str) -> Found | None:
    return _ttml(http_get(f"https://api.zarz.moe/apple-music/lyrics?id={urllib.parse.quote(track_id)}&v=1", timeout=6),
                 "Zarz-LRC / Apple Music", "apple", True)


def fetch_paxsenix(track_id: str) -> Found | None:
    return _ttml(http_get(f"https://lyrics.paxsenix.org/apple-music/lyrics?id={urllib.parse.quote(track_id)}&ttml=true", timeout=6),
                 "Paxsenix / Apple Music", "apple", True)


def fetch_amll(track_id: str) -> Found | None:
    """Made by people, for the recordings of Apple Music."""
    return _ttml(http_get("https://api.amll.dev/v1/lyrics/get?" + urllib.parse.urlencode({"appleMusicId": track_id}), timeout=6),
                 "AMLL", "apple", True)


def better_lyrics_headers(host: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    api_key = os.environ.get("BETTERLYRICS_API_KEY")
    # Only the documented host gets the key, not the legacy mirror.
    if api_key and host == BETTER_LYRICS_HOSTS[0]:
        headers["X-API-Key"] = api_key
    return headers


def _better_lyrics(song: Song, path: str):
    query = urllib.parse.urlencode({"s": song.title, "a": song.artist, "al": song.album, "d": max(1, round(song.duration))})
    answers = (http_get(f"{host}{path}?{query}", headers=better_lyrics_headers(host), timeout=6) for host in BETTER_LYRICS_HOSTS)
    return next((answer for answer in answers if answer), None)


def fetch_better_lyrics(song: Song) -> Found | None:
    """It does not say for which song, nor from where: its form is that of Apple Music."""
    return _ttml(_better_lyrics(song, "/getLyrics"), "Better Lyrics", "apple")


def fetch_better_lyrics_qq(song: Song) -> Found | None:
    response = _better_lyrics(song, "/qq/getLyrics")
    try:
        qrc = json.loads(response[0])["lyrics"] if response else ""
    except (ValueError, KeyError, TypeError):
        return None
    # QQ names its song on top. The same names do not make it the same recording.
    names = [match[1] for tag in ("ti", "ar") if (match := re.search(rf"\[{tag}:([^\]]*)\]", qrc or ""))]
    if len(names) == 2 and not names_song(song, *names):
        return None
    lyrics = qrc_to_enhanced_lrc(qrc, song.title, song.artist) if qrc else None
    return Found("QQ Music", "qq", lyrics) if lyrics else None


def fetch_lyricsplus(song: Song) -> Found | None:
    """Its answer does not say where the lyrics are from: they count as those of Apple Music, its first source."""
    query = {"title": song.title, "artist": song.artist, "album": song.album, "duration": f"{song.duration:.3f}", "source": LYRICSPLUS_SOURCES}
    return _ttml(http_get("https://lyricsplus.binimum.org/v1/ttml/get?" + urllib.parse.urlencode(query),
                          headers={"X-Client-Package": LYRICS_USER_AGENT}), "LyricsPlus", "apple")


def fetch_ovh(song: Song) -> Found | None:
    data = get_json("https://api.lyrics.ovh/v1/" + "/".join(urllib.parse.quote(name, safe="") for name in (song.artist, song.title)))
    text = str(data.get("lyrics") or "") if isinstance(data, dict) else ""
    lines = [line.strip() for line in re.sub(r"\AParoles de la chanson .*", "", text).splitlines()]
    text = re.sub(r"\n{2,}", "\n\n", "\n".join(lines)).strip()
    return Found("lyrics.ovh", "ovh", text) if text else None


# Genius puts "[Testo di "Song"]" (French "[Paroles de "Song"]") above lyrics in other languages.
TITLE_HEADER = re.compile(r'\A\[[^\]\n]*"[^"\n]*"[^\]\n]*\]\s*')
ONLY_A_TAG = re.compile(r"\A\[[^\]\n]+\]\Z")  # "[Strumentale]": beets knows only the English word.


def clean_genius(text: str) -> str:
    text = TITLE_HEADER.sub("", text).strip()
    return INSTRUMENTAL if ONLY_A_TAG.match(text) else text


def fetch_genius(song: Song, token: str) -> Found | None:
    """beets' own reader of Genius, but only for a page with exactly the names of the song."""
    host = "api.genius.com"
    if not token or time.monotonic() < _pauses.get(host, 0):
        return None
    settings = beets_config["lyrics"]
    settings["genius_api_key"] = token
    genius = beets_lyrics.Genius(settings, logging.getLogger("beets.lyrics"))
    try:
        for result in genius.search(song.artist, song.title):
            if names_song(song, result.title, result.artist) and (text := clean_genius(genius.scrape(genius.get_text(result.url)) or "")):
                return Found("Genius", "genius", text, True)
    except Exception as exc:  # beets raises many kinds, for a wrong token too. Without the token in the text.
        _pause(host, PAUSE, f"does not answer as it should ({type(exc).__name__}), is the token right?")
    return None


def sources(song: Song, token: str) -> list[tuple[int, str, object]]:
    """(best timing that it may have, origin, function) of each source, in the order to ask them: first those that name
    the song and answer fast. Genius last."""
    found_id: list[str | None] = []

    def apple(fetch):
        def ask():
            if not found_id:
                found_id.append(lookup_apple_track_id(song))
            return fetch(found_id[0]) if found_id[0] else None
        return ask
    return [
        (3, "deezer", lambda: fetch_lrcmux(song, "deezer")),
        (2, "lrclib", lambda: fetch_lrclib(song)),
        (3, "apple", apple(fetch_zarz)),
        (3, "apple", apple(fetch_paxsenix)),
        (3, "apple", lambda: fetch_better_lyrics(song)),
        (3, "qq", lambda: fetch_better_lyrics_qq(song)),
        (3, "kugou", lambda: fetch_lrcmux(song, "kugou")),
        (3, "apple", apple(fetch_amll)),
        (3, "apple", lambda: fetch_lyricsplus(song)),
        (1, "ovh", lambda: fetch_ovh(song)),
        (1, "genius", lambda: fetch_genius(song, token)),
    ]


# The origin of lyrics that groovedex wrote, by their LYRICS_SOURCE tag. The first three are names of older versions.
ORIGINS = {"Better Lyrics (lrc.red first)": "apple", "Better Lyrics QQ (word-timed)": "qq", "Zarz-LRC": "apple",
           "Zarz-LRC / Apple Music": "apple", "Paxsenix / Apple Music": "apple", "AMLL": "apple", "Better Lyrics": "apple",
           "LyricsPlus": "apple", "QQ Music": "qq", "Deezer": "deezer", "KuGou": "kugou", "LRCLIB": "lrclib",
           "lyrics.ovh": "ovh", "Genius": "genius"}
