"""Search again without an edition suffix when the album match is very bad.

Streaming downloads tag albums like "Nevermind (Remastered 2021)", which
MusicBrainz titles "Nevermind". The suffix then outranks the artist in the
search and no candidate is the right album. When the best candidate scores
below `title_retry.max_distance` (beets distance; 0.3 = under 70%), this
plugin repeats the search with the suffix removed and offers the candidates
of both searches, best first. A good first match is left alone, so real
titles such as "Origin of Symmetry (XX Anniversary RemiXX)" are kept.
"""

from __future__ import annotations

import re

from beets.autotag import match
from beets.importer import tasks
from beets.plugins import BeetsPlugin

# A trailing (...) or [...] that names an edition, not the album itself.
EDITION_SUFFIX = re.compile(
    r"\s*[(\[][^()\[\]]*\b(remaster(ed)?|deluxe|expanded|edition|explicit|"
    r"anniversary|bonus|reissue|version)\b[^()\[\]]*[)\]]\s*$",
    re.IGNORECASE,
)


def strip_edition(title: str) -> str:
    while (stripped := EDITION_SUFFIX.sub("", title)) != title:
        title = stripped
    return title.strip()


class TitleRetryPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        self.config.add({"max_distance": 0.3})
        # Internal beets API (2.15): without it the plugin would do nothing.
        if not all(hasattr(match, n) for n in ("Proposal", "_sort_candidates", "_recommendation")):
            raise RuntimeError("this beets version changed album matching; update title_retry")
        self.original = tasks.tag_album
        tasks.tag_album = self.tag_album

    def tag_album(self, source, search_artist=None, search_name=None, search_ids=[]):
        proposal = self.original(source, search_artist, search_name, search_ids)
        # Only the automatic search: an ID or a search you typed is used as given.
        if search_ids or search_artist or search_name:
            return proposal
        best = proposal.candidates[0].distance if proposal.candidates else 1.0
        cleaned = strip_edition(source.name)
        if best <= self.config["max_distance"].as_number() or not cleaned or cleaned == source.name:
            return proposal
        self._log.info("best match {:.0%}: searching again as \"{}\"", 1 - best, cleaned)
        retry = self.original(source, source.artist, cleaned)
        merged = {c.info.album_id: c for c in (*proposal.candidates, *retry.candidates)}
        candidates = match._sort_candidates(merged.values())
        return match.Proposal(candidates, match._recommendation(candidates))
