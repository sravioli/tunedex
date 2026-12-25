# Research: Discover new music

All services were asked on 2026-12-24, with well-known artists and never with the library of the person.

## 1. How to find new releases

- **Decision**: MusicBrainz' search for release groups: `arid:(ID OR ID ...) AND status:official AND primarytype:(album OR ep OR single) AND firstreleasedate:[FROM TO *]`,
  25 artists in one request, 100 results at a time. `discography.kind_of` then leaves out live albums, compilations and others.
- **Rationale**: one request for 25 artists instead of one or more for each. Tried with four artists: 25 releases with artist, date and kinds in one answer. A
  library of 500 artists needs 20 requests a day. The daily look can afford that.
- **Alternatives considered**: `discography.albums_by` for each artist: hundreds of requests for old albums every day. ListenBrainz' `fresh-releases`: only releases
  that its listeners know. A feed or an account at MusicBrainz: something to set up.
- **Dates**: they sort as text. `2026-12` is after `2026-11-20`, and before `2026-12-05`, so a month counts from its first day. A date with only a year is left out in our code.

## 2. When to look

- **Decision**: a day after the last whole look; an hour after one that failed. From `auto.run`, and from the thread of the page that repairs downloads.
- **Whole**: a look that got an answer for every artist, of at least one. Looks before the first whole one tell nothing: else the first import would bring a list of all that is not new.
- **Rationale**: both run already. A second timer would be one more thing to turn on and off.
- **The saved list of albums of an artist** is up to 30 days old and would not have the new album: "not an album of" would refuse its download. So a new find sets the time
  of that list back. It stays as the answer if MusicBrainz is off.

## 3. Which artists fit

- **Decision**: the artists of the library take turns.
  1. For each artist of the library, each similar one gets `score / sqrt(listeners)`, divided by the highest of these values: its fit, from 0 to 1.
  2. Left out are: artists of the library; hidden ones; those with an unknown number of listeners; those whose score is a fifth of their listeners or more; and
     names that contain the name of the artist of the library as whole words ("Miles Davis Quintet", but not Slowdive for an owner of Low).
  3. Each artist of the library starts with the weight `log2(1 + albums)`. The highest weight times fit is the next suggestion, and that artist's weight is halved. So the
     others come next. Equal values: the smaller ID, so that the order is always the same.
  4. The reason is the artist whose turn it was, and then up to two others with a fit of at least 0.5.
- **Rationale**: tried with six made-up libraries of well-known artists, in a debate with a second reviewer. The sum of the similarities, raw or as a share, and the number of
  matching artists all gave The Beatles, U2 and Queen, whatever the library was: famous artists are in every list. With turns, an owner of Tool, Karnivool, MF DOOM and Dua Lipa gets A Perfect
  Circle, Leprous, MF Grimm and Ariana Grande: each taste has its share, and the reason is true.
- **The square root** takes back the advantage of the famous. The whole number instead of its root brought side projects up.
- **A fifth of the listeners**: such artists are mostly guests on the same albums (Rapsody and Ronald Isley with Kendrick Lamar). At two fifths and at half, guests came back. The
  price: SZA and Travis Scott are left out too for an owner of Kendrick Lamar alone.
- **Alternatives considered**: diminishing shares of a sum (my first proposal): overlap still won. A lowest number of listeners: it removes good small bands.
- **Known limits**: ListenBrainz counts few listeners for recent artists, so they are favored a little. Another name of the same person stays (King Geedorah for MF DOOM).
  With 30 or more artists, 20 places are one for each, and big names come back. The constants were judged by eye.

## 4. The number of requests to ListenBrainz

- **Decision**: one artist at a time, one after the other, 20 seconds of patience, saved for 30 days. The 50 artists with the most albums. After the first failed connection only
  saved answers count. An answer with an error, 429 included, is a failure for that one artist.
- **Rationale**: asked together, two artists shared one limit: 165 answers for one and 35 for the other. One request took about a second: 11 artists, with two
  requests each, take half a minute. Fifty times 20 seconds of waiting for a dead server would not.
- The service is in the "labs" of ListenBrainz: it may change without notice. So nothing else depends on it (FR-016).
- **Their rules**: one request a second, and a `User-Agent` that names the program. groovedex keeps both.

## 5. The most played albums

- **Decision**: not shown. "Show albums" and "Listen" say where to start.
- **Rationale**: the planned request, `popularity/top-release-groups-for-artist`, answers 401 without a personal token since December 2026 ("Due to bad actors and AI scrapers"). For some
  artists an older answer still came, but groovedex does not go around the rule. The similar artists and the numbers of listeners need no token.
- **When it changes**: with a token of the person (see DECISIONS.md, 1), it can come back.

## 6. Previews

- **Decision**: the Deezer link that MusicBrainz has for the artist (type "free streaming"), then `api.deezer.com/artist/ID/top?limit=10`. The first five songs with a
  preview whose artist is that ID.
- **Rationale**: an exact ID, no key, 30 seconds of MP3 that every browser plays. The answer about the links is the one that the artist's picture needs already. A search
  by name would play a namesake, which Principle VI forbids.
- **The addresses expire** after some minutes. So they are asked for at each press, and not saved.
- **Alternatives considered**: Spotify: a key, and no previews for new apps. YouTube: a player and trackers of its own.

## 7. Playlists from ListenBrainz

- **Decision**: `user/NAME/playlists/createdfor`, then each playlist by its ID. Of each kind (`source_patch`) the newest, if it has an expiry that is not past. The name is
  the kind in words: `weekly-exploration` becomes "Weekly Exploration". The title has the name of the person and the week in it, so it would make a new file each week.
- **Rationale**: the list has all since the account exists, 46 for the one tried. Those with an expiry are the daily and weekly ones. The yearly "Top Discoveries" have none.
- **Names of files**: the kind comes from outside: only its letters, digits and hyphens count.
- **Artists of a song**: the separate names in the answer, not the whole credit. "A feat. B" would not match a song that is tagged "A".
- **Matching**: each song has the ID of its recording, as all 719 songs of the library do. The same song on another edition often has another recording, so
  today's rules follow.
- **No token** (2026-12-25): both requests answered without one, and their documentation calls these playlists public. `validate-token` gave the browser check, with a token too, so one would not
  help. That check may come back for the playlists: then the command says so and ends with code 1.
- **Own files**: a comment line in the M3U8. A list of names in a file beside the database would say yes to a file that the person put there later.

## 8. Without the job of the page

- **Decision**: "Find new artists", "Look now" and the daily look run their command with `call`, as the match search does.
- **Rationale**: the job runs one task at a time. An import of an hour must not stop a look that changes no music. The playlists are a job: they write into the library.
- The lock of `discover.json` is held only while the file is read and written, not during requests.
