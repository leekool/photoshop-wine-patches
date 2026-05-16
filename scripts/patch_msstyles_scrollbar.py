#!/usr/bin/env python3
"""make wine's themed scrollbar paint invisible so photoshop's own shows.

photoshop renders its own dark scrollbar in the client area. on wine, the
standard themed scrollbar path also paints, overlaying wine's bitmaps on
top. wine's hover/interaction shapes don't match photoshop's, hence the
visible mismatch.

two complementary edits to wine's bundled CodeWeavers "Blue" theme:

1. RT_BITMAP repaint (defensive, only matters if wine falls back to
   bitmaps). replace scrollbar bitmap pixels with photoshop dark greys:

     NORMAL   #535353   thumb body, idle
     HOT      #686868   subtle brighten on hover
     PRESSED  #4a4a4a   slightly sunken when held
     DISABLED #3a3a3a   matches the rail (COLOR_SCROLLBAR)
     5TH      #535353   spare slot, treat as normal

2. INI `BgType = None` (the actual fix). the .msstyles file contains a
   BLUE_INI text resource with `[ScrollBar.X]` sections specifying how
   each part is drawn. setting `BgType = None` makes
   `DrawThemeBackgroundEx` a no-op for that part, no pixels are written.
   photoshop's underlying drawing shows through unmolested. also flips
   `GlyphType = ImageGlyph` to `GlyphType = None` so chevron overlays
   don't paint either.

the rail (track between thumb and arrows) is a different code path
entirely. when a theme is active wine paints it via uxtheme's
`UXTHEME_ScrollBarDraw`, which patch_uxtheme_scrollbar.py kills. rail
colour also has a registry fallback in reg/04-scrollbar-colors.reg.

patches three files. wineboot restores prefix system files from the
bundled install dir on every launch, so we patch both copies (i386 +
x86_64) plus the prefix copy.

idempotent. re-runs detect the marker and skip.
"""
from __future__ import annotations

import shutil
import struct
import sys
from pathlib import Path

# three files to patch. wineboot copies from the bundled install dir into the
# prefix on every launch (proton's `setup_prefix` mechanism), so patching only
# the prefix copy gets clobbered next launch. patching the bundled source means
# the restored copy is already dark
MSSTYLES_PATHS = [
    Path.home() / ".wine-photoshop-pge/drive_c/windows/resources/themes/light/light.msstyles",
    Path.home() / ".local/share/wine-phials/bleeding-edge-local/files/lib/wine/x86_64-windows/light.msstyles",
    Path.home() / ".local/share/wine-phials/bleeding-edge-local/files/lib/wine/i386-windows/light.msstyles",
]

# marker version. V3 = bitmap repaint + INI BgType=None
MARKER = b"\x00WINE_SCROLLBAR_DARK_AND_HIDDEN_V3\x00"

# UTF-16LE bytes used directly because we edit inside the INI resource in
# place. length-matching substitutions keep the PE resource size stable
INI_SECTIONS_TO_HIDE = [
    "[ScrollBar.ArrowBtn]",
    "[ScrollBar.ThumbBtnHorz]",
    "[ScrollBar.ThumbBtnVert]",
    "[ScrollBar.GripperHorz]",
    "[ScrollBar.GripperVert]",
    "[ScrollBar.LowerTrackHorz]",
    "[ScrollBar.LowerTrackVert]",
    "[ScrollBar.UpperTrackHorz]",
    "[ScrollBar.UpperTrackVert]",
]
INI_SUBSTITUTIONS = [
    # (search, replacement). must be same character length (UTF-16 doubles to bytes)
    ("BgType = ImageFile", "BgType = None     "),
    ("GlyphType = ImageGlyph", "GlyphType = None      "),
]

# (R, G, B) per state in visual order (frame 0 = top)
STATE_COLORS = [
    (0x53, 0x53, 0x53),  # 0 NORMAL
    (0x68, 0x68, 0x68),  # 1 HOT
    (0x4a, 0x4a, 0x4a),  # 2 PRESSED
    (0x3a, 0x3a, 0x3a),  # 3 DISABLED
    (0x53, 0x53, 0x53),  # 4 spare
]

def parse_pe_resources(data: bytes) -> dict[str, tuple[int, int]]:
    pe_off = struct.unpack_from("<I", data, 0x3c)[0]
    assert data[pe_off:pe_off + 4] == b"PE\x00\x00"
    opt_hdr_off = pe_off + 24
    is_pe32_plus = struct.unpack_from("<H", data, opt_hdr_off)[0] == 0x20b
    data_dir_off = opt_hdr_off + (112 if is_pe32_plus else 96)
    rsrc_rva = struct.unpack_from("<I", data, data_dir_off + 16)[0]
    num_sec = struct.unpack_from("<H", data, pe_off + 6)[0]
    sec_tbl_off = opt_hdr_off + (240 if is_pe32_plus else 224)

    def rva_to_file(rva):
        for i in range(num_sec):
            so = sec_tbl_off + i * 40
            va = struct.unpack_from("<I", data, so + 12)[0]
            vs = struct.unpack_from("<I", data, so + 8)[0]
            fo = struct.unpack_from("<I", data, so + 20)[0]
            fs = struct.unpack_from("<I", data, so + 16)[0]
            if va <= rva < va + max(vs, fs):
                return rva - va + fo
        return None

    rsrc_file_off = rva_to_file(rsrc_rva)

    def read_str(off):
        n = struct.unpack_from("<H", data, rsrc_file_off + off)[0]
        return data[rsrc_file_off + off + 2: rsrc_file_off + off + 2 + n * 2].decode("utf-16le", errors="replace")

    results: dict[str, tuple[int, int]] = {}

    def walk(dir_off, path=""):
        abs_off = rsrc_file_off + dir_off
        n_named = struct.unpack_from("<H", data, abs_off + 12)[0]
        n_id = struct.unpack_from("<H", data, abs_off + 14)[0]
        for i in range(n_named + n_id):
            e = rsrc_file_off + dir_off + 16 + i * 8
            name_or_id = struct.unpack_from("<I", data, e)[0]
            child = struct.unpack_from("<I", data, e + 4)[0]
            if name_or_id & 0x80000000:
                name = read_str(name_or_id & 0x7fffffff)
            else:
                name = str(name_or_id)
            if child & 0x80000000:
                walk(child & 0x7fffffff, path + "/" + name)
            else:
                de_off = rsrc_file_off + child
                d_rva = struct.unpack_from("<I", data, de_off)[0]
                d_sz = struct.unpack_from("<I", data, de_off + 4)[0]
                results[path + "/" + name] = (rva_to_file(d_rva), d_sz)

    walk(0)
    return results


def _bmp_layout(data: bytearray, offset: int) -> tuple[int, int, int, bool, int, int]:
    """Return (pixels_off, width, abs_height, is_top_down, bpp, bytes_per_row)."""
    hdr_size = struct.unpack_from("<I", data, offset)[0]
    width = struct.unpack_from("<i", data, offset + 4)[0]
    height_raw = struct.unpack_from("<i", data, offset + 8)[0]
    bpp = struct.unpack_from("<H", data, offset + 14)[0]
    is_top_down = height_raw < 0
    height = abs(height_raw)
    palette_size = 0
    if bpp <= 8:
        n_colors = struct.unpack_from("<I", data, offset + 32)[0] or (1 << bpp)
        palette_size = n_colors * 4
    pixels_off = offset + hdr_size + palette_size
    bytes_per_row = ((width * bpp + 31) // 32) * 4
    return pixels_off, width, height, is_top_down, bpp, bytes_per_row


def _pixel_bytes(bpp: int, rgb: tuple[int, int, int]) -> bytes:
    r, g, b = rgb
    if bpp == 24:
        return bytes([b, g, r])
    if bpp == 32:
        # opaque 32bpp: BGRA with alpha=0xFF
        return bytes([b, g, r, 0xff])
    raise ValueError(f"unsupported bpp {bpp}")


def paint_frames(data: bytearray, offset: int, size: int, frame_colors: list[tuple[int, int, int]]) -> str:
    """paint each frame of an N-frame vertical strip with the supplied colour.

    `frame_colors[i]` is the (R,G,B) for visual frame i (top-down ordering).
    bitmap may be bottom-up, we reverse memory order accordingly.
    """
    pixels_off, w, h, top_down, bpp, bpr = _bmp_layout(data, offset)
    n = len(frame_colors)
    if h % n != 0:
        return f"skip (h={h} not divisible by {n})"
    frame_h = h // n
    pixel_w_bytes = w * (bpp // 8)
    row_pad = bpr - pixel_w_bytes

    for visual_idx, rgb in enumerate(frame_colors):
        mem_idx = visual_idx if top_down else (n - 1 - visual_idx)
        row = _pixel_bytes(bpp, rgb) * w + b"\x00" * row_pad
        frame_data = row * frame_h
        fstart = pixels_off + mem_idx * frame_h * bpr
        fend = fstart + len(frame_data)
        if fend > offset + size:
            return "skip (writes past resource)"
        data[fstart:fend] = frame_data
    return f"painted {n} frames {w}x{frame_h}@{bpp}bpp"


def patch_ini_bgtype_none(data: bytearray, resources: dict[str, tuple[int, int]]) -> int:
    """set BgType=None (and GlyphType=None) for scrollbar parts in BLUE_INI.

    edits happen in-place inside the existing resource bytes. all
    substitutions use same-length strings so the PE structure is unaffected.
    """
    ini_key = "/TEXTFILE/BLUE_INI/0"
    if ini_key not in resources:
        print(f"    skip INI: {ini_key} not found")
        return 0

    off, sz = resources[ini_key]
    ini_bytes = bytes(data[off:off + sz])

    had_bom = ini_bytes[:2] == b"\xff\xfe"
    text = (ini_bytes[2:] if had_bom else ini_bytes).decode("utf-16le", errors="replace")

    lines = text.split("\r\n")
    in_target = False
    changes = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_target = stripped in INI_SECTIONS_TO_HIDE
            continue
        if not in_target:
            continue
        for src, dst in INI_SUBSTITUTIONS:
            if src in line:
                lines[i] = line.replace(src, dst, 1)
                changes += 1
                break

    if changes == 0:
        print("    INI: no substitutions applied (already hidden?)")
        return 0

    new_bytes = "\r\n".join(lines).encode("utf-16le")
    if had_bom:
        new_bytes = b"\xff\xfe" + new_bytes

    if len(new_bytes) != sz:
        print(f"    ERROR INI: size changed ({sz} -> {len(new_bytes)}), would corrupt PE")
        return 0

    data[off:off + sz] = new_bytes
    print(f"    INI: {changes} sections updated to BgType/GlyphType=None")
    return changes


def patch_one(path: Path) -> str:
    """patch a single msstyles file in-place. returns status message."""
    if not path.exists():
        return f"skip (not found): {path}"

    data = bytearray(path.read_bytes())

    if MARKER in data:
        return f"already patched (marker present): {path}"

    resources = parse_pe_resources(bytes(data))

    backup = path.with_suffix(".msstyles.orig-pre-scrollbar-fix")
    if not backup.exists():
        shutil.copy2(path, backup)
        print(f"  backup: {backup.name}")

    # 1. repaint scrollbar bitmaps as a defensive fallback. the INI BgType=None
    #    below should make wine skip drawing them entirely. if the INI edit is
    #    ever bypassed we'd rather see dark than bright blue
    thumb_keys = [
        "/2/BLUE_SCROLLBAR_THUMB_VERTICAL_BMP/0",
        "/2/BLUE_SCROLLBAR_THUMB_HORIZONTAL_BMP/0",
    ]
    for key in thumb_keys:
        if key not in resources:
            print(f"    skip (not found): {key}")
            continue
        off, sz = resources[key]
        msg = paint_frames(data, off, sz, STATE_COLORS)
        print(f"    {key}: {msg}")

    arrows_key = "/2/BLUE_SCROLLBAR_ARROWS_BMP/0"
    if arrows_key in resources:
        off, sz = resources[arrows_key]
        # bitmap laid out direction-major: UP×5 states, DOWN×5, LEFT×5, RIGHT×5
        # so frame visual_idx maps to state = visual_idx % 5
        arrow_palette = [STATE_COLORS[i % 5] for i in range(20)]
        msg = paint_frames(data, off, sz, arrow_palette)
        print(f"    {arrows_key}: {msg}")

    # 2. INI BgType=None, the actual fix. makes wine's theme drawing a no-op
    #    for these scrollbar parts so photoshop's underlying scrollbar shows
    patch_ini_bgtype_none(data, resources)

    # write idempotency marker into trailing PE padding
    marker_off = len(data) - len(MARKER)
    data[marker_off:marker_off + len(MARKER)] = MARKER

    if not path.stat().st_mode & 0o200:
        path.chmod(path.stat().st_mode | 0o600)
    path.write_bytes(bytes(data))
    return f"wrote patched {path}"


def main() -> int:
    any_found = False
    for path in MSSTYLES_PATHS:
        print(f"\n[ {path} ]")
        if not path.exists():
            print(f"  not found - skipping")
            continue
        any_found = True
        result = patch_one(path)
        print(f"  -> {result}")

    if not any_found:
        print(f"ERROR: no msstyles files found", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
