# Data model: Discover new music

## Known: `<library>.discover.json`

Beside the beets database, for one library. Written whole, under the lock `<library>.discover.lock`. A file that is not there counts as empty.

| Field | Value |
|---|---|
| `Known.last` | Time of the last whole look: an answer for every artist, of at least one. Missing: there was none yet, and looks tell nothing |
| `Known.tried` | Time of the last look, whole or not |
| `Known.releases` | By ID of the release group: `{"title", "kind", "date", "artist", "artist_ids", "told"}` |
| `Known.hidden` | By ID: `{"kind", "name"}`. `kind` is `release`, `artist` or `saved` (an artist saved for later: one mark for each artist) |

Rules:

- `artist` is the whole credit, such as "A & B". `artist_ids` are those of its artists that are in the library, at least one.
- `kind` is `Albums`, `EPs` or `Singles`, as in `discography.KINDS`. `date` is `YYYY-MM-DD` or `YYYY-MM`, never only a year.
- A release leaves the file when its date is more than 90 days ago, or when none of its `artist_ids` has an album in the library any more. If a look got an answer for all
  of its `artist_ids` and the release is not in it, it leaves too: MusicBrainz corrected it.
- `told` is true once the release was out at the end of a look. An announced one is told when it is out.
- `hidden` never expires.

A release is **announced** while its date is after today; with only a month, while that month has not begun.

## Answers: `musicbrainz.db`

The present table `answers`, kept for 30 days as now. New questions:

| Question | Answer |
|---|---|
| `Answers.similar`: `similar <artist ID>` | `[{"id", "name", "about", "score", "listeners"}]`, from two requests to ListenBrainz |

## Setting

`Setting.listenbrainz_user`: a name, no secret. What looks like a token is refused. In `config.toml`, `groovedex config` and Settings on the page.

## Given, not stored

- **Release** (`Release.date`, `Release.mark`, `Release.announced`): `id`, `title`, `kind`, `date`, `artist`, `artist_id` (the first of `artist_ids`), `announced` (true or false), `mark` (`""` or `"incomplete"`). Those with the mark `have` or
  `waiting` are left out, and the hidden ones. Newest first; announced ones after them, the soonest first.
- **Suggestion** (`Suggestion.because`): `id`, `name`, `about`, `because` (one to three names of the library, the one that led to it first).
- **Preview**: `title`, `url` (`Preview.url`: `https:`, of a host of `dzcdn.net`).
- **Hidden one**: `id`, `kind`, `name`.
- **Playlist from ListenBrainz** (`Playlist.file`, `Playlist.missing`): `name`, `file` (null if no song of it is in the library), `missing` (songs, as with `playlist`).

## Playlist file

As now, with one more line after `#EXTM3U`: `#TUNEDEX:ListenBrainz`. Players pass over it. It is how groovedex knows its own file.
