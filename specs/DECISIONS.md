# Decisions for you

Choices made while you were away. Each one works as it is; change your mind on any of them and I redo that part.
Newest at the end of each list.

## Waiting for you

| # | Question | What I did | To change it |
|---|---|---|---|
| 1 | Do you want playlists from ListenBrainz (story 3 of 003)? It needs an account there that gets your listens | **Not built.** Since this month ListenBrainz asks programs for a personal token: the playlists answer with a browser check, and the most played albums of an artist with 401. I did not go around that | Make an account, let your player send your listens there, and tell me. I then build it with a setting for your token (listenbrainz.org/settings). Do not paste the token in the chat |
| 2 | Do singles count as new releases? | No: albums and EPs only | One word in the rule of FR-001 of 003 |
| 3 | How does music get to the phone? | `adb` over USB, and a plain folder that also fits an SD card | Say so before 005 is built |
| 4 | Your GPG key asks for its passphrase at each commit, and nobody was there | Nothing is committed. The work is in `.claude/worktrees/discover`, not in the main checkout | Unlock the key (any `git commit` asks for it) and tell me to commit |

## Made, for you to know

| # | Decision | Why |
|---|---|---|
| 1 | New artists are picked in turns by your artists, not by a total score | Every total gave The Beatles, U2 and Queen, whatever the library was. A subagent tested my rule against its own on six made-up libraries, and its rule won. Research 3 of 003 has the numbers |
| 2 | "Find new artists" is a button. Nothing about your library goes to ListenBrainz before you press it | The daily look at new releases asks MusicBrainz only, which tunedex uses for every import already |
| 3 | New releases are looked up once a day while the page is open or the automatic import is on. There is no switch to turn that off | It is one request a day for your 11 artists, and it downloads nothing |
| 4 | Previews come from Deezer, 30 seconds each, straight to the browser | MusicBrainz has an exact link for the artist, and it needs no key. Deezer sees your IP address when you press "Listen" |
| 6 | tunedex waits one second between requests to ListenBrainz, and names itself `tunedex/VERSION` | Their rules. They also want an address for contact; I left that out, as it would be yours |
| 5 | Three specs instead of one, each finished before the next | Each one works alone, and what I learn in one helps the next |
