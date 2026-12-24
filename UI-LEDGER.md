# Where the page and the mockups differ

Mockups 1 to 14 are in the Figma file "tunedex redesign", 15 to 41 in `mockups/index.html` (open it
in a browser). All are built. Add new ones here.

## Differences

| Mockup | The page | Why |
|---|---|---|
| 5 Inbox: "Downloaded and checked for viruses" | "In your source folders" | tunedex does not know this for every folder |
| 5 Inbox: score of the best match | Not shown | It is known only after "Choose a match" |
| 5 Inbox: "Skip" | "Remove from the list" and "Delete the files", in a menu; "Hidden by you" brings a folder back | Asked for later: "Skip" was gone after a reload |
| Inbox: imports wait in the queue, under "Importing" | In the page, without a mockup | Asked for later |
| 20 Import options | Also "Keep for the next import" | So that the options work for one folder or a chosen match too |
| 15 Album: titles of the missing songs | Only if there is one known title for each gap | The list of missing songs has no track numbers |
| 29 Duplicates: which albums are ticked | Not the ones that are incomplete, differ in quality or version, or have songs of their own. They are in the list with the reason | They need a decision |
| 29 Duplicates: the list | Gone when tunedex stops | It is found again in Tools |
| 40 Inbox: when a folder that found no match was tried | Only when it is tried again | tunedex records one time for all folders |
| 41 Automatic imports | Only those since this version | Older ones were not recorded |
| Inbox: "Importing", a bar for each album | In the page, without a mockup | Asked for later; it uses the parts of "On the way" |
| Inbox, Settings, Duplicates, matches: a line that says why buttons are grey | In the page, without a mockup | tunedex does one task at a time, and that was not evident |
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
| Player for songs and previews, above the box of the task | In the page, without a mockup | Asked for later. It is the browser's own player, so the keyboard and a screen reader can use it |
| "Play" on albums, songs, suspect songs and replaced files; "Compare" on replaced files | In the page, without a mockup | Asked for later. "Is this song fine?" and "Delete for good" could not be answered by ear |
| Settings: "Phone"; Tools: "Copy for the phone", "Smart playlists", "Playlists from ListenBrainz" | In the page, without a mockup | Asked for later. They use the parts of Settings and Tools |
