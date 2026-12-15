#!/usr/bin/env python3
"""tunedex: import an artist/album music tree into a clean beets-managed library.

Expected input layout:
    source/
      Artist/
        Album/
          Disc 1/        # optional
          Disc 2/        # optional
          track.flac

SOURCE may also be one artist folder or one album folder (a finished torrent).

The script copies (does not move) audio into the destination, asks beets to
match album metadata against MusicBrainz, writes tags, and fetches synced lyrics
through LRCLIB/LRCMUX plus best-effort Apple Music, Better Lyrics/lrc.red,
LyricsPlus and community TTML/QQ providers.

In --dry-run mode, albums are matched in place into a temporary database
(nothing is copied or written), and `beet move --pretend` prints the exact
output paths. The source and requested destination are not modified.
"""

from __future__ import annotations

import argparse
import difflib
import fcntl
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from pathlib import Path

AUDIO_EXTENSIONS = {
    ".flac", ".mp3", ".m4a", ".m4b", ".mp4", ".ogg", ".opus",
    ".oga", ".wav", ".aif", ".aiff", ".ape", ".wv", ".wma",
}


def has_audio(directory: Path) -> bool:
    return any(
        item.is_file() and item.suffix.lower() in AUDIO_EXTENSIONS
        for item in directory.rglob("*")
    )


# "CD1", "Disc 2", "Disk 3 - Bonus": the folders of one multi-disc album.
DISC_FOLDER = re.compile(r"(cd|dis[ck])\s*\d+", re.IGNORECASE)


def audio_subdirs(directory: Path) -> list[Path]:
    return [child for child in sorted(directory.iterdir()) if child.is_dir() and has_audio(child)]


def is_multi_disc(subdirs: list[Path]) -> bool:
    return bool(subdirs) and all(DISC_FOLDER.match(child.name) for child in subdirs)


def album_directories(source: Path) -> list[Path]:
    """Return source/artist/album directories, including multi-disc albums.

    SOURCE may also be one artist (source/album) or one album, such as a
    finished torrent folder.
    """
    top = audio_subdirs(source)
    if (not top and has_audio(source)) or is_multi_disc(top):
        return [source]
    found: list[Path] = []

    for artist_dir in top:
        albums = audio_subdirs(artist_dir)

        if is_multi_disc(albums):
            found.append(artist_dir)
        elif albums:
            found.extend(albums)
            loose = [p.name for p in artist_dir.iterdir()
                     if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS]
            if loose:
                print(f"Warning: skipping {len(loose)} loose track(s) in {artist_dir} "
                      "(move them into an album folder to import them).", file=sys.stderr)
        else:
            # An artist folder containing tracks directly, or an album in a discography folder.
            found.append(artist_dir)

    return found


# Files that a download client is still writing (qBittorrent: "Append .!qB extension
# to incomplete files"). shortcut: a client that writes under the final name can't be detected.
INCOMPLETE_SUFFIXES = {".!qb", ".part", ".crdownload"}


def still_downloading(directory: Path) -> bool:
    return any(path.suffix.lower() in INCOMPLETE_SUFFIXES for path in directory.rglob("*"))


def skipped_albums(log_text: str) -> list[Path]:
    """Album folders that beets skipped ("skip" lines of the import log) and that still exist."""
    albums: dict[Path, None] = {}
    for line in log_text.splitlines():
        status, _, paths = line.partition(" ")
        if status == "skip" and paths:
            # A multi-disc album is logged as its disc folders: retry their album folder.
            album = Path(os.path.commonpath(paths.split("; ")))
            if album.is_dir():
                albums[album] = None
    return list(albums)


def make_config(
    destination: Path, library_db: Path, *, preview: bool = False, lyrics: bool = True,
    force: bool = False, move: bool = False, auto: bool = False, fingerprint: bool = False,
) -> str:
    """Build a beets config; preview keeps only the plugins needed for matching.

    Without force every step keeps work already done, so a re-run changes nothing.
    """
    yaml_force = "yes" if force else "no"
    # musicbrainz is a plugin in beets 2.x: without it there is no metadata source.
    # chroma (AcoustID) is opt-in: it costs a few seconds and extra lookups per album.
    # title_retry: a very bad match is searched again without "(Remastered 2021)" etc.
    plugin_names = ["musicbrainz", *(["chroma"] if fingerprint else []), "title_retry", "inline", "zero"]
    # Without --force, a duplicate album replaces only the tracks it has in better
    # quality (beetsplug/quality_upgrade.py); --force replaces the whole album.
    if not force and not preview:
        plugin_names.append("quality_upgrade")
    if not preview:
        plugin_names += [
            # scrub drops every tag beets does not manage (e.g. copyright: PMEDIA),
            # keeping embedded art, before beets writes its own tags.
            "scrub", "replaygain", *(["lyrics"] if lyrics else []), "fetchart", "embedart",
        ]
    plugin_yaml = "\n".join(f"  - {name}" for name in plugin_names)

    optional_plugins = ""
    if not preview:
        optional_plugins = '''
# First pass: LRCLIB plus LRCMUX. LRCMUX currently aggregates Deezer,
# KuGou and YouTube Music. The post-import pass tries higher-resolution
# Apple/TTML sources before accepting this line-synced fallback.
lyrics:
  auto: yes
  force: {yaml_force}
  keep_synced: yes
  synced: yes
  sources: [lrclib, lrcmux]
  lrcmux:
    sources: [deezer, kugou, ytmusic]

# Fetch full-size artwork (Cover Art Archive/iTunes originals, not thumbnails).
# minwidth rejects the small covers bundled with downloads; maxwidth caps huge scans.
fetchart:
  auto: yes
  high_resolution: yes
  minwidth: 1000
  maxwidth: 3000
  enforce_ratio: 1%
  # A FLAC picture block holds at most 16 MB: a large PNG scan can't be embedded.
  # JPEG and a size cap (resized with ImageMagick) keep every cover embeddable.
  cover_format: JPEG
  max_filesize: 8000000
# Replace the bundled low-res embedded cover; kept as-is if nothing better was found.
embedart:
  auto: yes
  ifempty: no

# ReplayGain 2.0 track and album gain, computed locally with ffmpeg, all tracks in
# parallel. Sample peak: true peak resamples 4x and is ~2.5x slower at 96 kHz.
replaygain:
  auto: yes
  backend: ffmpeg
  parallel_on_import: yes
  peak: sample
  overwrite: {yaml_force}
'''.format(yaml_force=yaml_force)

    destination_yaml = json.dumps(str(destination))
    plugin_dir_yaml = json.dumps(str(Path(__file__).resolve().parent / "beetsplug"))
    # Lower-quality tracks replaced by an upgrade; delete them yourself when sure.
    replaced_dir_yaml = json.dumps(str(library_db.with_suffix(".replaced")))
    library_yaml = json.dumps(str(library_db))
    # Per-library state file: the global one would let dry runs mark albums as imported.
    statefile_yaml = json.dumps(str(library_db.with_suffix(".state.pickle")))
    # Idempotent default: skip albums already imported (quality_upgrade switches
    # this to a per-track upgrade once it is loaded); --force replaces them.
    duplicate_action = "remove" if force else "skip"
    incremental = "no" if force else "yes"
    # Preview imports in place and writes nothing; `beet move -p` then shows the paths.
    # Copies are reflinks (copy-on-write clones) where the filesystem allows it
    # (btrfs, XFS): no extra space, and the source (e.g. a seeding torrent) is
    # untouched by tag writes. Elsewhere beets falls back to a normal copy.
    move_files = "yes" if move and not preview else "no"
    reflink = "auto" if not preview and not move else "no"
    return f'''directory: {destination_yaml}
library: {library_yaml}
statefile: {statefile_yaml}

pluginpath: [{plugin_dir_yaml}]
plugins:
{plugin_yaml}

quality_upgrade:
  replaced_dir: {replaced_dir_yaml}

import:
  autotag: yes
  copy: no
  move: {move_files}
  reflink: {reflink}
  write: {"no" if preview else "yes"}
  # Drop source tags (e.g. a release group's PMEDIA label/comments) before
  # applying the MusicBrainz match, so stale fields can't survive.
  from_scratch: yes
  duplicate_action: {duplicate_action}
  incremental: {incremental}
  # Skipped albums (e.g. uncertain --auto matches) are not recorded as done,
  # so the next run offers them again.
  incremental_skip_later: yes
  resume: yes
  # --auto: apply only strong matches without asking; skip uncertain albums
  # (they stay in the source, so a later interactive re-run can handle them).
  quiet: {"yes" if auto else "no"}
  quiet_fallback: skip
  timid: {"no" if auto else "yes"}

# Search by year and by the folder's track count, so a 14-track deluxe folder
# ranks the 14-track edition first. Not label/country/catalognum/media:
# downloaded files often carry junk there (label: PMEDIA), which misleads the search.
musicbrainz:
  extra_tags: [year, tracks]
  # Albums have many same-titled editions; beets scores every candidate and the
  # track-count penalty picks the closest. Each costs ~1 s (MusicBrainz 1 req/s).
  search_limit: 10
  # Genres come from MusicBrainz: Last.fm now refuses beets' shared API key.
  genres: yes

# Digital rips: rank digital/CD releases above vinyl or cassette editions.
match:
  # --auto applies matches of 90%+ (default 96%): junk tags in downloads cost ~5-8%.
  strong_rec_thresh: {"0.10" if auto else "0.04"}
  preferred:
    media: ["Digital Media|File", CD]

# Number tracks independently on each disc (01-01, 02-01, ...).
per_disc_numbering: yes

# Use the original album year (not a reissue's), falling back to the release year.
item_fields:
  folder_year: "str(original_year or year or 'Unknown Year')"
  disc_track: 'f"{{int(disc or 1):02d}}-{{int(track or 0):02d}}"'

paths:
  default: "$albumartist/$folder_year - $album%aunique{{}}/$disc_track - $title"
  comp: "$albumartist/$folder_year - $album%aunique{{}}/$disc_track - $title"

# Also clean release-group junk on albums imported as-is (no match applied).
zero:
  fields: comments label
  comments: [pmedia]
  label: [pmedia]
  update_database: yes
{optional_plugins}
asciify_paths: no
'''


def organizer_data_dir() -> Path:
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    database_dir = data_home / "tunedex"
    database_dir.mkdir(parents=True, exist_ok=True)
    return database_dir


def organizer_library_db(destination: Path) -> Path:
    """Return a persistent, destination-specific DB isolated from normal beets."""
    destination_id = hashlib.sha256(os.fsencode(str(destination))).hexdigest()[:16]
    return organizer_data_dir() / f"beets-{destination_id}.db"


def paths_overlap(source: Path, destination: Path) -> bool:
    return (
        source == destination
        or source in destination.parents
        or destination in source.parents
    )


def beet_import_command(beet: str, config_path: Path, album_dirs: list[Path],
                        log: Path | None = None) -> list[str]:
    return [
        # No --group-albums: it records files, not the folder, so incremental
        # re-runs would never recognise the album as already imported.
        beet, "-c", str(config_path), "import", *(["-l", str(log)] if log else []),
        *map(str, album_dirs),
    ]


def preview_albums(
    beet: str, album_dirs: list[Path], final_destination: Path,
    auto: bool = False, fingerprint: bool = False,
) -> int:
    """Match albums into a throwaway DB, in place, and print beets' planned paths.

    Nothing is copied or written: the import leaves files where they are and
    `beet move --pretend` only reports where they would go.
    """
    with tempfile.TemporaryDirectory(prefix="tunedex-preview-") as temp_name:
        temp_root = Path(temp_name)
        config_path = temp_root / "beets.yaml"
        config_path.write_text(
            make_config(final_destination, temp_root / "library.db", preview=True, auto=auto,
                        fingerprint=fingerprint),
            encoding="utf-8",
        )
        print("Matching releases...", flush=True)
        result = subprocess.run(beet_import_command(beet, config_path, album_dirs), check=False)
        if result.returncode != 0:
            print(f"Preview import failed (exit code {result.returncode}).", file=sys.stderr)
            return result.returncode
        print("\nProposed destination paths:", flush=True)
        # Exits non-zero with "No matching items found" when every album was skipped.
        return subprocess.run([beet, "-c", str(config_path), "move", "--pretend"], check=False).returncode



# Extra synchronized-lyrics providers. These are deliberately best-effort:
# unofficial endpoints can change or rate-limit clients without notice.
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
# Formats write_embedded_lyrics() can tag.
LYRICS_WRITABLE = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".wv", ".ape", ".m4a", ".m4b", ".mp4"}
LYRICSPLUS_SOURCES = "apple,lyricsplus,musixmatch,spotify,qq,deezer,musixmatch-word"
WORD_TIMESTAMP_RE = re.compile(r"<\d{1,2}:\d{2}(?:[.:]\d{1,3})?>")
LRC_LINE_RE = re.compile(r"^\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]")


_refused_hosts: set[str] = set()


def http_get(url: str, *, headers: dict[str, str] | None = None, timeout: float = 7.0) -> tuple[bytes, dict[str, str]] | None:
    request_headers = {"User-Agent": LYRICS_USER_AGENT, "Accept": "application/json, application/xml, text/xml, text/plain, */*"}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(), dict(response.headers.items())
    except urllib.error.HTTPError as exc:
        host = urllib.parse.urlsplit(url).netloc
        if exc.code in (403, 429) and host not in _refused_hosts:
            _refused_hosts.add(host)
            print(f"  Warning: {host} answered HTTP {exc.code} (rate limit?); "
                  "try a lower --lyrics-jobs.", file=sys.stderr, flush=True)
        return None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


def response_ttml(payload: bytes, headers: dict[str, str]) -> str | None:
    """Accept raw TTML or the common JSON wrappers used by lyric APIs."""
    text = payload.decode("utf-8-sig", errors="replace").strip()
    content_type = next((v for k, v in headers.items() if k.lower() == "content-type"), "")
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


def parse_ttml_time(value: str | None) -> int | None:
    if not value:
        return None
    value = value.strip()
    try:
        if value.endswith("ms"):
            return int(float(value[:-2]))
        if value.endswith("s"):
            return int(float(value[:-1]) * 1000)
        parts = value.split(":")
        if len(parts) == 3:
            hours, minutes, seconds = parts
            return int((float(hours) * 3600 + float(minutes) * 60 + float(seconds)) * 1000)
        if len(parts) == 2:
            minutes, seconds = parts
            return int((float(minutes) * 60 + float(seconds)) * 1000)
    except ValueError:
        return None
    return None


def format_lrc_time(milliseconds: int) -> str:
    milliseconds = max(0, milliseconds)
    minutes, remainder = divmod(milliseconds, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{minutes:02d}:{seconds:02d}.{millis // 10:02d}"


def ttml_to_enhanced_lrc(ttml: str) -> tuple[str, bool] | None:
    """Convert TTML spans into Enhanced LRC word timestamps."""
    try:
        root = ET.fromstring(ttml)
    except ET.ParseError:
        return None

    def local(node) -> str:
        return node.tag.rsplit("}", 1)[-1].lower()

    def timed_spans(node) -> list:
        return [n for n in node.iter() if n is not node and local(n) == "span" and n.attrib.get("begin")]

    def render(node, pieces: list[str], starts: list[int]) -> None:
        # Background vocals nest timed spans inside a timed span: time only the
        # innermost ones, or the words are emitted twice.
        for child in node:
            if local(child) == "span" and child.attrib.get("begin") and not timed_spans(child):
                start = parse_ttml_time(child.attrib.get("begin"))
                content = "".join(child.itertext())
                if start is not None:
                    starts.append(start)
                    pieces.append(f"<{format_lrc_time(start)}>{content}")
                else:
                    pieces.append(content)
            else:
                if child.text:
                    pieces.append(child.text)
                render(child, pieces, starts)
            if child.tail:
                pieces.append(child.tail)

    lines: list[str] = []
    has_word_timing = False
    for paragraph in (node for node in root.iter() if local(node) == "p"):
        line_start = parse_ttml_time(paragraph.attrib.get("begin"))
        pieces: list[str] = [paragraph.text or ""]
        starts: list[int] = []
        render(paragraph, pieces, starts)
        # One timed span can be a whole line; two or more means word/syllable timing.
        if len(starts) > 1:
            has_word_timing = True
        content = "".join(pieces).strip()
        if not content:
            continue
        if line_start is None and starts:
            # Some TTML documents omit paragraph timing but time every span.
            line_start = starts[0]
        lines.append(f"[{format_lrc_time(line_start)}]{content}" if line_start is not None else content)

    if not lines:
        return None
    result = "\n".join(lines).strip()
    if not re.search(r"\[\d{2}:\d{2}\.\d{2}\]", result):
        return None
    return result, has_word_timing


def norm_match(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").casefold()
    return "".join(ch for ch in value if ch.isalnum())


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


def qrc_to_enhanced_lrc(qrc: str, title: str, artist: str) -> str | None:
    """Convert QQ QRC's absolute millisecond word cues into Enhanced LRC."""
    # QQ wraps the actual QRC text in a LyricContent XML attribute. XML
    # normalizes literal newlines inside attributes to spaces, so extract the
    # raw attribute first and then decode XML entities to retain line breaks.
    raw_body = re.search(r'LyricContent="([\s\S]*?)"\s*/?>', qrc)
    if raw_body:
        body = html.unescape(raw_body.group(1))
    elif "QrcInfos" not in qrc:
        body = qrc
    else:
        return None

    lines: list[str] = []
    normalized_title = norm_match(title)
    normalized_artist = norm_match(artist)
    credit_prefixes = (
        "lyricsby", "composedby", "arrangedby", "producer:",
        "作词", "作曲", "编曲", "制作人",
    )
    line_header = re.compile(r"^\[(\d+),(\d+)\](.*)$")
    word_token = re.compile(r"\((\d+),(\d+)\)")

    for raw_line in body.splitlines():
        raw_line = raw_line.strip()
        match = line_header.match(raw_line)
        if not match:
            continue
        line_start = int(match.group(1))
        rest = match.group(3)
        parts: list[str] = []
        cursor = 0
        word_count = 0
        for token in word_token.finditer(rest):
            word = rest[cursor:token.start()]
            word_start = int(token.group(1))
            if word:
                parts.append(f"<{format_lrc_time(word_start)}>{word}")
                word_count += 1
            cursor = token.end()
        tail = rest[cursor:]
        if tail:
            parts.append(tail)
        text_only = "".join(re.sub(r"<\d{2}:\d{2}\.\d{2}>", "", part) for part in parts).strip()
        normalized_line = norm_match(text_only)
        if not text_only or not parts:
            continue
        # Only before the first sung line: choruses often repeat the title.
        if not lines:
            if normalized_line in {normalized_title, normalized_artist}:
                continue
            if normalized_title and normalized_artist and normalized_line.startswith(normalized_title + normalized_artist):
                continue
            folded = text_only.casefold().replace(" ", "")
            if any(folded.startswith(prefix) for prefix in credit_prefixes):
                continue
        if word_count == 0:
            continue
        line = f"[{format_lrc_time(line_start)}]{''.join(parts)}"
        lines.append(line)

    return "\n".join(lines) if lines else None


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


def get_easy_tag(tags, *names: str) -> str:
    for name in names:
        value = tags.get(name)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ""
        if value:
            return str(value).strip()
    return ""


def read_embedded_lyrics(audio, path: Path) -> str:
    tags = getattr(audio, "tags", None)
    if not tags:
        return ""
    if path.suffix.lower() == ".mp3":
        try:
            synced_frames = tags.getall("SYLT")
            unsynced_frames = tags.getall("USLT")
            plain_text = str(unsynced_frames[0].text or "") if unsynced_frames else ""
            if synced_frames:
                if not plain_text:
                    # No plain-text companion; don't risk replacing a
                    # synchronized frame whose granularity we cannot inspect.
                    return "[<00:00.00>SYNCED-LYRICS-FRAME]"
                segments = getattr(synced_frames[0], "text", []) or []
                segment_count = len(segments)
                lyric_word_count = len(re.findall(r"\S+", plain_text))
                # Beets writes one SYLT entry per timed lyric segment. A
                # line-synced file has roughly one segment per line; a
                # word-synced file has many more, usually near the word count.
                if segment_count >= 5 and lyric_word_count and lyric_word_count / segment_count <= 2.0:
                    return "[<00:00.00>WORD-SYNCED-SYLT]"
            if plain_text:
                return plain_text
        except AttributeError:
            pass
    for key in ("LYRICS", "lyrics", "UNSYNCEDLYRICS", "\xa9lyr"):
        try:
            value = tags.get(key)
        except AttributeError:
            value = None
        if value:
            if isinstance(value, (list, tuple)):
                return str(value[0])
            return str(value)
    return ""


def is_word_synced(lyrics: str) -> bool:
    return bool(WORD_TIMESTAMP_RE.search(lyrics or ""))


def lrc_timestamp_to_ms(line: str) -> int | None:
    match = LRC_LINE_RE.match(line)
    if not match:
        return None
    minutes, seconds, fraction = match.groups()
    millis = int((fraction or "0").ljust(3, "0")[:3])
    return (int(minutes) * 60 + int(seconds)) * 1000 + millis


def write_embedded_lyrics(path: Path, lyrics: str, provider: str) -> bool:
    """Write enhanced LRC into the file's native lyric tag/frame."""
    try:
        from mutagen import File as MutagenFile
        from mutagen.id3 import SYLT, TXXX, USLT
    except ImportError:
        print("  mutagen is unavailable in the beets environment; skipping provider lyrics.", file=sys.stderr)
        return False

    suffix = path.suffix.lower()
    try:
        audio = MutagenFile(path, easy=False)
        if audio is None:
            return False

        if suffix == ".mp3":
            if audio.tags is None:
                audio.add_tags()
            audio.tags.delall("USLT")
            audio.tags.delall("SYLT")
            audio.tags.delall("TXXX:LYRICS_SOURCE")
            audio.tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
            timed_lines = []
            word_tag = re.compile(r"<([0-9]{1,2}):([0-9]{2})(?:\.([0-9]{1,3}))?>")
            for line in lyrics.splitlines():
                body = LRC_LINE_RE.sub("", line, count=1).strip()
                matches = list(word_tag.finditer(body))
                if matches:
                    # ID3 SYLT supports a timestamp for each text segment;
                    # retain word-level timing instead of collapsing it to
                    # one timestamp for the complete lyric line.
                    for word_index, match in enumerate(matches):
                        end = matches[word_index + 1].start() if word_index + 1 < len(matches) else len(body)
                        text_segment = body[match.end():end]
                        if not text_segment:
                            continue
                        fraction = (match.group(3) or "0").ljust(3, "0")[:3]
                        timestamp = (int(match.group(1)) * 60 + int(match.group(2))) * 1000 + int(fraction)
                        timed_lines.append((text_segment, timestamp))
                else:
                    timestamp = lrc_timestamp_to_ms(line)
                    if timestamp is not None:
                        clean = body.strip()
                        if clean:
                            timed_lines.append((clean, timestamp))
            if timed_lines:
                audio.tags.add(SYLT(encoding=3, lang="eng", format=2, type=1, desc="", text=timed_lines))
            audio.tags.add(TXXX(encoding=3, desc="LYRICS_SOURCE", text=provider))
        elif suffix in {".flac", ".ogg", ".oga", ".opus", ".wv", ".ape"}:
            if audio.tags is None:
                audio.add_tags()
            audio["LYRICS"] = [lyrics]
            audio["LYRICS_SOURCE"] = [provider]
        elif suffix in {".m4a", ".m4b", ".mp4"}:
            audio["\xa9lyr"] = [lyrics]
            audio["----:com.apple.iTunes:LYRICS_SOURCE"] = [provider.encode("utf-8")]
        else:
            return False
        audio.save()
        return True
    except Exception as exc:
        print(f"  Could not write lyrics to {path.name}: {exc}", file=sys.stderr)
        return False


def beets_python_interpreter(beet: str) -> str | None:
    """Find the Python interpreter in uv's isolated beets environment."""
    executable = Path(beet).resolve()
    candidate = executable.parent / "python"
    if candidate.is_file():
        return str(candidate)
    if executable.is_file():
        try:
            first_line = executable.open("r", encoding="utf-8", errors="ignore").readline().strip()
            if first_line.startswith("#!"):
                shebang = first_line[2:].split()[0]
                if Path(shebang).is_file():
                    return shebang
        except OSError:
            pass
    return None


def upgrade_track_lyrics(path: Path, index: int, total: int, force: bool) -> tuple[str, list[str]]:
    """Try to upgrade one track; return (upgraded|kept|miss, log lines)."""
    from mutagen import File as MutagenFile

    log: list[str] = []
    looked_up = False
    try:
        easy_audio = MutagenFile(path, easy=True)
        if easy_audio is None:
            return "miss", log
        tags = easy_audio.tags or {}
        title = get_easy_tag(tags, "title") or path.stem
        artist = get_easy_tag(tags, "artist", "albumartist", "album artist")
        album = get_easy_tag(tags, "album")
        isrc = get_easy_tag(tags, "isrc")
        duration = float(getattr(getattr(easy_audio, "info", None), "length", 0) or 0)
        raw_audio = MutagenFile(path, easy=False)
        current = read_embedded_lyrics(raw_audio, path) if raw_audio else ""
        if is_word_synced(current) and not force:
            return "kept", log
        looked_up = True

        log.append(f"  [{index}/{total}] {artist} — {title}")
        apple_id = lookup_apple_track_id(title, artist, album, duration)
        # Providers are lazy and queried in priority order; stop at the
        # first usable word/syllable-timed result instead of hammering every API.
        provider_calls = []
        # Prioritize the dedicated Apple Music TTML mirrors, then the
        # Better Lyrics cache (which checks lrc.red by ISRC), then QQ,
        # LyricsPlus and the smaller AMLL community catalogue.
        if apple_id:
            provider_calls.append(("Zarz-LRC / Apple Music", "ttml", lambda: fetch_zarz(apple_id)))
            provider_calls.append(("Paxsenix / Apple Music", "ttml", lambda: fetch_paxsenix(apple_id)))
        provider_calls.append(("Better Lyrics (lrc.red first)", "ttml", lambda: fetch_better_lyrics(title, artist, album, duration)))
        provider_calls.append(("Better Lyrics QQ (word-timed)", "qrc", lambda: fetch_better_lyrics_qq(title, artist, album, duration)))
        provider_calls.append(("LyricsPlus", "ttml", lambda: fetch_lyricsplus(title, artist, album, duration, isrc)))
        if apple_id:
            provider_calls.append(("AMLL", "ttml", lambda: fetch_amll(apple_id)))

        for provider, format_name, fetch in provider_calls:
            payload = fetch()
            if not payload:
                continue
            if format_name == "qrc":
                lrc = qrc_to_enhanced_lrc(payload, title, artist)
                word_timed = bool(lrc)
            else:
                converted = ttml_to_enhanced_lrc(payload)
                if not converted:
                    continue
                lrc, word_timed = converted
            if not word_timed or not lrc:
                continue
            if write_embedded_lyrics(path, lrc, provider):
                log.append(f"      upgraded with {provider} (word/syllable timing)")
                return "upgraded", log
        if current:
            log.append("      kept existing embedded lyrics (no higher-resolution match)")
        else:
            log.append("      no additional word-synced match; LRCLIB/LRCMUX results remain if found")
        return "miss", log
    except Exception as exc:
        log.append(f"      lyrics lookup failed for {path.name}: {exc}")
        return "miss", log
    finally:
        # Keep polite spacing between lookups made by the same worker.
        if looked_up:
            time.sleep(0.25)


def lyrics_worker(track_paths: list[Path], jobs: int, force: bool) -> int:
    """Fill line-synced lyrics with word/syllable-timed TTML where available."""
    try:
        import mutagen  # noqa: F401
    except ImportError:
        print("Cannot import mutagen. Install beets with uv: uv tool install 'beets[lyrics,reflink]'.", file=sys.stderr)
        return 2
    from concurrent.futures import ThreadPoolExecutor, as_completed

    tracks = sorted(
        path for path in track_paths
        if path.is_file() and path.suffix.lower() in LYRICS_WRITABLE
    )
    print(f"Checking {len(tracks)} newly imported track(s) for higher-resolution synced lyrics "
          f"({jobs} in parallel).")
    counts = {"upgraded": 0, "kept": 0, "miss": 0}
    # Each task writes only its own file, so threads never touch the same tags.
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [
            pool.submit(upgrade_track_lyrics, path, index, len(tracks), force)
            for index, path in enumerate(tracks, start=1)
        ]
        for future in as_completed(futures):
            status, log = future.result()
            counts[status] += 1
            if log:
                print("\n".join(log), flush=True)

    print(f"Lyrics pass complete: upgraded {counts['upgraded']}; already word-synced {counts['kept']}; "
          f"no upgrade {counts['miss']}.")
    return 0


def run_extra_lyrics_worker(beet: str, track_paths: list[Path], jobs: int, force: bool) -> int:
    python = beets_python_interpreter(beet)
    if not python:
        print("Could not locate Python inside the uv beets environment; skipping extra lyrics providers.", file=sys.stderr)
        return 2
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".txt", prefix="tunedex-tracks-", delete=False) as manifest:
        manifest_path = Path(manifest.name)
        for path in track_paths:
            manifest.write(str(path.resolve()) + "\n")
    try:
        return subprocess.run(
            [python, str(Path(__file__).resolve()), "--lyrics-worker", str(manifest_path), str(jobs), str(int(force))],
            check=False,
        ).returncode
    finally:
        manifest_path.unlink(missing_ok=True)


def write_config(destination: Path, library_db: Path, **options) -> Path:
    """Write the library's config next to its DB; it stays for later `beet` use.

    Only defaults belong here: a run's --force/--move/--auto must not leak into
    later manual `beet import` runs, so main() puts those in a temporary config.
    """
    config_path = library_db.with_suffix(".yaml")
    config_path.write_text(make_config(destination, library_db, **options), encoding="utf-8")
    return config_path


def lyrics_pass(beet: str, config_path: Path, track_paths: list[Path], jobs: int, force: bool, *, sync_db: bool = True) -> None:
    """Upgrade lyrics in the files, then copy them into the beets DB so a later
    `beet write` cannot restore the older LRCLIB lyrics."""
    print("\nFetching higher-resolution synchronized lyrics from Zarz/Paxsenix Apple Music, Better Lyrics/lrc.red, QQ, LyricsPlus and AMLL...", flush=True)
    if run_extra_lyrics_worker(beet, track_paths, jobs, force) != 0:
        print("Additional lyrics pass did not complete successfully; Beets' LRCLIB/LRCMUX lyrics are retained.", file=sys.stderr)
    if not sync_db:
        return
    # update only re-reads files whose mtime changed, so this stays cheap.
    # stdout would print every changed lyric in full.
    result = subprocess.run(
        [beet, "-c", str(config_path), "update", "-M", "-F", "lyrics"],
        check=False, stdout=subprocess.DEVNULL,
    )
    if result.returncode != 0:
        print("Could not sync upgraded lyrics into the beets database.", file=sys.stderr)


def audio_files(directory: Path) -> set[Path]:
    return {
        path.resolve() for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS
    }


# Raw tag names per format (Vorbis, ID3, MP4), casefolded.
BASIC_TAGS = {
    "title": {"title", "tit2", "\xa9nam"},
    "artist": {"artist", "tpe1", "\xa9art"},
    "album": {"album", "talb", "\xa9alb"},
    "track number": {"tracknumber", "trck", "trkn"},
}
PICTURE_KEYS = ("apic", "covr", "metadata_block_picture")
MIN_COVER_PX = 1000  # Same floor fetchart uses on import.


def image_size(data: bytes) -> tuple[int, int] | None:
    """Width and height of PNG or JPEG bytes, read from the header."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:2] != b"\xff\xd8":
        return None
    index = 2
    while index + 9 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        # SOF0-SOF15 carry the size; C4 (DHT), C8 (JPG) and CC (DAC) are not frames.
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[index + 7:index + 9], "big"), int.from_bytes(data[index + 5:index + 7], "big")
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        index += 2 + int.from_bytes(data[index + 2:index + 4], "big")
    return None


def embedded_cover(audio) -> bytes | None:
    pictures = getattr(audio, "pictures", None)
    if pictures:
        return pictures[0].data
    tags = getattr(audio, "tags", None) or {}
    for key in tags.keys():
        folded = str(key).casefold()
        if folded.startswith("apic"):
            return tags[key].data
        if folded == "covr" and tags[key]:
            return bytes(tags[key][0])
        if folded == "metadata_block_picture" and tags[key]:
            import base64
            from mutagen.flac import Picture
            return Picture(base64.b64decode(tags[key][0])).data
    return None


def track_report(audio, path: Path) -> dict[str, object]:
    """What one file carries: tags, ReplayGain, cover, lyrics resolution."""
    tags = getattr(audio, "tags", None) or {}
    # Tag names differ per format (Vorbis REPLAYGAIN_*, ID3 TXXX:REPLAYGAIN_*,
    # MP4 ----:com.apple.iTunes:replaygain_*, Opus R128_*); the suffix is shared.
    keys = [str(key).casefold() for key in tags.keys()]
    squashed = [key.replace(" ", "").replace("_", "") for key in keys]
    def has(*suffixes: str) -> bool:
        return any(key.endswith(suffix) for key in keys for suffix in suffixes)
    lyrics = read_embedded_lyrics(audio, path)
    if is_word_synced(lyrics):
        lyrics_kind = "word"
    elif any(LRC_LINE_RE.match(line) for line in lyrics.splitlines()):
        lyrics_kind = "line"
    else:
        lyrics_kind = "plain" if lyrics.strip() else "none"
    cover = embedded_cover(audio)
    junk = any(
        "pmedia" in str(tags[key]).casefold()
        for key in tags.keys() if not str(key).casefold().startswith(PICTURE_KEYS)
    )
    return {
        "track_gain": has("replaygain_track_gain", "r128_track_gain"),
        "album_gain": has("replaygain_album_gain", "r128_album_gain"),
        "cover": cover is not None,
        "cover_size": image_size(cover) if cover else None,
        "lyrics": lyrics_kind,
        "musicbrainz": any(key.endswith("musicbrainzalbumid") for key in squashed),
        "missing_tags": [name for name, aliases in BASIC_TAGS.items() if not aliases.intersection(keys)],
        "junk": junk,
    }


def decode_error(path: Path) -> str | None:
    """Decode the whole file; return the decoder's complaint, or None if clean."""
    if path.suffix.lower() == ".flac" and shutil.which("flac"):
        # -t checks every frame CRC, and the MD5 when the encoder stored one.
        result = subprocess.run(["flac", "-t", "-s", str(path)], capture_output=True, text=True)
        return (result.stderr.strip() or "decode failed") if result.returncode else None
    if shutil.which("ffmpeg"):
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-f", "null", "-"],
            capture_output=True, text=True,
        )
        if result.returncode or result.stderr.strip():
            return result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "decode failed"
        return None
    return None


def check_worker(library: Path, tracks: list[Path] | None = None) -> int:
    """Report every track (or only `tracks`) that fails a check; return 1 on any failure."""
    try:
        from mutagen import File as MutagenFile
    except ImportError:
        print("Cannot import mutagen. Install beets with uv: uv tool install 'beets[lyrics,reflink]'.", file=sys.stderr)
        return 2
    from concurrent.futures import ThreadPoolExecutor

    tracks = sorted(tracks or audio_files(library))
    failures: dict[str, list[str]] = {name: [] for name in (
        "unreadable", "decode errors", "no track gain", "no album gain", "no cover",
        "missing tags", "PMEDIA tags left",
    )}
    warnings: dict[str, list[str]] = {name: [] for name in (
        "no MusicBrainz match (imported as-is)", f"cover under {MIN_COVER_PX} px",
        "no synced lyrics",
    )}
    lyrics_counts = {"word": 0, "line": 0, "plain": 0, "none": 0}

    if not (shutil.which("flac") or shutil.which("ffmpeg")):
        print("Neither flac nor ffmpeg found: skipping the decode check.", file=sys.stderr)
    print(f"Checking {len(tracks)} track(s), decoding each one...", flush=True)
    # Decoding is local and CPU-bound, so one job per CPU thread.
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        decode_results = pool.map(decode_error, tracks)
        for path, error in zip(tracks, decode_results):
            name = str(path.relative_to(library))
            if error:
                failures["decode errors"].append(f"{name}: {error}")
            try:
                audio = MutagenFile(path)
            except Exception:
                audio = None
            if audio is None:
                failures["unreadable"].append(name)
                continue
            report = track_report(audio, path)
            lyrics_counts[report["lyrics"]] += 1
            for problem, ok in (("no track gain", report["track_gain"]),
                                ("no album gain", report["album_gain"]),
                                ("no cover", report["cover"]),
                                ("PMEDIA tags left", not report["junk"])):
                if not ok:
                    failures[problem].append(name)
            if report["missing_tags"]:
                failures["missing tags"].append(f"{name}: {', '.join(report['missing_tags'])}")
            if not report["musicbrainz"]:
                warnings["no MusicBrainz match (imported as-is)"].append(name)
            size = report["cover_size"]
            if size and min(size) < MIN_COVER_PX:
                warnings[f"cover under {MIN_COVER_PX} px"].append(f"{name}: {size[0]}x{size[1]}")
            if report["lyrics"] in ("plain", "none"):
                warnings["no synced lyrics"].append(name)

    for title, groups in (("FAILED", failures), ("WARNING", warnings)):
        for problem, entries in groups.items():
            if entries:
                print(f"\n{title}: {problem} ({len(entries)}):")
                for entry in entries:
                    print(f"  {entry}")
    print(f"\nChecked {len(tracks)} track(s) in {library}")
    for problem, entries in (*failures.items(), *warnings.items()):
        print(f"  {problem}: {len(entries)}")
    # Missing lyrics, small covers and as-is albums are allowed, so they never fail the check.
    print(f"  lyrics: word-synced {lyrics_counts['word']}, line-synced {lyrics_counts['line']}, "
          f"unsynced {lyrics_counts['plain']}, none {lyrics_counts['none']}")
    return 1 if any(failures.values()) else 0


def incomplete_albums(rows: list[str]) -> list[str]:
    """Albums with fewer tracks than their tags expect, from `beet ls` rows
    "album_id\talbumtotal\tname\tpath"."""
    albums: dict[str, list] = {}
    for row in rows:
        album_id, total, name, _ = (row.split("\t", 3) + ["", "", "", ""])[:4]
        if album_id and total.isdigit():
            albums.setdefault(album_id, [int(total), name, 0])[2] += 1
    return sorted(f"{name}: {count} of {total} tracks"
                  for total, name, count in albums.values() if count < total)


def database_mismatches(beet: str, config_path: Path, library: Path) -> int:
    """Compare the beets DB with the folder: files it does not know, entries without
    files; also warn about albums missing tracks."""
    result = subprocess.run(
        [beet, "-c", str(config_path), "ls", "-f",
         "$album_id\t$albumtotal\t$albumartist - $album\t$path"], capture_output=True, text=True,
    )
    if result.returncode:
        print(f"\nCould not list the beets database: {result.stderr.strip()}", file=sys.stderr)
        return 1
    rows = [line for line in result.stdout.splitlines() if line.strip()]
    known = {Path(row.split("\t", 3)[-1]) for row in rows}
    incomplete = incomplete_albums(rows)
    if incomplete:
        # A partial album can be on purpose (e.g. one track kept), so this never fails the check.
        print(f"\nWARNING: albums missing tracks ({len(incomplete)}):")
        for entry in incomplete:
            print(f"  {entry}")
    on_disk = audio_files(library)
    not_in_db = sorted(on_disk - known)
    missing = sorted(path for path in known - on_disk if not path.exists())
    for title, paths in (("not in the beets database", not_in_db),
                         ("in the beets database but the file is gone", missing)):
        if paths:
            print(f"\nFAILED: {title} ({len(paths)}):")
            for path in paths:
                print(f"  {path}")
    print(f"\nDatabase: {len(known)} track(s); not in database {len(not_in_db)}; "
          f"missing files {len(missing)}; albums missing tracks {len(incomplete)}")
    return 1 if not_in_db or missing else 0


def hires_candidates(rows: list[str]) -> list[tuple[str, str, int]]:
    """Albums whose best track is under 24-bit, from `beet ls` rows "artist\talbum\tbitdepth"."""
    best: dict[tuple[str, str], int] = {}
    for row in rows:
        artist, album, bitdepth = (row.split("\t") + ["", "", ""])[:3]
        if artist or album:
            key = (artist, album)
            best[key] = max(best.get(key, 0), int(bitdepth) if bitdepth.isdigit() else 0)
    return sorted((artist, album, depth) for (artist, album), depth in best.items() if depth < 24)


def parse_album_numbers(text: str, count: int) -> list[int] | None:
    """1-based album numbers typed as "1 4 7" or "1,4,7"; None if one is not in 1..count."""
    numbers = text.replace(",", " ").split()
    if not all(number.isdigit() and 1 <= int(number) <= count for number in numbers):
        return None
    return sorted({int(number) for number in numbers})


def qobuz_search_url(artist: str, album: str) -> str:
    # shortcut: Qobuz refuses scripted requests (HTTP 403), so this only builds links to open by hand.
    return "https://www.qobuz.com/it-it/search?q=" + urllib.parse.quote_plus(f"{artist} {album}")


IMPORT_LOG_GROUPS = {
    "skip": "Skipped, no confident match (run `tunedex retry` to choose one)",
    "asis": "Imported as-is, without a MusicBrainz match",
    # beets logs "keep" even when the upgrade then took no track.
    "duplicate-keep": "Already in the library: a track replaced the old one only if better quality",
    "duplicate-skip": "Already in the library: skipped",
    "duplicate-replace": "Already in the library: replaced (--force)",
}


def import_log_summary(log_text: str, source: Path) -> list[str]:
    """Group a beets import log ("status path" lines) into readable console lines."""
    groups: dict[str, list[str]] = {}
    for line in log_text.splitlines():
        status, _, paths = line.partition(" ")
        if status in IMPORT_LOG_GROUPS and paths:
            path = Path(paths.split("; ")[0])
            groups.setdefault(status, []).append(
                str(path.relative_to(source)) if path.is_relative_to(source) else str(path)
            )
    lines = []
    for status, title in IMPORT_LOG_GROUPS.items():
        if status in groups:
            lines.append(f"\n{title} ({len(groups[status])}):")
            lines.extend(f"  {name}" for name in groups[status])
    return lines


CONFIG_PATH = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "tunedex" / "config.toml"


# "Artist - Album" lines: albums the user found only in 16-bit on Qobuz. `tunedex hires` hides them.
NO_HIRES_PATH = CONFIG_PATH.parent / "no-hires.txt"


def configured_library() -> Path | None:
    """The `library = "..."` folder from CONFIG_PATH, if set."""
    if not CONFIG_PATH.exists():
        return None
    import tomllib
    with CONFIG_PATH.open("rb") as config_file:
        library = tomllib.load(config_file).get("library")
    if library is not None and not isinstance(library, str):
        raise ValueError(f"`library` in {CONFIG_PATH} must be a string path")
    return Path(library).expanduser() if library else None


LOSSLESS_EXTENSIONS = {".flac", ".wav", ".aif", ".aiff", ".ape", ".wv"}


def track_quality(path: Path, info) -> tuple[int, int, int, int]:
    """Same ranking as beetsplug/quality_upgrade.py: lossless, bit depth, sample rate; bitrate only if lossy."""
    if path.suffix.lower() in LOSSLESS_EXTENSIONS or str(getattr(info, "codec", "")).startswith("alac"):
        return (1, getattr(info, "bits_per_sample", 0) or 0, getattr(info, "sample_rate", 0) or 0, 0)
    return (0, 0, 0, getattr(info, "bitrate", 0) or 0)


def describe_quality(quality: tuple[int, int, int, int]) -> str:
    lossless, bits, rate, bitrate = quality
    return f"{bits}-bit/{rate / 1000:g} kHz" if lossless else f"lossy {bitrate // 1000} kbps"


def diff_libraries(a: dict, b: dict, a_name: str, b_name: str) -> list[str]:
    """Compare two library indexes: {album key: {"name", "tracks": {key: title}, "quality"}}."""
    def album_line(album: dict) -> str:
        return f"  {album['name']} ({len(album['tracks'])} tracks, {describe_quality(album['quality'])})"

    sections: list[tuple[str, list[str]]] = [
        (f"Only in {a_name}", [album_line(a[k]) for k in sorted(a.keys() - b.keys())]),
        (f"Only in {b_name}", [album_line(b[k]) for k in sorted(b.keys() - a.keys())]),
    ]
    differ, better_a, better_b = [], [], []
    for key in sorted(a.keys() & b.keys()):
        album_a, album_b = a[key], b[key]
        missing = []
        for side, own, other in ((a_name, album_a, album_b), (b_name, album_b, album_a)):
            titles = [other["tracks"][t] for t in sorted(other["tracks"].keys() - own["tracks"].keys())]
            if titles:
                missing.append(f"missing in {side}: {', '.join(titles)}")
        if missing:
            differ.append(f"  {album_a['name']}: {'; '.join(missing)}")
        qualities = f"{describe_quality(album_a['quality'])} vs {describe_quality(album_b['quality'])}"
        if album_a["quality"] > album_b["quality"]:
            better_a.append(f"  {album_a['name']}: {qualities}")
        elif album_b["quality"] > album_a["quality"]:
            better_b.append(f"  {album_a['name']}: {qualities}")
    sections += [("In both, but tracks differ", differ),
                 (f"Better quality in {a_name}", better_a), (f"Better quality in {b_name}", better_b)]
    lines = []
    for title, entries in sections:
        if entries:
            lines += [f"\n{title} ({len(entries)}):", *entries]
    lines.append(f"\n{len(a)} album(s) in {a_name}, {len(b)} in {b_name}, {len(a.keys() & b.keys())} in both.")
    return lines


def library_index(root: Path) -> dict:
    """Index a folder by its tags, so it needs no beets database. Runs under the beets python."""
    from mutagen import File as MutagenFile
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from beetsplug.title_retry import strip_edition

    index: dict = {}
    for path in sorted(audio_files(root)):
        try:
            audio = MutagenFile(path, easy=True)
        except Exception:
            audio = None
        if audio is None:
            print(f"Unreadable, skipped: {path}", file=sys.stderr)
            continue
        tags = audio.tags or {}
        artist = get_easy_tag(tags, "albumartist", "artist") or path.parent.parent.name
        album = get_easy_tag(tags, "album") or path.parent.name
        title = get_easy_tag(tags, "title") or path.stem
        # Edition suffixes differ between sources ("(Remastered 2021)"), so names match without them.
        key = (norm_match(artist), norm_match(strip_edition(album) or album))
        entry = index.setdefault(key, {"name": f"{artist} - {album}", "tracks": {}, "quality": (0, 0, 0, 0)})
        entry["tracks"][norm_match(strip_edition(title) or title)] = title
        entry["quality"] = max(entry["quality"], track_quality(path, audio.info))
    return index


def diff_worker(a: Path, b: Path) -> int:
    print(f"Reading tags in {a} and {b}...", flush=True)
    print("\n".join(diff_libraries(library_index(a), library_index(b), str(a), str(b))))
    return 0


def run_check(beet: str, data_dir: Path, library: Path, tracks: list[Path] | None = None) -> int:
    """Check `tracks` (default: the whole library, plus the beets DB) and print fixes."""
    python = beets_python_interpreter(beet)
    if not python:
        print("Could not locate Python inside the uv beets environment.", file=sys.stderr)
        return 2
    result = subprocess.run(
        [python, str(Path(__file__).resolve()), "--check-worker", str(library),
         *map(str, tracks or [])], check=False,
    ).returncode
    library_db = organizer_library_db(library)
    if not library_db.exists():
        print("\nThis folder was not imported by this script: no database to compare.")
        return result
    config_path = write_config(library, library_db)
    if tracks is None:
        result = max(result, database_mismatches(beet, config_path, library))
    if result == 1:
        print("\nFixes: missing ReplayGain or cover art:\n"
              f"  BEETSDIR={data_dir} beet -c {config_path} replaygain\n"
              f"  BEETSDIR={data_dir} beet -c {config_path} fetchart && "
              f"BEETSDIR={data_dir} beet -c {config_path} embedart\n"
              f"Files not in the database: import them again; entries without files:\n"
              f"  BEETSDIR={data_dir} beet -c {config_path} update")
    return result


def main() -> int:
    if len(sys.argv) == 5 and sys.argv[1] == "--lyrics-worker":
        manifest = Path(sys.argv[2]).expanduser().resolve()
        try:
            paths = [Path(line).expanduser() for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
        except OSError as exc:
            print(f"Cannot read lyrics-worker manifest: {exc}", file=sys.stderr)
            return 2
        return lyrics_worker(paths, int(sys.argv[3]), sys.argv[4] == "1")
    if len(sys.argv) == 4 and sys.argv[1] == "--diff-worker":
        return diff_worker(Path(sys.argv[2]), Path(sys.argv[3]))
    if len(sys.argv) >= 3 and sys.argv[1] == "--check-worker":
        return check_worker(Path(sys.argv[2]), [Path(arg) for arg in sys.argv[3:]])

    parser = argparse.ArgumentParser(
        prog="tunedex",
        description="Import music folders into a clean beets library, and look after it.",
        epilog=f"LIBRARY and DESTINATION default to `library` in {CONFIG_PATH}, "
               'for example: library = "~/Music/flac". Run `tunedex COMMAND -h` for its options.',
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    library_help = "Organized library (default: `library` from the config file)"

    lyrics_jobs = argparse.ArgumentParser(add_help=False)
    lyrics_jobs.add_argument(
        # The APIs rate-limit (iTunes Search: ~20 requests/min), so keep this low.
        "--lyrics-jobs", type=int, default=4, metavar="N",
        help="Tracks to look up lyrics for in parallel (default: %(default)s)",
    )
    import_options = argparse.ArgumentParser(add_help=False, parents=[lyrics_jobs])
    import_options.add_argument(
        "--dry-run", action="store_true",
        help="Resolve MusicBrainz matches and show exact output paths without changing source/destination",
    )
    import_options.add_argument(
        "--force", action="store_true",
        help="Redo work already done: re-import albums already in the library (replacing "
             "them) and refetch lyrics, genres and ReplayGain. Without it, re-runs change nothing.",
    )
    import_options.add_argument(
        "--fingerprint", action="store_true",
        help="Also match by audio fingerprint (AcoustID): helps badly tagged files, slower",
    )
    import_options.add_argument(
        "--move", action="store_true",
        help="Move files out of the source instead of copying (stops torrent seeding)",
    )
    import_options.add_argument(
        "--no-lyrics", action="store_true",
        help="Do not fetch lyrics at all (faster imports)",
    )

    command = commands.add_parser(
        "import", parents=[import_options], help="Import SOURCE into the library",
        description="Copy SOURCE into the library, matched and tagged with MusicBrainz.",
    )
    command.add_argument("source", type=Path,
                         help="Root containing artist folders, or one artist or album folder")
    command.add_argument("destination", type=Path, nargs="?", help=library_help)
    command.add_argument(
        "--auto", action="store_true",
        help="Unattended: apply strong MusicBrainz matches without asking and skip "
             "uncertain albums (choose their matches later with `tunedex retry`)",
    )

    command = commands.add_parser(
        "retry", parents=[import_options], help="Choose matches for the albums that imports skipped",
        description="Import again, with prompts, the albums that earlier imports into LIBRARY skipped.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.set_defaults(auto=False)

    command = commands.add_parser(
        "check", help="Check every track of the library",
        description="Decode every track and check basic tags, ReplayGain, embedded cover, "
                    "lyrics, missing tracks and the beets database. Changes nothing; "
                    "exits 1 when a check fails.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)

    command = commands.add_parser(
        "lyrics", parents=[lyrics_jobs], help="Fetch word-synced lyrics for every track",
        description="Run the word-synced lyrics pass over every track of LIBRARY, for example "
                    "after a failed or interrupted import. Imports nothing.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--force", action="store_true", help="Look up tracks that already have lyrics too")

    command = commands.add_parser(
        "hires", help="List the albums under 24-bit",
        description="List the albums under 24-bit with a Qobuz search link for each, then "
                    "record the ones Qobuz has only in 16-bit so they are not listed again.",
    )
    command.add_argument("library", type=Path, nargs="?", help=library_help)
    command.add_argument("--open", action="store_true", help="Open every Qobuz link in your browser")

    command = commands.add_parser(
        "diff", help="Compare the library with another folder",
        description="Compare two libraries by their tags: albums only in one, missing tracks, "
                    "better quality. With one folder, compare the library with it. Changes nothing.",
    )
    command.add_argument("first", type=Path, metavar="LIBRARY")
    command.add_argument("second", type=Path, nargs="?", metavar="OTHER")

    args = parser.parse_args()
    if getattr(args, "lyrics_jobs", 1) < 1:
        parser.error("--lyrics-jobs must be at least 1.")
    try:
        default_library = configured_library()
    except (OSError, ValueError) as exc:  # tomllib.TOMLDecodeError is a ValueError.
        parser.error(f"Cannot read {CONFIG_PATH}: {exc}")

    def library_arg(value: Path | None) -> Path:
        """A LIBRARY argument, or the configured library when it was left out."""
        if value is None:
            if default_library is None:
                parser.error(f"{args.command} needs a LIBRARY, or set `library` in {CONFIG_PATH}.")
            value = default_library
        library = Path(value).expanduser().resolve()
        if not library.is_dir():
            parser.error(f"Library directory does not exist: {library}")
        return library
    # Isolate from the user's own beets config (e.g. `autotag: no` would disable matching).
    data_dir = organizer_data_dir()
    os.environ["BEETSDIR"] = str(data_dir)

    # A program started by a desktop app (e.g. a qBittorrent hook) may lack ~/.local/bin in PATH.
    beet = shutil.which("beet") or shutil.which("beet", path=str(Path.home() / ".local" / "bin"))
    if not beet:
        print(
            "Error: 'beet' was not found. Install beets with uv: "
            "uv tool install 'beets[lyrics,reflink]'",
            file=sys.stderr,
        )
        return 2

    if args.command == "diff":
        a, b = (None, args.first) if args.second is None else (args.first, args.second)
        a, b = library_arg(a), library_arg(b)
        python = beets_python_interpreter(beet)
        if not python:
            print("Could not locate Python inside the uv beets environment.", file=sys.stderr)
            return 2
        return subprocess.run(
            [python, str(Path(__file__).resolve()), "--diff-worker", str(a), str(b)], check=False,
        ).returncode

    if args.command == "hires":
        library = library_arg(args.library)
        library_db = organizer_library_db(library)
        if not library_db.exists():
            parser.error(f"No tunedex database for {library}: import it with `tunedex import` first.")
        result = subprocess.run(
            [beet, "-c", str(write_config(library, library_db)), "ls", "-f",
             "$albumartist\t$album\t$bitdepth"], capture_output=True, text=True,
        )
        if result.returncode:
            print(f"Could not list the beets database: {result.stderr.strip()}", file=sys.stderr)
            return 1
        recorded = set(NO_HIRES_PATH.read_text(encoding="utf-8").splitlines()) if NO_HIRES_PATH.exists() else set()
        albums = [(artist, album, depth) for artist, album, depth in hires_candidates(result.stdout.splitlines())
                  if f"{artist} - {album}" not in recorded]
        for number, (artist, album, depth) in enumerate(albums, 1):
            url = qobuz_search_url(artist, album)
            print(f"{number}. {artist} - {album} ({depth or '?'}-bit)\n  {url}")
            if args.open:
                webbrowser.open_new_tab(url)
        hidden = f" {len(recorded)} more are recorded as 16-bit only in {NO_HIRES_PATH}." if recorded else ""
        print(f"\n{len(albums)} album(s) under 24-bit to check.{hidden} Open the links to see "
              "if Qobuz has a Hi-Res edition (the label on each album shows bit depth and kHz).")
        if not albums or not sys.stdin.isatty():
            return 0
        while True:
            try:
                answer = input("\nNumbers of the albums Qobuz has only in 16-bit, to hide them "
                               "next time (e.g. 1 4 7; Enter for none): ")
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            numbers = parse_album_numbers(answer, len(albums))
            if numbers is not None:
                break
            print(f"Type numbers from 1 to {len(albums)}, separated by spaces.")
        if numbers:
            NO_HIRES_PATH.parent.mkdir(parents=True, exist_ok=True)
            with NO_HIRES_PATH.open("a", encoding="utf-8") as recorded_file:
                recorded_file.writelines(f"{albums[n - 1][0]} - {albums[n - 1][1]}\n" for n in numbers)
            print(f"Recorded {len(numbers)} album(s) in {NO_HIRES_PATH}. "
                  "Delete a line there to list that album again.")
        return 0

    if args.command == "check":
        return run_check(beet, data_dir, library_arg(args.library))

    if args.command == "lyrics":
        library = library_arg(args.library)
        library_db = organizer_library_db(library)
        # A folder never imported by this script has no DB to keep in sync.
        sync_db = library_db.exists()
        config_path = write_config(library, library_db)
        lyrics_pass(beet, config_path, sorted(audio_files(library)), args.lyrics_jobs, args.force,
                    sync_db=sync_db)
        return 0

    if args.command == "retry":
        destination = library_arg(args.library)
        import_log = organizer_library_db(destination).with_suffix(".import.log")
        albums = skipped_albums(import_log.read_text(encoding="utf-8", errors="replace")
                                if import_log.exists() else "")
        if not albums:
            print("No skipped album to retry.")
            return 0
        # Albums imported since they were skipped are passed over by beets (incremental import).
        source = Path(os.path.commonpath([album.parent for album in albums]))
    else:
        args.destination = args.destination or default_library
        if not args.destination:
            parser.error(f"import needs a DESTINATION, or set `library` in {CONFIG_PATH}.")
        source = args.source.expanduser().resolve()
        destination = args.destination.expanduser().resolve()

        if not source.is_dir():
            parser.error(f"Source directory does not exist: {source}")
        if paths_overlap(source, destination):
            parser.error("Source and destination must be separate, non-overlapping directories.")

        albums = album_directories(source)
        if not albums:
            print(
                "No audio found. Expected a directory shaped like source/Artist/Album/track.flac.",
                file=sys.stderr,
            )
            return 1

    downloading = [album for album in albums if still_downloading(album)]
    if downloading:
        print(f"Skipping {len(downloading)} album(s) still downloading (incomplete files):", file=sys.stderr)
        for album in downloading:
            print(f"  {album}", file=sys.stderr)
        albums = [album for album in albums if album not in downloading]
        if not albums:
            return 1

    print(f"Source:      {source}")
    print(f"Destination: {destination}")
    print(f"Albums found: {len(albums)}")

    if args.dry_run:
        print(
            "DRY RUN: MusicBrainz matching runs normally against a temporary database; "
            "no file is copied, moved or written.\n"
            "Lyrics, artwork and ReplayGain are skipped."
        )
        try:
            result_code = preview_albums(beet, albums, destination, args.auto, args.fingerprint)
        except KeyboardInterrupt:
            print("\nPreview interrupted. Temporary files will be removed.", file=sys.stderr)
            return 130
        print(f"\nPreview finished. Albums checked: {len(albums)}.")
        return 1 if result_code else 0

    destination.mkdir(parents=True, exist_ok=True)
    # Two runs at once (e.g. two torrents finishing together) would share one beets database.
    lock = (data_dir / "import.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Waiting for another tunedex import to finish...", flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
    import_started = time.time()
    library_db = organizer_library_db(destination)
    config_path = write_config(destination, library_db)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", suffix=".yaml", prefix="tunedex-run-", delete=False,
    ) as run_config:
        run_config.write(make_config(
            destination, library_db, lyrics=not args.no_lyrics, force=args.force, move=args.move,
            auto=args.auto, fingerprint=args.fingerprint,
        ))
    run_config_path = Path(run_config.name)
    # beets appends here every album it skipped or imported as-is.
    import_log = library_db.with_suffix(".import.log")
    # The log is appended to on every run: only this run's part is summarized.
    log_start = import_log.stat().st_size if import_log.exists() else 0

    print(f"The source files will be {'moved' if args.move else 'copied'}.")
    if not args.force:
        print("Albums already in the library replace only tracks they have in better quality; "
              f"replaced files go to {library_db.with_suffix('.replaced')} "
              "(use --force to re-import whole albums).")
    print(f"tunedex database: {library_db}")
    print("This database is isolated from your regular beets library. Manage it later with:")
    print(f"  BEETSDIR={data_dir} beet -c {config_path} ls")
    if args.auto:
        print("--auto: strong matches are applied; uncertain albums are skipped.\n")
    else:
        print("Beets will ask you to confirm each MusicBrainz match.\n")

    # One beets run for all albums: its threaded pipeline reads, fingerprints and
    # looks up the next albums while you answer the prompt for the current one.
    try:
        result = subprocess.run(
            beet_import_command(beet, run_config_path, albums, import_log), check=False,
        )
        failures = int(result.returncode != 0)
        if failures:
            print(f"Beets exited with code {result.returncode}.", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nInterrupted. Completed imports remain in the destination; "
              f"run `tunedex lyrics {destination}` to fetch their lyrics.", file=sys.stderr)
        return 130
    finally:
        run_config_path.unlink(missing_ok=True)

    print(f"\nFinished. Albums attempted: {len(albums)}{'; beets reported an error' if failures else ''}.")
    print(f"Organized library: {destination}")
    if import_log.exists():
        with import_log.open(encoding="utf-8", errors="replace") as log:
            log.seek(log_start)
            print("\n".join(import_log_summary(log.read(), source)))
    if downloading:
        print(f"\nNot imported, still downloading ({len(downloading)}):")
        print("\n".join(f"  {album}" for album in downloading))
    print(f"Full log: {import_log}. Run `tunedex retry` to choose matches for the skipped albums.")

    # mtime, not a before/after diff: --force re-imports files at the same paths.
    newly_imported = sorted(
        path for path in audio_files(destination) if path.stat().st_mtime >= import_started
    )
    if not newly_imported:
        print("\nNo new destination tracks were created; lyrics lookup and checks skipped.")
        return 1 if failures else 0
    if not args.no_lyrics:
        lyrics_pass(beet, config_path, newly_imported, args.lyrics_jobs, args.force)
    print(f"\nChecking the {len(newly_imported)} new track(s)...", flush=True)
    check_failed = run_check(beet, data_dir, destination, newly_imported) != 0
    return 1 if failures or check_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
