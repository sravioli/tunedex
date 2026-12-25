# Decisions for you

Choices made while you were away. Each one works as it is; change your mind on any of them and I redo that part.
Newest at the end of each list.

## Waiting for you

| # | Question | What I did | To change it |
|---|---|---|---|
| 3 | Does `groovedex phone --push` work with your phone, and does Namida show lyrics, covers and playlists of the Opus files? | **Not tried**: no phone was connected. It is tested with a stand-in for `adb` only. The copy in the folder is tested with real files | Connect the phone with "USB debugging" on, and run `groovedex phone --push --dry-run`, then without `--dry-run` |
| 4 | Do the other services of 007 answer as groovedex expects? | **Tried on 25 December 2026** and right: Navidrome, Jellyfin 12.4 and MPD (each found a new song only after `groovedex server`, and a wrong password is said), plays from ListenBrainz, Bandcamp (matches and an import), the Cover Art Archive, pictures of artists, similar artists. Discogs, setlist.fm and the translator only refused a wrong key, as expected. **Not tried**: those three with a real key; Emby, Plex and Kodi; `share acoustid` and `share musicbrainz`, which publish | Set the one that you use in Settings, and try it. `share` publishes under your name, so it asks first |
| 7 | Does Namida play a playlist that follows a search, and a mix? | **Not tried**: no phone was connected | `groovedex phone --push`, then open the playlist |

## Made, for you to know

| # | Decision | Why |
|---|---|---|
| 1 | New artists are picked in turns by your artists, not by a total score | Every total gave The Beatles, U2 and Queen, whatever the library was. A subagent tested my rule against its own on six made-up libraries, and its rule won. Research 3 of 003 has the numbers |
| 2 | "Find new artists" is a button. Nothing about your library goes to ListenBrainz before you press it | The daily look at new releases asks MusicBrainz only, which groovedex uses for every import already |
| 3 | New releases are looked up once a day while the page is open or the automatic import is on. There is no switch to turn that off | It is one request a day for your 11 artists, and it downloads nothing |
| 4 | Previews come from Deezer, 30 seconds each, straight to the browser | MusicBrainz has an exact link for the artist, and it needs no key. Deezer sees your IP address when you press "Listen" |
| 6 | groovedex waits one second between requests to ListenBrainz, and names itself `groovedex/VERSION` | Their rules. They also want an address for contact; I left that out, as it would be yours |
| 5 | Three specs instead of one, each finished before the next | Each one works alone, and what I learn in one helps the next |
| 7 | The page plays files as they are. ALAC, AIFF, APE and WMA may not play in your browser; the page then says so | Converting them on the way would be a program of its own. Your library is FLAC, which every browser plays |
| 8 | The default quality for the phone is Opus 160: your 47 hours take about 3.4 GB instead of 62 | You asked for a choice, not for a default. The other seven are in Settings |
| 9 | A song that you remove from the library leaves the phone copy too, at the next run | A copy that only grows is no copy. Only files that groovedex put there are removed, and `groovedex replaced` still has what it took out of the library |
| 10 | The smart playlists are written by groovedex, not by beets' `smartplaylist` plugin as the plan said | The plugin cannot make a playlist for each genre of a song that has several |
| 11 | Deleting all smart playlists is how you turn them off. There is no setting | One thing less to find |
| 12 | Singles count as new releases | You decided so on 2026-12-25. I leave out a single whose song you have already, for example on the album |
| 13 | ListenBrainz playlists need only your name there, not a token | You said yes to them on 2026-12-25. These playlists are public, and the service answers without a token. So groovedex has no key that could change your account |
| 14 | The automatic import also takes zips and loose songs from your source folders | They need the same sure match as a folder. Before, loose songs were passed over with a warning |
| 15 | A play counts only with the same MusicBrainz ID, or the same artist and title | A title that is only close may be another song. A play that your player sends late, after newer ones were read, is not seen |
| 16 | Your own Emby, Jellyfin or Plex gets a request of groovedex itself, not of the beets plugin | Jellyfin 12 refuses the login of that plugin, and the one for Plex knows only a library named "Music" |
| 17 | `share musicbrainz` works until August 2027 | MusicBrainz ends the login that beets has then |
| 18 | In a search, `year` is the year in which the album first came out, as on the page and in the names of the folders. A song without it uses the year of its edition | beets takes the year of the edition: a new edition of an album of 1972 was not in `year:1970..1979`. The year of the edition alone cannot be searched for now |
