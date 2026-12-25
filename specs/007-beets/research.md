# Research: 007

Tried on 2026-12-25 with beets 2.15.0 in a throwaway library, unless it says otherwise.

1. **Marks and edits: fields of the song in the database.** *Tried*: `import -L` (a rematch) keeps them; an upgrade loses them, as the better file is a new song.
   *Decision*: `rating`, `favorite`, `edited`, `source_path` are flexible fields, and `quality_upgrade` hands them to the new song. A restore makes a new song too: the record of `.replaced` keeps them (read in `replaced.py`, not tried).
   *Why*: they follow the song, and `tunedex backup` has them. *Else*: a file beside the database, by path: every move would have to change it.
2. **Edits against new tags.** `mbsync` writes all fields of the release and has no list of exceptions. *Decision*: `edited` holds each field with the new and the earlier value; after `mbsync` and a rematch, tunedex sets them again.
   A stop between the two loses nothing: the next run sets them. *Else*: change what MusicBrainz answered in an event: the event does not know the song.
3. **One place for names and types.** *Tried*: `plays:4..` finds nothing while `plays` has no type, without an error; with `Item._types` set it works, also for sorting. The page opens the library without plugins. *Decision*: `fields.py` has the types;
   the plugins and `open_library` take them from there. Internal to beets, so a test fails loudly when it changes.
4. **Search.** *Tried*: an unknown field finds nothing and gives no error; `year:abc`, an open quotation mark and a wrong expression raise `InvalidQueryError`; `album` queries do not see our own fields. *Decision*: always ask for songs and show their albums.
   Check the names first against the known ones, and offer the nearest (`difflib`). Text without `field:`, a comma or a sort sign stays in the browser as today.
5. **Rules in the playlist file.** *Decision*: a line `#TUNEDEX:rule QUERY` in the M3U8 beside `#TUNEDEX:smart`. *Why*: no new record; "delete the file to end it" stays true; the phone copy leaves such lines out already. *Else*: a record of rules: two truths.
6. **Playlists that follow.** Playlists from Spotify have no mark of ours, so tunedex cannot tell them from the person's. *Decision*: change only lines that name a file which tunedex has just moved, in every playlist of the library folder. Never remove a line, except in smart ones.
   This differs from the first text in `BUGS.md`, as a removal can be undone. *Else*: beets' `playlist` plugin: it leaves `#EXTINF` lines behind, and does not see changes without beets.
7. **Reasons of a match.** `Distance.items()` gives each reason with its share, `distance.tracks` those of each song. Reasons and shares go into the record as they are; the page has the words.
8. **Facts from the folder.** Labels and catalogue numbers in *tags* of downloads are often wrong (`config.py`). *Decision*: name of the folder and small text files only, and only to order releases whose scores are within 2 points. Not in `make_config`, so imports cannot change.
   `prefer_country` and `prefer_original` work there too, not through `match.preferred`, which would move scores near the limit of 90%.
9. **Covers.** *Tried*: with the plugins loaded in this process, as `matches.find` does, each source of `fetchart` lists its candidates (Cover Art Archive 2.6 s, iTunes 0.3 s, Deezer 0.7 s), without a change. *Decision*: list them ourselves; set one with `Album.set_art` and `embedart`.
   The server fetches the small pictures, and only for addresses that it listed: the page may load from a few hosts only.
10. **Plays.** ListenBrainz gives up to 1000 listens each time, newest first, before a time (`max_ts`), without a token. *Decision*: read back to the last known one, and keep sums by recording, or by artist and title, in a record. So a song imported later has its earlier plays.
    `lbimport` of beets is not used: it takes part of a title for a match. Matching: the recording ID, then `playlist.match`, without its "close title".
11. **Broad genres.** `genres-tree.yaml` of beets is a local file of 16 KB. Read it, no network. Not found there: it is its own broad genre.
12. **Country of the artist.** *Tried*: MusicBrainz sends it with each release, inside the artist. `more_tags` keeps it, with no request more. Albums that are here get it with "Get tags".
13. **Same chance for each artist**: `beetsplug.random.random_objs`, imported. It takes minutes too.
14. **Sound that changed.** A FLAC file holds the MD5 of its sound: read at once. For others, `ffmpeg -c copy -f md5`. A record keeps it with the date on which the song came into the library: another date means tunedex exchanged it. A restore keeps that date, so it makes a new sum itself. Lyrics, tags and covers do not change it.
15. **Damaged songs before the import.** `check.decode_error` on the folders that are ready, before beets starts. The check after the import stays, as it looks at the copy. For FLAC it takes a few seconds for each album.
16. **Booklets and logs.** *Tried*: beets-filetote 1.4.0 ends the import with "Device does not support reflinks" on a disk without them, as our `reflink: auto` is no plain copy for it. *Decision*: a small plugin, `keep_extras`: `.pdf .log .cue .txt .m3u .jpg .png` in folders named scans, artwork or booklet,
    and the first four beside the songs. Our own removals and restores have to know them anyway.
17. **Zip.** `zipfile` of Python, into a folder of tunedex, not beside the zip. Before: at most 2000 files and 10 GB, and room on the disk; no encryption. Only audio, pictures and the kinds of 16. The folder goes when the import ended. beets' own archive import has no limit.
18. **Loose songs.** beets takes the path of one file as an album with one song (read in its source, not tried). *Decision*: that, so each song keeps an album, on which much code relies. No "singletons". *First step of the task*: try it; if it fails, a folder of links in the place of 17.
19. **Songs of several albums in a folder**: `import.group_albums`, as an option of one folder.
20. **Music servers.** The five plugins of beets act after a change by beets, and miss those that tunedex makes itself. *Decision*: load the one plugin with settings in memory, and call its own update once at the end of a task. Jellyfin speaks the language of Emby: *not tried*, none is here.
21. **AcoustID and the MusicBrainz collection**: `beet submit` for songs with a recording ID only, with `write: no`; `beet mbupdate`. The collection belongs to the person's account, so MusicBrainz wants a login. It takes a token from the Applications page of the account in place of the password, in the field `pass` of beets (its documentation, not tried). This login is deprecated and ends in August 2027. *Else*: OAuth, which beets lacks: code of our own, for one button. The settings go through a temporary file that only this user can read.
22. **Translation**: the class `Translator` of beets, in the server, on request. Answers are kept as those of MusicBrainz.
23. **Back covers**: the Cover Art Archive, without a key. Artists' pictures: `discography.picture` has them already. Both tell another service what is in the library, so the first needs a press and the second a setting. So fanart.tv and its key are not needed.
24. **Bandcamp and Discogs.** beetcamp 0.26.0 (GPL-2.0) loads beside our plugins (tried); python3-discogs-client 2.11 (BSD). *Decision*: only with "Ask Bandcamp too" and "Ask Discogs too" in "Choose a match", never in `import --auto`. Not tried with a real album.
