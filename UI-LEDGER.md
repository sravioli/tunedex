# Where the page and the mockups differ

Mockups 1 to 14 are in the Figma file "groovedex redesign", 15 to 41 in `mockups/index.html` (open it
in a browser). All are built. Add new ones here.

## Differences

| Mockup | The page | Why |
|---|---|---|
| 5 Inbox: "Downloaded and checked for viruses" | "In your source folders" | groovedex does not know this for every folder |
| 5 Inbox: score of the best match | Not shown | It is known only after "Choose a match" |
| 5 Inbox: "Skip" | "Remove from the list" and "Delete the files", in a menu; "Hidden by you" brings a folder back | Asked for later: "Skip" was gone after a reload |
| Inbox: imports wait in the queue, under "Importing" | In the page, without a mockup | Asked for later |
| 20 Import options | Also "Keep for the next import" | So that the options work for one folder or a chosen match too |
| 15 Album: titles of the missing songs | Only if there is one known title for each gap | The list of missing songs has no track numbers |
| 29 Duplicates: which albums are ticked | Not the ones that are incomplete, differ in quality or version, or have songs of their own. They are in the list with the reason | They need a decision |
| 29 Duplicates: the list | Gone when groovedex stops | It is found again in Maintenance |
| 40 Inbox: when a folder that found no match was tried | Only when it is tried again | groovedex records one time for all folders |
| 41 Automatic imports | "Past imports": those since this version, and those started on the page until groovedex stops | Older ones were not recorded. What an import did was only in the log |
| Maintenance: "Check of the library" and "Comparison"; Playlists: "Playlists from ListenBrainz", each a page like "Duplicate albums" | In the page, without a mockup | Asked for later. The results were only in the log, which the next task replaces |
| Inbox: "Importing", a bar for each album | In the page, without a mockup | Asked for later; it uses the parts of "On the way" |
| Inbox, Settings, Duplicates, matches: a line that says why buttons are grey | In the page, without a mockup | groovedex does one task at a time, and that was not evident |
| Inbox: "Not found yet"; "Buy" with Qobuz and Bandcamp | In the page, without a mockup | Asked for later |
| "Stop all" | Asks first if downloads wait | It drops them |
| Errors | Stay until closed | They were gone before one could read them |
| Side box: "Show problems", also for imports and downloads | In the page, without a mockup | Asked for later: "Finished with problems" did not say which |
| Inbox: "Did not start" | In the page, without a mockup | A task of the queue that cannot start after a restart was dropped without a word |
| "Stop at once", after "Stop" | In the page, without a mockup | A task that hangs could not be ended. It asks first, as a file may stay incomplete |
| Counts in the sections and tabs: grey | The color of their link | Grey on grey was too weak to read in the chosen one |
| Names of buttons | A screen reader also hears the album, song or tool | "Import" ten times in a row says nothing. The page looks the same |
| Album and "Needs attention": "Find missing songs" | In the page, without a mockup | Without the titles there is no download button, and the notice sent the person to another page |
| Setup screen, while no library is set | In the page, without a mockup | The first start needed a terminal. It uses the parts of Settings |
| Discover before a search: "New from your artists", "Artists you may like", "Hidden by you" | In the page, without a mockup | Asked for later. It was empty until a search. It uses the parts of the Inbox |
| Player for songs and previews: a bar at the bottom, on a phone above the sections | In the page, without a mockup | Asked for later, after the example of Spotify. It is for checking files by ear, so it has no queue, no shuffle and no history |
| Playlists: "Check a playlist from Spotify", a page of its own like "Duplicate albums", in place of "Playlist from Spotify" | In the page, without a mockup | Asked for later. The question is mostly which songs are there; the playlist file is only made on request |
| Lyrics that follow the song, in place of the section | In the page, without a mockup | Asked for later. Wrong or late lyrics are found only with the song |
| The number of a song is its play button; without a pointer the button always shows | In the page, without a mockup | Asked for later, as in Spotify |
| Space bar: plays and pauses, whatever has the focus | In the page | Asked for later. Enter still presses a button; in a text field and on a tick box the space bar does what it always does |
| "Play" on albums, songs, suspect songs, replaced files and folders in the Inbox; "Compare" on replaced files | In the page, without a mockup | Asked for later. "Is this song fine?" and "Delete for good" could not be answered by ear |
| Settings: "Phone"; Maintenance: "Copy for the phone"; Playlists: "Smart playlists", "Playlists from ListenBrainz" | In the page, without a mockup | Asked for later. They use the parts of Settings and of the tools |
| "Choose a match": points lost, why a release is higher, "MusicBrainz lacks it?"; Settings: "Preferred editions" | In the page, without a mockup | Asked for later. A score alone did not say what is wrong, and there was no way on without a release |
| Settings: tabs "Tools" and "Files made here" | Library has "Maintenance", and "Playlists" is a section. Each holds the files that it makes | Asked for later: Settings held everything that had no other place |
| Inbox: "Other folders", "Downloads that you took off the list"; Maintenance: "Restore a backup from a file"; checked playlist: "Name of the playlist" | In the page, without a mockup | Asked for later: these needed the terminal |
| Shop links beside downloads; "Check slskd", "Programs" and the version in Settings; folder paths in the Inbox; notes for a library folder that is not there and missing songs that nobody looked for | In the page, without a mockup | Asked for later: `groovedex status` and the setup said these already |
| An icon on each action, tool and state, all from Lucide | In the page, without a mockup | Asked for later. The list is `ACTIONS` in `page.js`: one action has one icon everywhere. Headings, tabs, "Close" and "It's fine" have none |
| Motion: the cover opens its album, bars on the playing song, the mark of a tab slides, rows close, dialogs and the player come in | In the page, without a mockup | Asked for later. It only shows what changed, takes 120 to 260 ms, and is off with reduced motion. In Firefox things close at once |
| One filled button for each list, menus at the end of a row, a play button on covers, a search in "Needs attention", "Unsaved changes" in Settings | In the page, without a mockup | Asked for later. A filled button in each row led nowhere |
| Under the pointer: covers darken and their play button rises, rows light up, the icons of "Download" and "Look now" move | In the page, without a mockup | Asked for later. 120 to 300 ms, without movement with reduced motion. A row that leads to an album opens it wherever it is pressed |
| Every mockup: only "groovedex" above the sections; nothing at the top of a phone | A button beside it switches between light and dark. On a phone, both are in a bar at the top | Asked for later: the page could only follow the computer |
| Album: "Edit", "Change cover", a menu with stars and the heart at the title and each song; Library: "Most stars first"; Maintenance: "Find covers", "Tags changed elsewhere"; covers under "Replaced files" | In the page, without a mockup | Asked for later (007, story 5). One menu for stars and heart keeps the rows narrow on a phone. Its button shows a star with the number, and the heart, and no arrow: there is one in each row |
| Album: credits, links and more facts beside the songs, and "Show all tags"; Library: a search by field with its songs, the filter for kinds of albums, "Group by country" and "Numbers" | In the page, without a mockup | Asked for later: groovedex knew these, but did not show them. They use the parts of the album, the tools and the lists. While a new search runs, what the last one found stays |
| Inbox: "Damaged" with "Import anyway"; Maintenance: "Clean up leftover files"; "Check of the library": "The sound has changed", "Leftover files" | In the page, without a mockup | Asked for later. They use the parts of "Needs your choice" and of the tools. The row of a changed song opens its album |
| Library: "?" with examples of searches, "Shuffle", "Save as playlist", "Group by broad genre"; Playlists: "A mix", "Playlists that follow a search"; Settings: "Only songs that fit" for the phone | In the page, without a mockup | Asked for later (007, story 4). They use the menu, the tools and the lists |
| Playlists: "Update plays"; Library: "Most played first", the plays of songs and albums | In the page, without a mockup | Asked for later (007, story 6) |
| Settings: "Music server" with "Ask it now"; a line in the box of a task for what went wrong beside it | In the page, without a mockup | Asked for later (007, story 9). It uses the parts of Settings and of the tasks |
| Album: "Open in player" and "Show back cover and booklet" in "More"; Library: a round picture of the artist at each group; Settings: "Other services" | In the page, without a mockup | Asked for later (007, story 9). The booklet uses the grid of "Change cover" |
| Discover: tabs "For you" and "Albums you lack" | In the page, without a mockup | Asked for later (007, story 9). It uses the parts of the tools and the lists |
| Maintenance: "Share", with a question before anything is sent | In the page, without a mockup | Asked for later (007, story 9). It uses the parts of the tools |
| Playlists: "From a concert", with its songs on a page like that of ListenBrainz | In the page, without a mockup | Asked for later (007, story 9) |
| Lyrics: "Translate", with the translation under each line | In the page, without a mockup | Asked for later (007, story 9). Only there if a key is set |
| Choose a match: "Ask Bandcamp too" and "Ask Discogs too" under the list, and what such an album cannot do | In the page, without a mockup | Asked for later (007, story 9). Not in "Wrong match?": there only MusicBrainz releases work |
| Inbox: rows for zips and loose songs, "Import by the album tags"; album: "Files that came along", also under "Replaced files" | In the page, without a mockup | Asked for later (007, story 8). They use the rows of the Inbox and the facts of the album. "Import by the album tags" is rare, so it is in the menu at the end of the row |
