# Quickstart: check it

With a made-up library of three songs (24 bit at 96 kHz with lyrics and a cover, 16 bit, an MP3) and settings of its own:

1. `groovedex config phone=DIR`, `groovedex phone -n`: numbers and size, no file. `groovedex phone`: three files; `ffprobe` shows Opus, tags, lyrics, cover; the MP3 has the same audio.
2. Again: nothing to do. `touch` one song, remove one album, import one: only these.
3. `groovedex config phone_quality=flac-16`: all but the MP3 are new; 16 bit, 48 kHz.
4. Ctrl+C in the middle: no `.tunedex-new`, only whole songs; again: it goes on.
5. `groovedex playlist --smart`: the files; import an album: they have its songs. In the copy the paths end with `.opus`.
6. With a phone: `groovedex phone --push`, and open Namida: songs, lyrics, covers, playlists.
