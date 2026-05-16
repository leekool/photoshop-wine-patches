#!/usr/bin/env python3
"""binary-patch wine's uxtheme.dll to disable themed scrollbar painting.

wine has a separate themed scrollbar painter `UXTHEME_ScrollBarDraw` in
`dlls/uxtheme/scroll.c` (or similar). when a theme is active (and the
photoshop wineprefix always has the CodeWeavers "Blue" theme active),
wine's user_api_hook table routes scrollbar drawing through this uxtheme
function instead of user32's `SCROLL_DrawInterior`. patching just user32
misses this path entirely.

`UXTHEME_ScrollBarDraw` is a full themed painter. it draws arrows, thumb,
gripper AND fills the rail with `FillRect` using a brush derived from the
theme/syscolor. the rail-on-interaction flash comes from this function
calling `FillRect` with a `GetSysColorBrush(COLOR_SCROLLBAR)` brush during
click-and-hold-to-page-scroll.

since photoshop already draws its own dark scrollbar in the client area,
and our msstyles INI edits (`BgType = None`) already cause arrow/thumb
theme drawing to be skipped, the cleanest fix is to make
`UXTHEME_ScrollBarDraw` return immediately. replace the prologue's first
byte `0x55` (push rbp) with `0xc3` (ret). the function becomes a no-op,
no painting happens, photoshop's natural scrollbar shows unmolested across
all interaction states.

the 19-byte x86_64 prologue
  push rbp / 7× more pushes / sub rsp, 0xa8
is unique across the whole uxtheme.dll, so we pattern-match rather than
relying on a fixed offset that could shift between wine versions.

patches both the prefix copy and the bundled phials install copy. wineboot
restores the prefix one from the bundle on every launch. only x86_64 is
patched. i386 has a different prologue and ABI, left alone to avoid
breaking 32-bit apps.

marker stored in the file's PE overlay slack so re-runs are idempotent.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

UXTHEME_PATHS = [
    Path.home() / ".wine-photoshop-pge/drive_c/windows/system32/uxtheme.dll",
    Path.home() / ".local/share/wine-phials/bleeding-edge-local/files/lib/wine/x86_64-windows/uxtheme.dll",
]

MARKER = b"\x00WINE_UXTHEME_SCROLLBAR_NOPAINT_V1\x00"

# x86_64 prologue for UXTHEME_ScrollBarDraw, verified unique across uxtheme.dll
SCROLLBARDRAW_PROLOGUE_X64 = bytes.fromhex(
    "55"                     # push rbp
    "41 57"                  # push r15
    "41 56"                  # push r14
    "41 55"                  # push r13
    "41 54"                  # push r12
    "57"                     # push rdi
    "56"                     # push rsi
    "53"                     # push rbx
    "48 81 ec a8 00 00 00"   # sub rsp, 0xa8
    .replace(" ", "")
)


def patch_one(path: Path) -> str:
    if not path.exists():
        return f"skip (not found): {path}"

    data = bytearray(path.read_bytes())

    if MARKER in data:
        return "already patched (marker present)"

    n = data.count(SCROLLBARDRAW_PROLOGUE_X64)
    if n == 0:
        return "skip (UXTHEME_ScrollBarDraw prologue not found - wine version drift?)"
    if n > 1:
        return f"skip (prologue not unique - {n} matches found)"

    backup = path.with_suffix(".dll.orig-pre-uxtheme-scrollbar")
    if not backup.exists():
        shutil.copy2(path, backup)
        print(f"    backup: {backup.name}")

    off = data.find(SCROLLBARDRAW_PROLOGUE_X64)
    data[off] = 0xc3  # push rbp -> ret
    print(f"    UXTHEME_ScrollBarDraw @ 0x{off:x}: push rbp -> ret")

    # marker in trailing slack
    marker_off = len(data) - len(MARKER)
    data[marker_off:marker_off + len(MARKER)] = MARKER

    if not path.stat().st_mode & 0o200:
        path.chmod(path.stat().st_mode | 0o600)
    path.write_bytes(bytes(data))
    return "patched"


def main() -> int:
    any_found = False
    for path in UXTHEME_PATHS:
        print(f"\n[ {path} ]")
        if not path.exists():
            print("  not found, skipping")
            continue
        any_found = True
        msg = patch_one(path)
        print(f"  -> {msg}")

    if not any_found:
        print("ERROR: no uxtheme.dll found", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
