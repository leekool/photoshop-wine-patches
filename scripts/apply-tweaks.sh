#!/usr/bin/env bash
# apply all known-good tweaks to the photoshop wineprefix.
# safe to re-run: wine reg import overwrites existing values, patch scripts
# are idempotent and check for already-applied markers
#
# flow:
#   1. kill wine
#   2. import every reg/*.reg
#   3. run every scripts/patch_*.py (binary + file patches)
#   4. disable the com.adobe.ccx.start CEP panel (unless --keep-ccx-start)
#
# usage:
#   apply-tweaks.sh                   apply everything (default)
#   apply-tweaks.sh --keep-ccx-start  skip the ccx-start disable step

set -euo pipefail

KEEP_CCX_START=0
for arg in "$@"; do
    case "$arg" in
        --keep-ccx-start) KEEP_CCX_START=1 ;;
        *) echo "unknown arg: $arg" >&2; exit 1 ;;
    esac
done

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PFX="${WINEPREFIX:-$HOME/.wine-photoshop-pge}"
WINE="${WINE_BIN:-$HOME/.local/share/wine-phials/bleeding-edge-local/files/bin-wow64/wine}"

if [[ ! -d "$PFX" ]]; then
    echo "error: WINEPREFIX $PFX not found" >&2
    exit 1
fi
if [[ ! -x "$WINE" ]]; then
    echo "error: wine binary $WINE not found or not executable" >&2
    exit 1
fi

# kill any running wineserver so changes take effect immediately
pkill -9 -f Photoshop.exe 2>/dev/null || true
pgrep -x wineserver | xargs -r kill -9 2>/dev/null || true
sleep 1

echo "applying known-good tweaks to $PFX"
echo ""

echo "=== reg imports ==="
# convert $HOME to the wine Z:-drive path expected by reg files using the
# `__HOME__` placeholder (e.g. /home/jane -> Z:\\\\home\\\\jane\\\\).
# wine's Z: drive maps to / by default in dosdevices
WIN_HOME="Z:$(printf '%s' "$HOME" | sed 's|/|\\\\\\\\|g')\\\\\\\\"
TMP_REG_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_REG_DIR"' EXIT

for reg in "$REPO_DIR"/reg/*.reg; do
    name=$(basename "$reg")
    if grep -q "__HOME__" "$reg"; then
        # expand placeholder to user-specific path, write to a temp file
        # so the repo copy stays portable
        expanded="$TMP_REG_DIR/$name"
        sed "s|__HOME__|$WIN_HOME|g" "$reg" > "$expanded"
        echo "  importing $name (expanded \$HOME placeholder)"
        WINEPREFIX="$PFX" "$WINE" regedit /S "$expanded" 2>&1 | grep -vE "fixme|stub|wineserver" || true
    else
        echo "  importing $name"
        WINEPREFIX="$PFX" "$WINE" regedit /S "$reg" 2>&1 | grep -vE "fixme|stub|wineserver" || true
    fi
done

echo ""
echo "=== patch scripts ==="
for patch in "$REPO_DIR"/scripts/patch_*.py; do
    name=$(basename "$patch")
    echo "  running $name"
    python3 "$patch" 2>&1 | sed 's/^/    /'
done

echo ""
echo "=== ccx-start ==="
if [[ "$KEEP_CCX_START" -eq 1 ]]; then
    echo "  skipped (--keep-ccx-start)"
else
    "$REPO_DIR/scripts/disable_ccx_start.sh" disable 2>&1 | sed 's/^/  /'
fi

echo ""
echo "done. relaunch photoshop to verify."
