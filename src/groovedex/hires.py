"""`groovedex hi-res`: list the albums under 24-bit, with Qobuz search links."""

from __future__ import annotations

import fcntl
import subprocess
import urllib.parse
import webbrowser
from pathlib import Path

from beets.library import Library

from . import ask, records
from .config import BEET, NO_HIRES_PATH, Failed, organizer_data_dir, write_config, write_whole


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



def mark(names: list[str], hidden: bool) -> list[str]:
    """Add albums that Qobuz has only in 16-bit to NO_HIRES_PATH, or take them out. Returns those that changed."""
    with (organizer_data_dir() / "no-hires.lock").open("w") as lock:  # The page and a terminal may do so at once.
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = recorded_no_hires()
        changed = [name for name in dict.fromkeys(names) if (name in before) != hidden]
        if changed:
            now = [*before, *changed] if hidden else [name for name in before if name not in changed]
            write_whole(NO_HIRES_PATH, "".join(f"{name}\n" for name in now))
    return changed


def record_no_hires(names: list[str], recorded: set[str]) -> None:
    mark(names, True)
    recorded.update(names)


def recorded_no_hires() -> list[str]:
    return NO_HIRES_PATH.read_text(encoding="utf-8").splitlines() if NO_HIRES_PATH.exists() else []


def hide(library: Path, library_db: Path, names: list[str], hidden: bool) -> int:
    known = ({f"{album.albumartist} - {album.album}" for album in Library(str(library_db), directory=str(library)).albums()}
             if hidden else set(recorded_no_hires()))
    if unknown := [name for name in names if name not in known]:
        raise ValueError(f"{'not an album of the library' if hidden else 'not hidden'}: {', '.join(unknown)}")
    changed = mark(names, hidden)
    records.data(changed=changed)
    print("\n".join(f"{'Hidden' if hidden else 'Listed again'}: {name}" for name in changed) or "Nothing to change.")
    return 0


ANSWERS = {"y": "yes", "yes": "yes", "n": "no", "no": "no", "s": "skip", "skip": "skip", "": "skip",
           "q": "quit", "quit": "quit"}


def check_one_by_one(albums: list[tuple[str, str, int]], recorded: set[str]) -> None:
    """Open each album's Qobuz search and ask whether Qobuz has it in 24-bit."""
    hi_res: list[str] = []
    for number, (artist, album, depth) in enumerate(albums, 1):
        name = f"{artist} - {album}"
        url = qobuz_search_url(artist, album)
        print(f"\n{number}/{len(albums)}. {name} ({depth or '?'}-bit)\n  {url}", flush=True)
        webbrowser.open_new_tab(url)
        while True:
            try:
                answer = ANSWERS.get(input("Hi-Res on Qobuz? [y]es, [n]o (16-bit only), [s]kip, [q]uit: ")
                                     .strip().lower())
            except (EOFError, KeyboardInterrupt):
                print()
                answer = "quit"
            if answer:
                break
        if answer == "quit":
            break
        if answer == "no":
            record_no_hires([name], recorded)  # At once: quitting later keeps the answer.
        elif answer == "yes":
            hi_res.append(name)
    if hi_res:
        print(f"\nOn Qobuz in Hi-Res ({len(hi_res)}):")
        print("\n".join(f"  {name}" for name in hi_res))
    print(f"\nAlbums answered \"no\" are recorded in {NO_HIRES_PATH}. Delete a line there to list that album again.")


def run(library: Path, library_db: Path, open_links: bool, include_recorded: bool = False) -> int:
    """List the library's albums under 24-bit, then record the ones the user found only in 16-bit."""
    result = subprocess.run(
        [*BEET, "-c", str(write_config(library, library_db)), "ls", "-f",
         "$albumartist\t$album\t$bitdepth"], capture_output=True, text=True,
    )
    if result.returncode:
        raise Failed(f"could not list the beets database: {result.stderr.strip()}")
    recorded = set(recorded_no_hires())
    albums = [(artist, album, depth) for artist, album, depth in hires_candidates(result.stdout.splitlines())
              if include_recorded or f"{artist} - {album}" not in recorded]
    records.data(albums=[{"artist": artist, "album": album, "link": qobuz_search_url(artist, album)} for artist, album, _ in albums])
    hidden = (f" {len(recorded)} more are recorded as 16-bit only in {NO_HIRES_PATH} (--all lists them)."
              if recorded and not include_recorded else "")
    if open_links and albums and ask.possible():
        print(f"{len(albums)} album(s) under 24-bit to check.{hidden} Each one opens in your browser: "
              "the label on each Qobuz album shows its bit depth and kHz.")
        check_one_by_one(albums, recorded)
        return 0
    for number, (artist, album, depth) in enumerate(albums, 1):
        note = ", recorded as 16-bit only" if f"{artist} - {album}" in recorded else ""
        print(f"{number}. {artist} - {album} ({depth or '?'}-bit{note})\n  {qobuz_search_url(artist, album)}")
    print(f"\n{len(albums)} album(s) under 24-bit to check.{hidden} Open the links to see "
          "if Qobuz has a Hi-Res edition (the label on each album shows bit depth and kHz), "
          "or run with --open to check them one by one.")
    if not albums or not ask.possible():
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
        record_no_hires([f"{albums[n - 1][0]} - {albums[n - 1][1]}" for n in numbers], recorded)
        print(f"Recorded {len(numbers)} album(s) in {NO_HIRES_PATH}. "
              "Delete a line there to list that album again.")
    return 0
