#!/bin/sh
# qBittorrent "Run external program on torrent finished":
#   /path/to/qbittorrent-hook.sh "%L" "%F"
# Imports torrents of the category in GROOVEDEX_CATEGORY (default: music) with --auto.
category=$1 content=$2
[ "$category" = "${GROOVEDEX_CATEGORY:-${TUNEDEX_CATEGORY:-music}}" ] || exit 0
log=${XDG_DATA_HOME:-$HOME/.local/share}/groovedex/hook.log
mkdir -p "$(dirname "$log")"
if [ ! -d "$content" ]; then
    # A single-file torrent: its parent is the download folder, which holds every other torrent too.
    echo "$(date '+%F %T') skipped $content: not a folder (single-file torrent); import it by hand" >>"$log"
    exit 0
fi
exec "$HOME/.local/bin/groovedex" import "$content" --auto --notify >>"$log" 2>&1
