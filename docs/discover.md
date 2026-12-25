# Discover

tunedex lists new releases of your artists, and suggests other artists. It downloads none of them by itself. To get an
album, see [Soulseek](soulseek.md#whole-albums).

## New releases

`tunedex new` lists the albums, EPs and singles that you lack from the artists of your library: those of the last 90
days, and announced ones. It leaves out live albums, compilations, and singles whose songs you have already. On the
page, Discover shows the list before a search.

`tunedex auto` and the open page look once a day, and a desktop notification tells you what is new.

## New artists

`tunedex discover`, or "Find artists" on the page, asks ListenBrainz which artists people hear together with yours.
"Listen" plays up to five previews of 30 seconds.

Your artists take turns, those with the most albums first, so that each part of your taste gets its share. tunedex keeps
the answers for 30 days.

## What these features send

| Service      | What it gets                                                                 | When                                                      |
| ------------ | ---------------------------------------------------------------------------- | --------------------------------------------------------- |
| MusicBrainz  | The IDs of your artists                                                      | Once a day, and with `tunedex new` or "Look now"          |
| ListenBrainz | The IDs of up to 50 of your artists, and of those that people hear with them | Only with `tunedex discover` or the button                |
| ListenBrainz | Your name there                                                              | Only with `tunedex playlist --listenbrainz` or its button |
| Deezer       | The ID of one artist. Your browser gets the preview from there               | Only with "Listen"                                        |
