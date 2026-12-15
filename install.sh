#!/bin/sh
# Install `tunedex` as a command: beets (with the plugins the script
# uses) through uv, and a link in ~/.local/bin to this checkout, so a
# `git pull` updates the command too.
set -eu

repo=$(cd "$(dirname "$0")" && pwd)
bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"

if ! command -v uv >/dev/null 2>&1; then
    echo "uv is required: https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 1
fi
uv tool install --upgrade 'beets[lyrics,chroma,lastgenre,reflink]==2.15.0'

chmod +x "$repo/tunedex.py"
mkdir -p "$bin_dir"
ln -sfn "$repo/tunedex.py" "$bin_dir/tunedex"
# The command's former name.
[ -L "$bin_dir/organize-music" ] && rm "$bin_dir/organize-music"
echo "Installed: $bin_dir/tunedex -> $repo/tunedex.py"

for tool in ffmpeg flac; do
    command -v "$tool" >/dev/null 2>&1 || echo "Warning: $tool not found (needed for ReplayGain and tunedex check)." >&2
done
case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *) echo "Warning: $bin_dir is not on your PATH." >&2 ;;
esac
