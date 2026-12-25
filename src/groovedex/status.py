"""`groovedex status`: what needs attention, from what groovedex knows already. Asks neither the network nor slskd."""

from __future__ import annotations

from pathlib import Path

from . import auto, discography, discover, inbox, records, soulseek, strays
from .config import missing_list, verdicts_path
from .spectrum import Verdicts


def read(library: Path, library_db: Path, sources: list[Path]) -> dict:
    songs = strays.library_songs(library_db, library)
    folders = [folder["state"] for folder in inbox.states(library, library_db, sources, look=False)]
    listed = missing_list(library_db)
    return {
        "waiting": folders.count("new"), "skipped": folders.count("skipped"), "damaged": folders.count("damaged"),
        "missing": len(soulseek.songs_of(listed, songs)) if listed.exists() else None,
        "suspect": len(soulseek.suspects_of(songs, Verdicts(verdicts_path(library_db)).entries)),
        "failed_downloads": len(discography.failed(library, library_db, sources, songs)),
        "new_releases": sum(not release["announced"] for release in discover.releases(library, library_db, sources))
        if "tried" in discover.read(library_db) else None,
        "auto": auto.is_on()}


def run(library: Path, library_db: Path, sources: list[Path]) -> int:
    found = read(library, library_db, sources)
    records.data(**found)
    missing, on = found["missing"], found["auto"]
    print(f"Library: {library}")
    for folder in (library, *sources):
        if not folder.is_dir():
            print(f"{folder} is not there. Is its drive connected?")
    print()
    for text, command in (
            (f"Folders to import: {found['waiting']}", "inbox"),
            (f"Albums without a sure match: {found['skipped']}", "import --skipped"),
            (f"Albums with damaged songs: {found['damaged']}", "inbox"),
            ("Missing songs: Nobody has looked yet", "download --list") if missing is None else (f"Missing songs: {missing}", "download"),
            (f"Songs of suspect quality: {found['suspect']}", "download --suspects"),
            (f"Failed downloads: {found['failed_downloads']}", "download --repair"),
            (f"New releases: {'Nobody has looked yet' if found['new_releases'] is None else found['new_releases']}", "new"),
            (f"Automatic import: {'on' if on else 'off'}", f"auto --{'off' if on else 'on'}")):
        print(f"  {text:40} groovedex {command}")
    return 0
