# Where the page and the mockups differ

Mockups 1 to 14 are in the Figma file "tunedex redesign", 15 to 41 in `mockups/index.html` (open it
in a browser). 1 to 39 are built.

## Drawn, not built

| Feature | Mockup | Until then |
|---|---|---|
| The Inbox says that the automatic import is on, and when each folder is imported | 40 | The switch in Settings |
| What the automatic import did, with its log | 41 | The desktop notification; `journalctl --user -u tunedex-auto` |

Both need the server: the time of the last look, when each folder is due, and a record of each import.

## Differences

| Mockup | The page | Why |
|---|---|---|
| 5 Inbox: "Downloaded and checked for viruses" | "In your source folders" | tunedex does not know this for every folder |
| 5 Inbox: score of the best match | Not shown | It is known only after "Choose a match" |
| 5 Inbox: "Skip" | Hides the folder until the page is reloaded, with Undo | Nothing is saved |
| 20 Import options | Also "Keep for the next import" | So that the options work for one folder or a chosen match too |
| 15 Album: titles of the missing songs | Only if there is one known title for each gap | The list of missing songs has no track numbers |
| 29 Duplicates: which albums are ticked | Not the ones that differ in quality or version, or have songs of their own | They need a decision |
| 29 Duplicates: the list | Gone when tunedex stops | It is found again in Tools |
