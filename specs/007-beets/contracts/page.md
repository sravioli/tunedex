# Contract: the page

Every change runs a command of [commands.md](commands.md) through `POST /api/run`, with new names in `TOOLS`. New requests that only read:

| Request | Answer |
|---|---|
| `POST /api/matches` | Was a list. Now `matches` and `song_list`, as in the record, so that copying needs no second request |
| `GET /api/album?id=` | As `album info`: credits, facts, links, tags, other versions; the marks are in `/api/state`. Not in `/api/state`, which is asked for often |
| `GET /api/search?q=` | `songs` and `albums` (IDs), or `error` with `meant`, also for `/api/stats` |
| `GET /api/stats?q=` | As `stats` |
| `POST /api/covers` | Candidates of one album, each with a number |
| `POST /api/mark` | `{"song": ID}` or `{"album": ID}` with `rating` or `favorite`. Refused while a task runs |
| `GET /cover?candidate=` | The small picture of one of these. No other address is ever fetched |
| `POST /api/translate` | The song as for `GET /api/lyrics`: `lines`, a translation for each line of its lyrics. The page sends no text of its own. The answer is kept in memory only |
| `POST /api/open` | `{"album": ID}`: starts `player`. Takes no path and no command. The player gets a playlist with the songs of the album (`beets-*.play.m3u8`, the same file each time): with a folder, `xdg-open` would start a file manager |
| `POST /api/scans` | `{"album": ID}`: `scans`, the pictures of its release at the Cover Art Archive but for the front (what, note, small, large). Only after a press, kept for 30 days |
| `POST /api/picture` | With `library`: refused unless `artist_pictures` is `yes` |

"Save the list of albums" is on the page "Numbers" and runs `search --albums --output` (`search` in `TOOLS`).

`/api/state` gets for each album: `types` and `country`, that of the artist (story 2), `broad` (4), `rating` and `favorite` (5), `plays` (6).

Where things are:

- **Library**: the search takes fields, with a "?" that shows examples, and "Save as playlist", "Shuffle" and "Numbers". Grouping by broad genre and country, sorting by plays and stars. The picture of the artist at each group, if the setting is on.
- **Album**: "Credits" and "Files that came along" (a fact) in the side panel; "Edit", "Change cover", "Open in player", "Show all tags", "Show back cover and booklet" in "More"; stars and the heart at the title and each song.
- **Choose a match**: a line with the reasons; "MusicBrainz lacks it?" with "Copy the song list".
- **Inbox**: rows for zips (without "Play": they are closed) and loose songs; "Import by the album tags" at folders whose tags name several albums; "Damaged: 2 songs" with "Import anyway".
- **Discover**: "Albums you lack" as a tab.
- **Playlists**: one row for each smart playlist with its rule, "A mix", "From a concert", "Update plays".
- **Maintenance**: "Find covers", "Tags changed elsewhere", "Clean up leftover files", "Share". "Check of the library" lists "Leftover files" and "The sound has changed", the second with "It's fine" at each song.
- **Settings**: "Music server", "Preferred editions", "Other services". "Ask it now" runs `server`. What `notes` of a result say is in the box of the task.
