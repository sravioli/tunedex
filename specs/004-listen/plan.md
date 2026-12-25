# Implementation Plan: Listen on the page

**Feature Directory**: `specs/004-listen` | **Date**: 2026-12-25 | **Spec**: [spec.md](./spec.md)

## Summary

One new address, `/audio`, gives the bytes of a song of the library or of a replaced file, in parts if the browser asks for parts. The player of 003, an `<audio>` outside
the part of the page that is redrawn, gets a list of songs instead of only previews, and a switch for two files.

## Technical Context

**Language/Version**: Python 3.11+, JavaScript without a build | **Dependencies**: none new | **Storage**: none | **Testing**: pytest, page.js in Node
**Constraints**: the server is `http.server` of the standard library, which knows no parts: that is written here. Files of 250 MB are not read into memory.

## Constitution Check

| Principle | Status | Reason |
|---|---|---|
| I. Music Is Never Lost | Pass | Files are only opened for reading |
| II. beets Is the Engine | Pass | The path of a song comes from the beets library |
| III. One Behavior for the CLI and the Page | Pass | Listening changes nothing, so it needs no command. Which file took the place of a replaced one is decided by `replaced.Tracks`, as before |
| IV. Tests | Pass | Tests first, without network |
| V. Simple First | Pass | The browser's own player and decoder. No conversion |
| VI. Accuracy First | Pass | "Compare" only where `Tracks.now` finds the song |

## Research

1. **Parts of a file.** *Decision*: one range, `bytes=A-B`, `bytes=A-` or `bytes=-N`: 206 with `Content-Range`. A range after the end: 416. Several ranges or something else: the whole
   file with 200, as the standard allows. *Why*: without parts a browser cannot jump. *Else*: a package for the server: too much for 15 lines.
2. **What the page may ask for.** *Decision*: `id`, the number of the song in the beets library, or `replaced`, the name as the page got it in `state.replaced`. Never a path: then
   there is nothing to check for `..`. The name of a replaced file has to be one of those that `replaced.files` finds. Requests of other websites are refused before that, as for all addresses.
3. **The kind of a file.** *Decision*: a table by the ending. The page sends `nosniff`, so the browser does not guess. *Known limit*: `.m4a` may hold AAC or ALAC. The browser finds out, and the page says it.
4. **Compare.** *Decision*: one `<audio>` that changes its source and goes to the old position when the new file is known to it. *Else*: two that run in step: no gap, but
   two buffers of 250 MB and drift. The gap is a fraction of a second.
5. **One connection for each song.** While a song is paused, its connection stays open and one thread waits. The server makes a thread for each request already, and they end with the program.

## Structure

```text
src/groovedex/ui.py            # `/audio`, `Site.audio_file`, parts, the policy, IDs of songs in the state
src/groovedex/page/page.js     # The player with a list and with two files, "Play", "Compare"
src/groovedex/page/index.html  # The switch, the quality, two icons
src/groovedex/page/page.css
tests/test_page.py, tests/test_accessibility.py
README.md, CHANGELOG.md, UI-LEDGER.md
```

## Design

**Server.** `Site.audio_file(query)` returns a `Path` inside the library or the folder of replaced files, or None, also for a number that is too large for the database. `Handler.audio(path)` opens it, takes the size from the open file, writes the headers and copies the part in blocks. It is opened before the headers: if that fails, 404.
After the headers, any `OSError` (the browser went away, the drive is gone) ends the connection without another word. `Cache-Control: no-store` as for data. `state` gets: `albums[].songs[].id`, `suspects[].item`, `replaced[].files[].now_id` (null without a song in the library).

**Page.** `player` becomes `{key, songs: [{title, artist, quality, url}], at, compare}`. `key` says whose button shows "Stop": an artist, an album or a comparison. The button
of one song looks at `songs[at]` instead. `play(key, songs, at)` starts, `playSong()` sets the source and redraws, `nextSong()` goes on and closes after the last one. `listen(artist)` of 003 takes the player at the press, as now, and a late answer is dropped. `closePlayer()` also calls
`load()`, which ends the connection. If the focus was on a button that goes: "Close" gives it to the page, "Next song" to the player. With
`compare`, `songs` has two entries, "Next song" is hidden, "Switch" goes to the other one, and after its end the player stays. Position and pause are
kept in `player` until the new file knows its length, so that two quick presses lose nothing.

**Buttons.** An album: "Play" beside its other buttons. A song in the table: a small button with an icon, named "Play: TITLE". A suspect song: "Play" in its row and in the note on its album.
A replaced file: "Play" and "Compare" in its row; for an album with one old file, in the row of the album. While its song plays, the button says "Stop".

**Later.** The player is a bar with controls of its own, on the same `<audio>`; the page needs a cover, lyrics and a small height, which the browser's player does not have. `/api/lyrics` takes the
same query as `/audio`; `formats.timed_lines` makes lines and words with their times of the text in the file. `followLyrics` runs while the lyrics are open and the song plays, by `requestAnimationFrame`. A folder that waits: `/api/songs` lists it, `Site.waiting_folder` guards it, as for its cover.

**Failure.** The `error` of `<audio>` closes the player. The page then asks for `/api/job`: if groovedex does not answer, it says that. Else it names the song.
