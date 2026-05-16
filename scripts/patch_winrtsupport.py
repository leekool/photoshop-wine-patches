#!/usr/bin/env python3
"""patch photoshop's WinRTSupport.dll to skip the CC library init crash.

replaces the first instruction of a private function at file offset 0x6F18
(VA 0x180007b18) with `xor eax, eax; ret` so it returns 0 immediately
instead of running a code path that null-derefs when CCLibraryProcess.exe
is missing.

the function has exactly one caller which already handles a 0 return via
`test eax, eax; je <cleanup>`, so this is self-contained.

tested on photoshop 22.5.6.749. the offset may shift on other versions.
to relocate it, xref the string "CCLibraryProcess needs to be installed on
the device".
"""
import shutil
import sys
from pathlib import Path

DLL = Path.home() / ".wine-photoshop-pge/drive_c/Program Files/Adobe/Adobe Photoshop 2021/WinRTSupport.dll"
BACKUP = DLL.with_suffix(".dll.orig")
FILE_OFFSET = 0x6F18  # function entry, VA 0x180007b18

# sanity-check bytes to ensure we're patching the right function
EXPECTED_ORIGINAL = b"\x48\x89\x5c\x24\x18"  # mov %rbx, 0x18(%rsp)
PATCH_BYTES = b"\x33\xc0\xc3\x90\x90"        # xor %eax, %eax; ret; nop; nop

def main():
    if not DLL.exists():
        print(f"ERROR: {DLL} not found", file=sys.stderr)
        sys.exit(1)

    data = DLL.read_bytes()
    current = data[FILE_OFFSET:FILE_OFFSET + 5]

    if current == PATCH_BYTES:
        print(f"already patched (file offset 0x{FILE_OFFSET:x} = {current.hex()})")
        return

    if current != EXPECTED_ORIGINAL:
        print(f"ERROR: bytes at 0x{FILE_OFFSET:x} are {current.hex()}", file=sys.stderr)
        print(f"  expected: {EXPECTED_ORIGINAL.hex()} (mov %rbx, 0x18(%rsp))", file=sys.stderr)
        print(f"  this is not photoshop 22.5.6.749 or the file is corrupt", file=sys.stderr)
        sys.exit(2)

    if not BACKUP.exists():
        shutil.copy2(DLL, BACKUP)
        print(f"backup saved: {BACKUP}")
    else:
        print(f"backup already exists: {BACKUP}")

    patched = bytearray(data)
    patched[FILE_OFFSET:FILE_OFFSET + 5] = PATCH_BYTES
    DLL.write_bytes(bytes(patched))
    print(f"patched: {DLL}")
    print(f"  file offset 0x{FILE_OFFSET:x}: {EXPECTED_ORIGINAL.hex()} -> {PATCH_BYTES.hex()}")
    print(f"  function at VA 0x180007b18 now returns 0 immediately")

if __name__ == "__main__":
    main()
