"""`tunedex album matches`: the MusicBrainz releases that fit some folders."""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

from . import records
from .config import Failed, make_config
from .scan import audio_files


def describe(match) -> dict:
    """One candidate: the release, and how the files map to its tracks."""
    info = match.info
    return {
        "release": info.album_id, "artist": info.artist, "album": info.album, "year": info.year or 0,
        "country": info.country or "",
        "details": [str(value) for value in (info.country, info.media, info.label, info.catalognum,
                                             info.albumdisambig) if value],
        "url": info.data_url or "", "score": round((1 - float(match.distance)) * 100, 1),
        "differs": match.distance.generic_penalty_keys, "total": len(info.tracks),
        "tracks": [{"number": track.index or 0, "title": track.title, "file": item.title or Path(os.fsdecode(item.path)).name,
                    "seconds": round(item.length - track.length) if track.length and item.length else 0}
                   for item, track in sorted(match.mapping.items(), key=lambda pair: pair[1].index or 0)],
        "missing": [f"{track.index}. {track.title}" for track in match.extra_tracks],
        "extra": [item.title or Path(os.fsdecode(item.path)).name for item in match.extra_items],
    }


def find(folders: list[Path], artist: str = "", album: str = "", release: str = "") -> list[dict]:
    from beets import plugins
    from beets.autotag import tag_album
    from beets.importer.tasks import ImportTask
    from beets.library import Item, ReadError

    plugins.load_plugins()
    items = []
    for path in sorted(path for folder in folders for path in audio_files(folder)):
        try:
            items.append(Item.from_path(os.fsencode(path)))
        except ReadError as exc:
            print(f"Cannot read {path}: {exc}", file=sys.stderr)
    if not items:
        raise ValueError("no readable audio in these folders")
    source = ImportTask(None, [os.fsencode(folder) for folder in folders], items).source
    proposal = tag_album(source, search_artist=artist or source.artist, search_name=album or source.name,
                         search_ids=[release] if release else [])
    return [describe(match) for match in proposal.candidates]


class Errors(logging.Handler):
    """What beets only writes in its log: that a service did not answer."""

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.said: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.said.append(record.getMessage())


def run(library: Path, library_db: Path, folders: list[Path], artist: str, album: str, release: str) -> int:
    """beets keeps its settings and plugins in globals: only once in a process."""
    from beets import config
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".yaml") as config_file:
        config_file.write(make_config(library, library_db, preview=True))
        config_file.flush()
        config.set_file(config_file.name)
        config["import"]["timid"].get()  # Read the file while it exists.
    logging.getLogger("beets").addHandler(errors := Errors())
    found = find(folders, artist, album, release)
    if not found and errors.said:  # A failed request is not "no such release".
        print("\n".join(errors.said), file=sys.stderr)
        raise Failed("MusicBrainz did not answer (it may be busy). Try again in a minute")
    records.data(matches=found)
    for match in found:
        print(f"{match['score']:5.1f}%  {match['artist']} - {match['album']} ({', '.join([str(match['year'] or '?'), *match['details']])}), "
              f"{match['total']} tracks\n        {match['release']}")
        for name, titles in (("lacks", match["missing"]), ("not on it", match["extra"])):
            if titles:
                print(f"        {name}: {', '.join(titles)}")
    print(f"\n{len(found)} release(s). Import as one of them: tunedex import FOLDER --release ID" if found else "No release fits.")
    return 0
