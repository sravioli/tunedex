#!/bin/sh
# qBittorrent "Run external program on torrent finished":
#   /path/to/qbittorrent-hook.sh "%L" "%F"
# Imports torrents of the category in TUNEDEX_CATEGORY (default: music) with --auto.
category=$1 content=$2
[ "$category" = "${TUNEDEX_CATEGORY:-music}" ] || exit 0
log=${XDG_DATA_HOME:-$HOME/.local/share}/tunedex/hook.log
mkdir -p "$(dirname "$log")"
exec "$HOME/.local/bin/tunedex" import "$content" --auto >>"$log" 2>&1
