"""Bandcamp and Discogs for beets, only when the person asks for them (`groovedex album matches --also`, or the link of a release).

The plugins `bandcamp` (beetcamp) and `discogs` (of beets) do the work. This one keeps them in bounds:
- bandcamp opens any address with /album/ in it, also one from the comment of a song. Here it opens only pages at bandcamp.com.
- discogs puts the token in the address, which is part of each error text; without a good token it asks for a login; and it waits
  without end for an answer.
- beetcamp 0.26.0 writes each answer to `response.json` in the current folder, over a file that is there.
- Both hide that the service did not answer. That is not the same as "no such release".
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import requests
from beetcamp import json_search
from beetcamp.http import http_get_text
from beets.plugins import BeetsPlugin
from discogs_client.fetchers import Fetcher

from beetsplug import bandcamp, discogs
from groovedex.config import BANDCAMP_LINK, Failed


class WithToken(Fetcher):
    def __init__(self, token: str, log) -> None:
        self.token, self.log = token, log

    def fetch(self, client, method, url, data=None, headers=None, json_format=True):
        try:
            answer = requests.request(method, url, data=json.dumps(data) if data else None, headers={**(headers or {}), "Authorization": f"Discogs token={self.token}"},
                                      timeout=20, allow_redirects=False)
        except requests.RequestException as exc:
            self.log.error("Discogs did not answer")
            raise ConnectionError("Discogs did not answer") from exc
        if answer.status_code != 200 and answer.status_code != 404:
            self.log.error("Discogs does not take the token" if answer.status_code in (401, 403) else f"Discogs answered {answer.status_code}")
        return answer.content, answer.status_code


def setup(self, session=None) -> None:
    self.discogs_client = discogs.Client(discogs.USER_AGENT, user_token="")
    self.discogs_client._fetcher = WithToken(self.config["user_token"].as_str(), self._log)


def no_login(self) -> None:
    raise Failed("Discogs does not take the token")


def get(self, url: str) -> str:
    if not BANDCAMP_LINK.match(url):
        return ""
    try:
        return http_get_text(url)
    except httpx.HTTPError as exc:
        if getattr(getattr(exc, "response", None), "status_code", 0) != 404:
            self._log.error("Bandcamp did not answer")
        return ""


class OtherSourcesPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        # Their own methods: without them, this would do nothing.
        if not all(hasattr(discogs.DiscogsPlugin, name) for name in ("setup", "reset_auth")) or not hasattr(bandcamp.BandcampPlugin, "_get"):
            raise RuntimeError("this version of beets or beetcamp works in another way; update other_sources")
        discogs.DiscogsPlugin.setup, discogs.DiscogsPlugin.reset_auth = setup, no_login
        bandcamp.BandcampPlugin._get = get
        json_search.Path = lambda _: SimpleNamespace(write_text=lambda _: None)
