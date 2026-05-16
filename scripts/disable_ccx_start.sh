#!/usr/bin/env bash
# disable the `com.adobe.ccx.start` CEP extension by renaming its folder
# to `.disabled`. photoshop fails to load it and falls through to the
# native win32 new document dialog path. also disables the home screen
# panel as a side effect
#
# run by apply-tweaks.sh by default. opt out with
# `apply-tweaks.sh --keep-ccx-start` if you want to test whether the
# dwrite + tahoma fix (patch_dwrite.py + winetricks) alone is enough on
# your prefix
#
# usage:
#   disable_ccx_start.sh          disable
#   disable_ccx_start.sh restore  re-enable

set -euo pipefail

EXT_DIR="$HOME/.wine-photoshop-pge/drive_c/Program Files/Adobe/Adobe Photoshop 2021/Required/CEP/extensions/com.adobe.ccx.start"
DISABLED_DIR="${EXT_DIR}.disabled"

case "${1:-disable}" in
    disable)
        if [[ ! -d "$EXT_DIR" ]] && [[ -d "$DISABLED_DIR" ]]; then
            echo "already disabled"
            exit 0
        fi
        if [[ ! -d "$EXT_DIR" ]]; then
            echo "error: extension dir not found: $EXT_DIR" >&2
            exit 1
        fi
        mv "$EXT_DIR" "$DISABLED_DIR"
        echo "disabled: $EXT_DIR -> $DISABLED_DIR"
        ;;
    restore|enable)
        if [[ -d "$EXT_DIR" ]] && [[ ! -d "$DISABLED_DIR" ]]; then
            echo "already enabled"
            exit 0
        fi
        if [[ ! -d "$DISABLED_DIR" ]]; then
            echo "error: disabled dir not found: $DISABLED_DIR" >&2
            exit 1
        fi
        mv "$DISABLED_DIR" "$EXT_DIR"
        echo "restored: $DISABLED_DIR -> $EXT_DIR"
        ;;
    *)
        echo "usage: $0 [disable|restore]" >&2
        exit 1
        ;;
esac
