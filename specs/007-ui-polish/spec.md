# Feature Specification: UI polish

**Status**: Built, from the plan of 2026-12-25

**Input**: "i like the current ui but i feel there are too little icons and cool animations. no slop. actual good icons and animations"

The findings come from a scan of every section, measurements with 3000 made-up albums, and research on motion and icons.

## Rules

- An icon stands beside its label. One action has one icon on every page (`ACTIONS` in `page.js`). None on headings, tabs, "Close" or "It's fine".
- Motion shows what changed. 120 to 260 ms, out faster than in, never in the way of a click, and none with reduced motion.
- A redraw changes only what differs (`renew` in `page.js`). So animations do not start again, and the focus stays.

## Built

1. **Fixes**: text of rows in windows under 1000 px; the way back in Library; "Congo - Kinshasa" for a CD; months in small letters; progress of a task hidden by the queue; a first load that fails; fields, buttons and notes on phones.
2. **Speed**: smaller redraws; "Needs attention" begins with 200 rows; large groups skip the covers that are off the screen; placeholders in the shape of the page; a sign in the pressed button while tunedex answers.
3. **Icons**: actions, tools, menus, states, and pictures for artists, songs and files that have none.
4. **Motion**: cover to album and back; bars of the playing song; player, lyrics, dialogs, menus, log and notices; marks of tabs and sections; rows that are taken off; progress bars; covers that fade in once.
5. **Pages**: one filled button for each list; rows of "Needs attention" lead to their album; count of a search; tick on chosen releases; Download and Save stay in view; keys deleted at their field; "Best match"; focus ring in the light theme; focus on the album that was opened.
6. **Small features**: play button on covers; search in "Needs attention"; Undo for downloads taken off the list.

## Found, not built

- The line "Some buttons are grey" still moves the page down when a task starts.
- On phones "Save" does not stay in view, as the bars at the bottom change their height. "Unsaved changes" is said beside it.
- Tabs that do not fit on a phone are cut without a sign that there is more.
- The reason for "Suspect" is in a tooltip, which touch and keyboard miss. The notice above the songs gives it.
- "Compare": "Switch" does not say which file comes next.
- "Get tags" of all albums and similar long tasks show their progress only in the side box.
- The position in the player moves about four times a second, not smoothly.
- Covers are at most 360 px, so the large one may be soft on a high-density screen.

## Rejected

Staggered cards, hover zoom, glows, gradients, blur, colors from covers, bounce, parallax, numbers that count up, icons in colored squares, "sparkles". Motion for its own sake, or on what one does all day.
