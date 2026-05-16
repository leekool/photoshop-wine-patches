#!/usr/bin/env python3
"""patch wine's builtin cabinet.dll to add export at ordinal 40 (stub returning 0).

DirectML / ONNX Runtime (used by photoshop camera raw's AI features) calls
cabinet.dll ordinal 40, one of the windows compression API functions. wine
doesn't implement this export, so wine's loader hits its "unimplemented
function" stub which aborts.

this patch adds an export at ordinal 40 pointing to a stub `xor eax, eax; ret`
that returns 0/NULL. the caller (DirectML) handles the failure gracefully and
falls back to non-compressed model loading.

PE surgery performed:
  - plant 3-byte stub at file offset 0x139e0 (end of .text slack)
  - expand export address table from 24 to 40 entries
  - relocate name pointer table from 0x1b088 to 0x1b1c0 (after fn name strings)
  - relocate ordinal table from 0x1b0c0 to 0x1b1f8
  - update IMAGE_EXPORT_DIRECTORY fields (NumberOfFunctions, AddressOfNames,
    AddressOfNameOrdinals)
  - update Data Directory[0].Size and .edata section VirtualSize

wine treats DLLs with a "Wine builtin DLL" marker as builtin regardless of
where they sit on disk, so even with `WINEDLLOVERRIDES=cabinet=native,builtin`
the prefix-local file is bypassed in favour of wine's bundled builtin. the
patched DLL must therefore replace both:
  - prefix's drive_c/windows/system32/cabinet.dll
  - wine's lib/wine/x86_64-windows/cabinet.dll
"""
import shutil
import struct
import sys
from pathlib import Path

# both files need the patched DLL
TARGETS = [
    Path.home() / ".wine-photoshop-pge/drive_c/windows/system32/cabinet.dll",
    Path.home() / ".local/share/wine-phials/bleeding-edge-local/files/lib/wine/x86_64-windows/cabinet.dll",
]

# PE offsets, assumes wine's standard cabinet.dll layout
PE_OFFSET = 0x80
TEXT_FILE_OFF = 0x1000
STUB_FILE_OFF = 0x139e0          # end of used .text bytes
STUB_RVA = STUB_FILE_OFF         # .text VMA == file offset

EXPORT_DIR_OFF = 0x1b000
EAT_FILE_OFF = 0x1b028
NPT_OLD_OFF = 0x1b088
OT_OLD_OFF = 0x1b0c0
NUM_NAMES = 14
STRINGS_END = 0x1b1a8

NPT_NEW_OFF = 0x1b1c0            # after strings, 8-aligned
NPT_NEW_RVA = NPT_NEW_OFF
OT_NEW_OFF = NPT_NEW_OFF + NUM_NAMES * 4  # 0x1b1f8
OT_NEW_RVA = OT_NEW_OFF

NEW_EXPORT_END = OT_NEW_OFF + NUM_NAMES * 2  # 0x1b214
NEW_EXPORT_SIZE = NEW_EXPORT_END - EXPORT_DIR_OFF  # 0x214

DATA_DIR_EXPORT_OFF = PE_OFFSET + 24 + 112    # 0xd8, DataDirectory[0]
SECTION_TABLE_OFF = PE_OFFSET + 24 + 240      # after PE32+ optional header
NUM_SECTIONS_OFF = PE_OFFSET + 6


def patch_one(dll_path: Path) -> None:
    data = bytearray(dll_path.read_bytes())

    if data[STUB_FILE_OFF:STUB_FILE_OFF + 3] == b"\x31\xc0\xc3":
        print(f"  already patched: {dll_path}")
        return

    # stub region must be zero and old OT must look populated
    stub_region = data[STUB_FILE_OFF:STUB_FILE_OFF + 16]
    if not all(b == 0 for b in stub_region):
        raise RuntimeError(f"stub region at 0x{STUB_FILE_OFF:x} not empty in {dll_path}: {stub_region.hex()}")
    if data[OT_OLD_OFF:OT_OLD_OFF + 2] == b"\x00\x00":
        raise RuntimeError(f"old OT location empty in {dll_path}, file may have unexpected layout")

    # save NPT and OT before modifying
    npt_bytes = bytes(data[NPT_OLD_OFF:NPT_OLD_OFF + NUM_NAMES * 4])
    ot_bytes = bytes(data[OT_OLD_OFF:OT_OLD_OFF + NUM_NAMES * 2])

    backup = dll_path.with_suffix(dll_path.suffix + ".orig-pre-ord40")
    if not backup.exists():
        shutil.copy2(dll_path, backup)

    # 1. plant stub
    data[STUB_FILE_OFF:STUB_FILE_OFF + 3] = b"\x31\xc0\xc3"

    # 2. move NPT and OT to new positions (after strings)
    data[NPT_NEW_OFF:NPT_NEW_OFF + len(npt_bytes)] = npt_bytes
    data[OT_NEW_OFF:OT_NEW_OFF + len(ot_bytes)] = ot_bytes

    # 3. zero padding between strings end and new NPT
    data[STRINGS_END:NPT_NEW_OFF] = b"\x00" * (NPT_NEW_OFF - STRINGS_END)

    # 4. expand EAT: zero entries 24-38, write entry 39 (ordinal 40) -> stub RVA
    data[NPT_OLD_OFF:EAT_FILE_OFF + 39 * 4] = b"\x00" * (EAT_FILE_OFF + 39 * 4 - NPT_OLD_OFF)
    struct.pack_into("<I", data, EAT_FILE_OFF + 39 * 4, STUB_RVA)

    # 5. update export directory header
    struct.pack_into("<I", data, EXPORT_DIR_OFF + 20, 40)            # NumberOfFunctions
    struct.pack_into("<I", data, EXPORT_DIR_OFF + 32, NPT_NEW_RVA)   # AddressOfNames
    struct.pack_into("<I", data, EXPORT_DIR_OFF + 36, OT_NEW_RVA)    # AddressOfNameOrdinals

    # 6. update Data Directory[0].Size
    struct.pack_into("<I", data, DATA_DIR_EXPORT_OFF + 4, NEW_EXPORT_SIZE)

    # 7. update .edata section VirtualSize
    num_sections = struct.unpack_from("<H", data, NUM_SECTIONS_OFF)[0]
    edata_hdr_off = None
    for i in range(num_sections):
        so = SECTION_TABLE_OFF + i * 40
        name = bytes(data[so:so + 8]).rstrip(b"\x00").decode()
        if name == ".edata":
            edata_hdr_off = so
            break
    if edata_hdr_off is None:
        raise RuntimeError(".edata section not found")
    struct.pack_into("<I", data, edata_hdr_off + 8, NEW_EXPORT_SIZE)

    if not dll_path.stat().st_mode & 0o200:
        dll_path.chmod(dll_path.stat().st_mode | 0o600)
    dll_path.write_bytes(bytes(data))
    print(f"  patched: {dll_path}")


def main():
    for target in TARGETS:
        if not target.exists():
            print(f"WARNING: {target} not found, skipping")
            continue
        print(f"patching {target}")
        patch_one(target)

    print("\ndone. verify with:")
    print(f"  objdump -p '{TARGETS[1]}' | grep '+base\\[  40\\]'")
    print("expected: [  39] +base[  40] 000139e0 Export RVA")


if __name__ == "__main__":
    main()
