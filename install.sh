#!/bin/sh
# Install the `groovedex` and `beet` commands with uv, from this checkout in
# editable mode. Run it after every update: a `git pull` does not install new packages.
set -eu

repo=$(cd "$(dirname "$0")" && pwd)
bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"

if ! command -v uv >/dev/null 2>&1; then
    echo "uv is required: https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 1
fi
config="${XDG_CONFIG_HOME:-$HOME/.config}"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
# Up to 0.5 the name was tunedex. Its folders move below: not under a program that writes in them, nor over newer ones.
for folder in "$config" "$data"; do
    [ -d "$folder/tunedex" ] || continue
    if [ -e "$folder/groovedex" ]; then
        echo "Both $folder/tunedex and $folder/groovedex exist. Keep the right one, then run this again." >&2
        exit 1
    fi
    if running=$(pgrep -af '/bin/tunedex( |$)|from tunedex'); then
        printf 'Stop tunedex first, then run this again:\n%s\n' "$running" >&2
        exit 1
    fi
done
# The tested versions: `uv tool install` does not read uv.lock.
versions=$(mktemp)
trap 'rm -f "$versions"' EXIT
uv export --quiet --frozen --project "$repo" --no-dev --no-emit-project --no-hashes --output-file "$versions" >/dev/null
install() {
    # `beet` comes from the same environment, so it can load groovedex's beets plugins.
    uv tool install --force --editable "$repo" --with-executables-from beets --constraints "$versions"
}
install
# Earlier installs, only now that the new one works: a separate beets tool and tunedex, which take `beet` with them, and a script.
for old in beets tunedex; do
    if uv tool list 2>/dev/null | grep -q "^$old "; then
        uv tool uninstall "$old"
        install
    fi
done
[ ! -L "$bin_dir/organize-music" ] || rm "$bin_dir/organize-music"
units="$config/systemd/user"
timer=
if [ -e "$units/tunedex-auto.timer" ]; then
    if systemctl --user is-enabled --quiet tunedex-auto.timer; then
        timer=on
        systemctl --user disable --now tunedex-auto.timer
    fi
    rm -f "$units/tunedex-auto.timer" "$units/tunedex-auto.service"
fi
for folder in "$config" "$data"; do
    [ -d "$folder/tunedex" ] || continue
    mv "$folder/tunedex" "$folder/groovedex"
    echo "Moved: $folder/tunedex to $folder/groovedex"
done
# The settings of beets hold whole paths.
for file in "$data"/groovedex/beets-*.yaml; do
    [ ! -e "$file" ] || sed -i 's|/tunedex/beets-|/groovedex/beets-|g' "$file"
done
[ -z "$timer" ] || "$bin_dir/groovedex" auto --on
echo "Installed: groovedex and beet in $bin_dir"

[ -e "$config/groovedex/config.toml" ] || echo "Next: groovedex setup"

for tool in ffmpeg flac; do
    command -v "$tool" >/dev/null 2>&1 || echo "Warning: $tool not found (needed for ReplayGain and groovedex check)." >&2
done
case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *) echo "Warning: $bin_dir is not on your PATH." >&2 ;;
esac
