"""Cover art from Deezer, as an extra fetchart source.

Deezer serves the label's artwork at 1000x1000 and has many releases the
Cover Art Archive lacks. Only an album with exactly the same artist and title
counts: another edition or another album is never used. Add `deezer` to
`fetchart.sources` to use it.
"""

from __future__ import annotations

import requests
from beets.plugins import BeetsPlugin

from beetsplug import fetchart
from groovedex.text import norm_match


def exact_matches(results: list, artist: str, album: str) -> list[str]:
    """Cover URLs of the Deezer search results with this artist and album title."""
    return [result["cover_xl"] for result in results
            if isinstance(result, dict) and result.get("cover_xl")
            and norm_match(str((result.get("artist") or {}).get("name", ""))) == norm_match(artist)
            and norm_match(str(result.get("title", ""))) == norm_match(album)]


class DeezerArt(fetchart.RemoteArtSource):
    NAME = "Deezer"
    ID = "deezer"
    API_URL = "https://api.deezer.com/search/album"

    def get(self, album, plugin, paths):
        if not (album.albumartist and album.album):
            return
        try:
            response = self.request(
                self.API_URL, params={"q": f"{album.albumartist} {album.album}", "limit": 50})
            results = response.json().get("data", [])
        except (requests.RequestException, ValueError, AttributeError):
            self._log.debug("deezer: no usable answer for {0.albumartist} - {0.album}", album)
            return
        for url in exact_matches(results, album.albumartist, album.album):
            yield self._candidate(url=url, match=fetchart.MetadataMatch.EXACT)


class DeezerArtPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        # Internal beets API (2.15): fetchart picks its sources from ART_SOURCES.
        if not hasattr(fetchart, "ART_SOURCES"):
            raise RuntimeError("this beets version changed fetchart; update deezer_art")
        fetchart.ART_SOURCES.add(DeezerArt)
