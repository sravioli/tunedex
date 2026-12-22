# Where the page and the mockups differ

All mockups are built: 1 to 14 are in the Figma file "tunedex redesign", 15 to 39 in
`mockups/index.html` (open it in a browser).

## Waits for a mockup

| Feature | Until then |
|---|---|
| Turn the automatic import on and off, and see what it did | `tunedex auto` |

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
