# Quickstart: check it

With a made-up library: an album of two songs, one of them long (`ffmpeg -f lavfi -i sine=d=600 -ar 192000 -sample_fmt s32`), and a replaced file made by importing a better copy.

1. Album, "Play": the first song within a second; jump to the middle; the second song follows. Go to Settings: it goes on.
2. "Play" on a song of the table, with Tab and Enter only. A screen reader (or `#live`) says the title.
3. Inbox, "Replaced files": "Compare", jump to the middle, "Switch": the same position, the other quality.
4. Rename the file of a song: "Play" says that it cannot be played.
5. `curl` with another `Host`, with `replaced=../../x`, with an ID that is not there: 403, 404, 404.
