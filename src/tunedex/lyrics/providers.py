"""Lyrics providers: Apple Music (via Zarz/Paxsenix), Better Lyrics, LyricsPlus, AMLL, QQ."""

from __future__ import annotations

import difflib
import json
import os
import sys
import urllib.parse
from collections.abc import Mapping

import requests

from ..text import norm_match


# Extra synchronized-lyrics providers. These are deliberately best-effort:
# unofficial endpoints can change or rate-limit clients without notice.
_refused_hosts: set[str] = set()
LYRICS_USER_AGENT = "tunedex/0.3"


LYRICSPLUS_HOSTS = (
    "https://lyricsplus.binimum.org",
    "https://lyricsplus.atomix.one",
    # Community mirrors from the upstream AmLyrics client.
    "https://lyricsplus-seven.vercel.app",
    "https://lyricsplus.prjktla.workers.dev",
    "https://lyrics-plus-backend.vercel.app",
)


BETTER_LYRICS_HOSTS = (
    # Current documented API, followed by its legacy-compatible host.
    "https://api.betterlyrics.org",
    "https://lyrics-api.boidu.dev",
)


LYRICSPLUS_SOURCES = "apple,lyricsplus,musixmatch,spotify,qq,deezer,musixmatch-word"


def http_get(url: str, *, headers: dict[str, str] | None = None, timeout: float = 7.0) -> tuple[bytes, Mapping[str, str]] | None:
    request_headers = {"User-Agent": LYRICS_USER_AGENT, "Accept": "application/json, application/xml, text/xml, text/plain, */*"}
    if headers:
        request_headers.update(headers)
    try:
        response = requests.get(url, headers=request_headers, timeout=timeout)
    except (requests.RequestException, ValueError):
        return None
    if response.status_code in (403, 429):
        host = urllib.parse.urlsplit(url).netloc
        if host not in _refused_hosts:
            _refused_hosts.add(host)
            print(f"  Warning: {host} answered HTTP {response.status_code} (rate limit?); "
                  "try a lower --lyrics-jobs.", file=sys.stderr, flush=True)
        return None
    if not response.ok:
        return None
    return response.content, response.headers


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
            candidates = [data.get("ttml"), data.get("ttmlContent"), data.get("lyrics")]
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


def lookup_apple_track_id(title: str, artist: str, album: str, duration: float) -> str | None:
    """Resolve an Apple catalogue track ID using the public iTunes Search API."""
    term = urllib.parse.urlencode({"term": f"{title} {artist}", "entity": "song", "limit": 12, "country": "us"})
    response = http_get(f"https://itunes.apple.com/search?{term}", timeout=6)
    if not response:
        return None
    try:
        data = json.loads(response[0].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    target_title = norm_match(title)
    target_artist = norm_match(artist)
    target_album = norm_match(album)
    best_id: str | None = None
    best_score = 0.0
    for row in data.get("results", []):
        if not isinstance(row, dict) or not row.get("trackId"):
            continue
        candidate_title = norm_match(str(row.get("trackName", "")))
        candidate_artist = norm_match(str(row.get("artistName", "")))
        candidate_album = norm_match(str(row.get("collectionName", "")))
        title_score = difflib.SequenceMatcher(None, target_title, candidate_title).ratio()
        artist_score = difflib.SequenceMatcher(None, target_artist, candidate_artist).ratio()
        album_score = difflib.SequenceMatcher(None, target_album, candidate_album).ratio() if target_album and candidate_album else 0.5
        candidate_duration = float(row.get("trackTimeMillis", 0) or 0) / 1000
        duration_score = 1.0 if duration <= 0 or candidate_duration <= 0 else max(0.0, 1.0 - abs(duration - candidate_duration) / 8.0)
        score = title_score * 0.55 + artist_score * 0.25 + album_score * 0.10 + duration_score * 0.10
        if title_score >= 0.88 and artist_score >= 0.72 and score > best_score:
            best_score = score
            best_id = str(row["trackId"])
    return best_id


def fetch_paxsenix(track_id: str) -> str | None:
    """Apple Music TTML through the Paxsenix proxy (best-effort fallback)."""
    url = f"https://lyrics.paxsenix.org/apple-music/lyrics?id={urllib.parse.quote(track_id)}&ttml=true"
    response = http_get(url, timeout=6)
    return response_ttml(*response) if response else None


def fetch_zarz(track_id: str) -> str | None:
    """Fetch Apple Music TTML from Zarz-LRC."""
    url = f"https://api.zarz.moe/apple-music/lyrics?id={urllib.parse.quote(track_id)}&v=1"
    response = http_get(url, timeout=6)
    if not response:
        return None
    payload = response_ttml(*response)
    if payload:
        return payload
    try:
        data = json.loads(response[0].decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict):
        candidate = data.get("ttmlContent")
        if not isinstance(candidate, str) and isinstance(data.get("data"), dict):
            candidate = data["data"].get("ttmlContent")
        if isinstance(candidate, str) and "<tt" in candidate:
            return candidate
    return None


def better_lyrics_headers(host: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    api_key = os.environ.get("BETTERLYRICS_API_KEY")
    # Only the documented host gets the key, not the legacy mirror.
    if api_key and host == BETTER_LYRICS_HOSTS[0]:
        headers["X-API-Key"] = api_key
    return headers


def fetch_better_lyrics(title: str, artist: str, album: str, duration: float) -> str | None:
    """Fetch syllable-timed TTML; API checks lrc.red by ISRC before upstream."""
    params = urllib.parse.urlencode({"s": title, "a": artist, "al": album, "d": str(max(1, int(round(duration))))})
    for host in BETTER_LYRICS_HOSTS:
        response = http_get(f"{host}/getLyrics?{params}", headers=better_lyrics_headers(host), timeout=6)
        if not response:
            continue
        payload = response_ttml(*response)
        if payload:
            return payload
    return None


def fetch_better_lyrics_qq(title: str, artist: str, album: str, duration: float) -> str | None:
    """Fetch QQ's QRC response, which contains per-word start/duration cues."""
    params = urllib.parse.urlencode({"s": title, "a": artist, "al": album, "d": str(max(1, int(round(duration))) )})
    for host in BETTER_LYRICS_HOSTS:
        response = http_get(f"{host}/qq/getLyrics?{params}", headers=better_lyrics_headers(host), timeout=6)
        if not response:
            continue
        try:
            data = json.loads(response[0].decode("utf-8-sig", errors="replace"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            qrc = data.get("lyrics")
            if isinstance(qrc, str) and "QrcInfos" in qrc:
                return qrc
    return None


def fetch_lyricsplus(title: str, artist: str, album: str, duration: float, isrc: str) -> str | None:
    """Query LyricsPlus' synced TTML endpoint and rotate its public mirrors."""
    query = {
        "title": title,
        "artist": artist,
        "album": album,
        "duration": f"{duration:.3f}" if duration else "",
        "source": LYRICSPLUS_SOURCES,
    }
    if isrc:
        query["isrc"] = isrc
    params = urllib.parse.urlencode({k: v for k, v in query.items() if v})
    headers = {"X-Client-Package": "tunedex/0.3"}
    for host in LYRICSPLUS_HOSTS:
        response = http_get(f"{host}/v1/ttml/get?{params}", headers=headers, timeout=7)
        if response:
            payload = response_ttml(*response)
            if payload:
                return payload
    return None


def fetch_amll(apple_track_id: str) -> str | None:
    if not apple_track_id:
        return None
    url = "https://api.amll.dev/v1/lyrics/get?" + urllib.parse.urlencode({"appleMusicId": apple_track_id})
    response = http_get(url, timeout=6)
    if not response:
        return None
    payload = response_ttml(*response)
    if payload:
        return payload
    try:
        data = json.loads(response[0].decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict):
        nested = data.get("data")
        candidate = nested.get("lyrics") if isinstance(nested, dict) else None
        if isinstance(candidate, str) and "<tt" in candidate:
            return candidate
    return None

