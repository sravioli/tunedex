# Decisions for you

Choices made while you were away. Each one works as it is; change your mind on any of them and I redo that part.
Newest at the end of each list.

## Waiting for you

| # | Question | What I did | To change it |
|---|---|---|---|
| 1 | Do you want playlists from ListenBrainz (story 3 of 003)? It needs an account there that gets your listens | **Not built.** Since this month ListenBrainz asks programs for a personal token: the playlists answer with a browser check, and the most played albums of an artist with 401. I did not go around that | Make an account, let your player send your listens there, and tell me. I then build it with a setting for your token (listenbrainz.org/settings). Do not paste the token in the chat |
| 3 | Does `tunedex phone --push` work with your phone, and does Namida show lyrics, covers and playlists of the Opus files? | **Not tried**: no phone was connected. It is tested with a stand-in for `adb` only. The copy in the folder is tested with real files | Connect the phone with "USB debugging" on, and run `tunedex phone --push --dry-run`, then without `--dry-run` |

## Made, for you to know

| # | Decision | Why |
|---|---|---|
| 1 | New artists are picked in turns by your artists, not by a total score | Every total gave The Beatles, U2 and Queen, whatever the library was. A subagent tested my rule against its own on six made-up libraries, and its rule won. Research 3 of 003 has the numbers |
| 2 | "Find new artists" is a button. Nothing about your library goes to ListenBrainz before you press it | The daily look at new releases asks MusicBrainz only, which tunedex uses for every import already |
| 3 | New releases are looked up once a day while the page is open or the automatic import is on. There is no switch to turn that off | It is one request a day for your 11 artists, and it downloads nothing |
| 4 | Previews come from Deezer, 30 seconds each, straight to the browser | MusicBrainz has an exact link for the artist, and it needs no key. Deezer sees your IP address when you press "Listen" |
| 6 | tunedex waits one second between requests to ListenBrainz, and names itself `tunedex/VERSION` | Their rules. They also want an address for contact; I left that out, as it would be yours |
| 5 | Three specs instead of one, each finished before the next | Each one works alone, and what I learn in one helps the next |
| 7 | The page plays files as they are. ALAC, AIFF, APE and WMA may not play in your browser; the page then says so | Converting them on the way would be a program of its own. Your library is FLAC, which every browser plays |
| 8 | The default quality for the phone is Opus 160: your 47 hours take about 3.4 GB instead of 62 | You asked for a choice, not for a default. The other seven are in Settings |
| 9 | A song that you remove from the library leaves the phone copy too, at the next run | A copy that only grows is no copy. Only files that tunedex put there are removed, and `tunedex replaced` still has what it took out of the library |
| 10 | The smart playlists are written by tunedex, not by beets' `smartplaylist` plugin as the plan said | The plugin cannot make a playlist for each genre of a song that has several |
| 11 | Deleting all smart playlists is how you turn them off. There is no setting | One thing less to find |
| 12 | Singles count as new releases | You decided so on 2026-12-25. I leave out a single whose song you have already, for example on the album |
