"""Refuse iTunes cover art for an album that iTunes does not have.

When no iTunes search result has exactly the album's artist and title, beets'
fetchart falls back to the first result: another album of the same artist, so
"Linkin Park From Zero" got the Hybrid Theory cover and "Tyler, The Creator
Bastard" the Grinch EP cover. This plugin drops that guess, so fetchart moves on
to its next source, or keeps the cover the files already have.
"""

from __future__ import annotations

from beets.plugins import BeetsPlugin

from beetsplug import fetchart


def without_guesses(get):
    def exact_only(self, *args, **kwargs):
        return (candidate for candidate in get(self, *args, **kwargs)
                if candidate.match != fetchart.MetadataMatch.FALLBACK)
    exact_only.exact_art = True
    return exact_only


class ExactArtPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        # Internal beets API (2.15): fail loudly rather than embed wrong covers.
        if not (hasattr(fetchart, "ITunesStore") and hasattr(fetchart, "MetadataMatch")):
            raise RuntimeError("this beets version changed fetchart; update exact_art")
        if not getattr(fetchart.ITunesStore.get, "exact_art", False):
            fetchart.ITunesStore.get = without_guesses(fetchart.ITunesStore.get)
