#!/bin/sh
# Install the `tunedex` and `beet` commands with uv, from this checkout in
# editable mode: a `git pull` updates the commands too.
set -eu

repo=$(cd "$(dirname "$0")" && pwd)
bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"

if ! command -v uv >/dev/null 2>&1; then
    echo "uv is required: https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 1
fi
# Earlier installs: a separate beets tool (it would own `beet`) and symlinks to the script.
uv tool list 2>/dev/null | grep -q '^beets ' && uv tool uninstall beets
for old in tunedex organize-music; do
    [ -L "$bin_dir/$old" ] && rm "$bin_dir/$old"
done
# `beet` comes from the same environment, so it can load tunedex's beets plugins.
uv tool install --force --editable "$repo" --with-executables-from beets
echo "Installed: tunedex and beet in $bin_dir"

for tool in ffmpeg flac; do
    command -v "$tool" >/dev/null 2>&1 || echo "Warning: $tool not found (needed for ReplayGain and tunedex check)." >&2
done
case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *) echo "Warning: $bin_dir is not on your PATH." >&2 ;;
esac
