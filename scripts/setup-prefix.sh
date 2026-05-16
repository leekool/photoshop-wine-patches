#!/usr/bin/env bash
# bootstrap a wineprefix for photoshop 2021
# assumes:
#   - phials' bleeding-edge-local wine is already extracted to ~/.local/share/wine-phials/
#   - winetricks is installed system-wide
#
# this script:
#   1. creates a fresh wineprefix at $WINEPREFIX
#   2. installs minimal winetricks deps (vcrun, fonts, tahoma, etc.)
#
# after running:
#   1. run your photoshop installer with WINEPREFIX="$WINEPREFIX" "$WINE_BIN" <installer>
#   2. run ./scripts/apply-tweaks.sh to apply all patches and reg tweaks

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PFX="${WINEPREFIX:-$HOME/.wine-photoshop-pge}"
WINE="${WINE_BIN:-$HOME/.local/share/wine-phials/bleeding-edge-local/files/bin-wow64/wine}"
WINESERVER="${WINESERVER:-$HOME/.local/share/wine-phials/bleeding-edge-local/files/bin-wow64/wineserver}"

echo "=== photoshop wineprefix bootstrap ==="
echo "prefix: $PFX"
echo "wine:   $WINE"
echo ""

# sanity checks
[[ -x "$WINE" ]] || { echo "error: wine binary not found at $WINE" >&2; exit 1; }
command -v winetricks >/dev/null || { echo "error: winetricks required" >&2; exit 1; }

if [[ -d "$PFX" ]]; then
    echo "warning: $PFX already exists. continue? [y/N]"
    read -r reply
    [[ "$reply" =~ ^[Yy]$ ]] || exit 1
fi

# init prefix
echo "[1/2] bootstrapping wineprefix"
WINEPREFIX="$PFX" WINEARCH=win64 unset WAYLAND_DISPLAY 2>/dev/null || true
WINEPREFIX="$PFX" WINEARCH=win64 "$WINE" wineboot --init 2>&1 | tail -5

# install deps. tahoma is critical: wine's dwrite text-layout fallback
# path (reached after patch_dwrite.py applies) explicitly looks for the
# "Tahoma" font. without it, the new document dialog can't render labels
# and the rendering thread deadlocks
echo "[2/2] installing winetricks deps (vcrun2019, corefonts, tahoma, msxml3+6, gdiplus, win10)"
WINEPREFIX="$PFX" WINE="$WINE" WINESERVER="$WINESERVER" \
    winetricks -q win10 vcrun2019 corefonts tahoma msxml3 msxml6 gdiplus 2>&1 | tail -3

echo ""
echo "=== prefix ready ==="
echo ""
echo "next steps:"
echo "  1. install photoshop into this prefix using your own installer:"
echo "       WINEPREFIX=\"$PFX\" \"$WINE\" /path/to/your/installer.exe"
echo "  2. run ./scripts/apply-tweaks.sh to apply all patches and reg tweaks"
echo "  3. launch with: photoshop"
