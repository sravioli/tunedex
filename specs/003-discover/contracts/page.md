# Contract: the requests of Discover

All requests keep the rules of the page: only from this computer and this page, changes with `X-Groovedex: 1`, 409 without a library.

| Request | Answer |
|---|---|
| `GET /api/discover` | `{"looked": time or null, "releases": [...], "asked": true or false, "artists": [...], "saved": [{"id", "kind", "name"}], "hidden": [{"id", "kind", "name"}]}`. Never asks the network |
| `POST /api/new` `{}` | Runs `groovedex new`. 200 `{"ok": true}`, or 400 with the reason; the page then loads `/api/discover` in both cases |
| `POST /api/suggest` `{}` | Runs `groovedex discover`. As above |
| `POST /api/hide-music` `{"kind": "release", "artist" or "saved", "id": "...", "hide": true or false}` | Runs `new` or `discover` with `--hide` or `--show`; for `saved`, `discover` with `--save` or `--unsave`. 200, or 400 with the reason |
| `POST /api/listen` `{"artist": ID}` | 200 `{"songs": [{"title", "url"}]}`, empty if the artist has no link or Deezer has no preview; 400 with the reason if a service does not answer |
| `POST /api/run` `{"tool": "listenbrainz", "yes": true or false}` | A task: `groovedex playlist --listenbrainz` |

`looked` is the time of the last whole look. `asked` is whether an answer about similar artists is saved: until then the page says what the button sends, and to whom.
The releases and suggestions are those of [data-model.md](../data-model.md).

A download from the list of new releases is the present request `{"tool": "discography", "artist", "albums": [ID]}`.

## Policy

`media-src https://*.dzcdn.net`: the previews. Nothing else is added. Only `https:` addresses of that host are passed on by `/api/listen`.
