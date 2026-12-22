# What is drawn, but not in the page yet

Mockups 1 to 14 are in the Figma file "tunedex redesign" and built. Mockups 15 to 39 are in
`mockups/index.html`: open it in a browser. They show each screen for computers and phones, dark
and light. Remove a line here when its mockup is built.

## Left out of the page

| Feature | Mockup | Until then |
|---|---|---|
| Correct a wrong match of an album in the library | 15, 16 | `tunedex rematch` |
| Undo "It's fine" on a suspect song | 17 | None. The page asks before it marks a song |
| Undo "No better version exists" | 17 | Delete the line in `~/.config/tunedex/no-hires.txt` |
| Import options: preview, match by sound, partial albums, move, force, no lyrics, no check | 20 | `tunedex import` with `--dry-run`, `--fingerprint`, `--partial`, `--move`, `--force`, `--no-lyrics`, `--no-check` |
| Filter the Inbox; import everything of one artist | 19 | `tunedex import` on the artist's folder |
| Try all failed downloads again at once | 19 | "Try another copy" on each; `tunedex repair` for albums |
| Restore or delete one song of the replaced files; delete all of them | 22, 23 | Restore or delete per album; `tunedex replaced` |
| Remove duplicate albums after listing them | 29, 30 | `tunedex dedupe` |
| Tool options: version and edition for one run, parallel lyrics lookups | 28 | The options of each command; the first two also in Settings |
| Analyze only the songs not analyzed yet | 28 | "Check the library" |
| Copy the words to search for on Soulseek | 19, 26 | None |
| EPs, singles, live albums and compilations of an artist | 24, 25 | `tunedex discography` |
| Songs and editions of an album in Discover | 26 | MusicBrainz |
| The artist's picture | 24 | None |
| "Check MusicBrainz again" (answers are kept for 30 days) | 24 | None |
| Select all missing albums of an artist | 24 | Select them one by one |
| Refresh button: now "Look for new folders" in the Inbox | 19, 37 | Reload the page |
| Folder of an album | 15 | The library folder |
| Path of the settings file | 32 | `~/.config/tunedex/config.toml` |

New in these mockups, not asked for before: "Remove from the list" on a failed download (19), "Find in
Discover" (18), "Compare songs" on a duplicate (29), "Close" on a finished task (39).

## Needs work in the server too

The rest of the list needs changes in the page only.

- Duplicate albums (29, 30): `tunedex dedupe` prints a list and removes all of it. The page needs the
  list as data, a way to remove only the chosen albums, and the songs to compare.
- "Remove from the list" on a failed download (19).

## Settled differences from the first mockups

| Mockup | The page | Decision |
|---|---|---|
| Inbox: "Downloaded and checked for viruses" | "In your source folders" | Keep the page's words: tunedex does not know this for every folder. Drawn in 19 |
| Inbox: "Skip" | Hides the folder until the page is reloaded | Keep, but say so in a message with Undo. Drawn in 39 |
| Inbox: score of the best match | Not shown | Keep: it is known only after "Choose a match". Drawn in 19 |
| Tools: Find duplicate albums | Only lists them | Replace with 29 and 30 |

## Built before they were drawn: compare with the mockup

| Part | Mockup |
|---|---|
| "Replaced files" | 22 |
| "Files made here" | 31 |
| "Left to rebuild" | 18 |
| Album: the notice about missing songs | 15 |
| Inbox: failed downloads; a source folder that is not found | 19 |
| Choose a match: a weaker match opened; songs of another length; songs not on the release | 21 |
| Discover: several artists with the same name | 27 |
| Discover: albums that are incomplete, in the Inbox or downloading | 24 |
| A finished task, with or without problems; short messages; loading; errors; no results; no slskd key | 39 |
| Phone and light theme of the first screens | Album 15, Inbox 19, Discover 24, Choose a match 21, Spectrum 33, Needs attention 34, Settings 32, Tools 28, Log 35, empty screens 36 to 38. Library is in Figma |
