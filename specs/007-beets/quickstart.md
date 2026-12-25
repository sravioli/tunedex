# Quickstart: check it

Always with a made-up library and settings of its own (`XDG_CONFIG_HOME`, `XDG_DATA_HOME`): `uv run groovedex ui --port 0 --no-browser`. First `uv run pytest` and `uv run ruff check .`.

| Story | Do | Expect |
|---|---|---|
| 1 | Smart playlists and one from a CSV; `album rematch`, then `album remove`, then `replaced --restore` | After each, every line of the smart ones is a file; the other one names the song again after the restore |
| 2 | Open an album, press a producer | All songs of that person. `stats` says the same numbers as the page |
| 3 | `album matches` for a CD of 1995 with a folder named "2009 Vinyl" | Reasons in the record and in words on the page; the order changes only between near scores |
| 4 | Search `yera:1995`, then `year:1990..1999`; save it; import a song of 1995 | "Did you mean year?"; then a list; then the song is in the playlist |
| 5 | Edit a title and give stars; `tags`; rematch; import a better copy; `import --force`; remove and restore. Change a cover and restore the old one | Title and stars stay each time; the old cover is back. "Take back" gives the old one |
| 6 | `listens` with recorded answers, stopped halfway, then again | The same sums as in one go |
| 7 | Put `notes.txt` in the library; cut an MP3 in a source; exchange a song | `check` warns of the leftover and the exchanged song; the import skips the folder as `damaged` and names the song |
| 8 | A zip, a loose song, a folder with a log | In the Inbox. The zip is the same after the import; the log is beside the songs |
| 9 | A stand-in for a server that is off | The import has the code 0, with a note `server` |

By hand, as no test can: Namida or another player with a rule playlist; a real Navidrome, Jellyfin or Plex; one real submission to AcoustID.
