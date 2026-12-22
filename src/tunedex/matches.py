"""The MusicBrainz releases that fit some folders, as JSON for the match picker of `tunedex ui`.

Runs in a process of its own (`python -m tunedex.matches`), as beets keeps its config and
plugins in globals. Reads {"config", "folders", "artist", "album", "release"} from stdin.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from .scan import audio_files


def describe(match) -> dict:
    """One candidate: the release, and how the files map to its tracks."""
    info = match.info
    return {
        "release": info.album_id, "artist": info.artist, "album": info.album, "year": info.year or 0,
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


def main() -> int:
    request = json.load(sys.stdin)
    from beets import config
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".yaml") as config_file:
        config_file.write(request["config"])
        config_file.flush()
        config.set_file(config_file.name)
        config["import"]["timid"].get()  # Read the file while it exists.
    # Plugins may print: only the last line is the answer.
    result = find([Path(folder) for folder in request["folders"]],
                  *(request.get(key, "") for key in ("artist", "album", "release")))
    print("\n" + json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
