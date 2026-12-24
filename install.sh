#!/bin/sh
# Install the `tunedex` and `beet` commands with uv, from this checkout in
# editable mode. Run it after every update: a `git pull` does not install new packages.
set -eu

repo=$(cd "$(dirname "$0")" && pwd)
bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"

if ! command -v uv >/dev/null 2>&1; then
    echo "uv is required: https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 1
fi
# The tested versions: `uv tool install` does not read uv.lock.
versions=$(mktemp)
trap 'rm -f "$versions"' EXIT
uv export --quiet --frozen --project "$repo" --no-dev --no-emit-project --no-hashes --output-file "$versions" >/dev/null
install() {
    # `beet` comes from the same environment, so it can load tunedex's beets plugins.
    uv tool install --force --editable "$repo" --with-executables-from beets --constraints "$versions"
}
install
# Earlier installs, only now that the new one works: a separate beets tool, which takes `beet` with it, and a script.
if uv tool list 2>/dev/null | grep -q '^beets '; then
    uv tool uninstall beets
    install
fi
[ ! -L "$bin_dir/organize-music" ] || rm "$bin_dir/organize-music"
echo "Installed: tunedex and beet in $bin_dir"

[ -e "${XDG_CONFIG_HOME:-$HOME/.config}/tunedex/config.toml" ] || echo "Next: tunedex setup"

for tool in ffmpeg flac; do
    command -v "$tool" >/dev/null 2>&1 || echo "Warning: $tool not found (needed for ReplayGain and tunedex check)." >&2
done
case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *) echo "Warning: $bin_dir is not on your PATH." >&2 ;;
esac
