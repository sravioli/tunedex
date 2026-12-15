"""`tunedex hires`: list the albums under 24-bit, with Qobuz search links."""

from __future__ import annotations

import subprocess
import sys
import urllib.parse
import webbrowser
from pathlib import Path

from .config import BEET, NO_HIRES_PATH, write_config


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



def run(library: Path, library_db: Path, open_links: bool, include_recorded: bool = False) -> int:
    """List the library's albums under 24-bit, then record the ones the user found only in 16-bit."""
    result = subprocess.run(
        [*BEET, "-c", str(write_config(library, library_db)), "ls", "-f",
         "$albumartist\t$album\t$bitdepth"], capture_output=True, text=True,
    )
    if result.returncode:
        print(f"Could not list the beets database: {result.stderr.strip()}", file=sys.stderr)
        return 1
    recorded = set(NO_HIRES_PATH.read_text(encoding="utf-8").splitlines()) if NO_HIRES_PATH.exists() else set()
    albums = [(artist, album, depth) for artist, album, depth in hires_candidates(result.stdout.splitlines())
              if include_recorded or f"{artist} - {album}" not in recorded]
    for number, (artist, album, depth) in enumerate(albums, 1):
        url = qobuz_search_url(artist, album)
        note = ", recorded as 16-bit only" if f"{artist} - {album}" in recorded else ""
        print(f"{number}. {artist} - {album} ({depth or '?'}-bit{note})\n  {url}")
        if open_links:
            webbrowser.open_new_tab(url)
    hidden = (f" {len(recorded)} more are recorded as 16-bit only in {NO_HIRES_PATH} (--all lists them)."
              if recorded and not include_recorded else "")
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
            names = dict.fromkeys(f"{albums[n - 1][0]} - {albums[n - 1][1]}" for n in numbers)
            recorded_file.writelines(f"{name}\n" for name in names if name not in recorded)
        print(f"Recorded {len(numbers)} album(s) in {NO_HIRES_PATH}. "
              "Delete a line there to list that album again.")
    return 0

