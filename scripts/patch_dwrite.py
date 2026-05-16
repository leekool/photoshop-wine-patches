#!/usr/bin/env python3
"""patch wine's `dwrite.dll` so `create_matching_font` fails gracefully on a
null font-collection pointer instead of segfaulting.

the bug: wine's `layout_run_get_last_resort_font` loads a never-initialised
font-collection pointer from `0x40(%rbx)` and passes it as `rcx` to
`create_matching_font`, which derefs it at `+0x1d`:

    1800079cd:  48 8b 01    mov (%rcx), %rax    <- NULL deref

the caller already has a fallback branch (at +0x90 / VA 0x180032db0)
triggered by `js` when `create_matching_font` returns a negative HRESULT,
it retries with a different font collection (`mov rcx, [rsi+0x30]`). so all
we need to do is make `create_matching_font` return E_FAIL (0x80004005, a
negative int32) when called with a null `rcx`. the fallback runs and the
dialog renders.

implementation: trampoline. replace the first 5 bytes of
`create_matching_font` (push rbp; push r13; push r12 = 5 bytes total) with
a near jmp into a stub planted in the .text section's tail slack (after
0x180045e90, 368 bytes of zero-padding before the .data section, already
mapped readonly+executable). the stub null-checks rcx and either returns
E_FAIL or re-does the destroyed pushes and jumps back to the function body
at 0x180007b5 to continue the original prologue.

net effect: external behaviour unchanged for non-null inputs (3 pushes
from stub + 3 pushes from original code = same 6 pushes the epilogue
expects to pop). for null inputs returns E_FAIL with rsp intact.

patches both copies. wine treats the prefix system32 copy as "builtin"
anyway (it has the `Wine builtin DLL` marker) and prefers its own bundled
builtin. we patch the bundled builtin and the prefix copy.
"""
from __future__ import annotations

import shutil
import struct
import sys
from pathlib import Path

TARGETS = [
    Path.home() / ".local/share/wine-phials/bleeding-edge-local/files/lib/wine/x86_64-windows/dwrite.dll",
    Path.home() / ".wine-photoshop-pge/drive_c/windows/system32/dwrite.dll",
]

# PE layout, assumes wine's standard dwrite.dll layout
TEXT_VMA_BASE = 0x180001000
TEXT_FILE_OFF = 0x1000
IMAGEBASE = 0x180000000

# create_matching_font entry: VA 0x1800079b0 = file offset 0x79b0
FUNC_FILE_OFF = 0x79b0
FUNC_VA = 0x1800079b0

# resume target (where the original push rdi is, after our 5-byte trampoline)
RESUME_FILE_OFF = 0x79b5
RESUME_VA = 0x1800079b5

# stub placement: tail slack at end of .text section (which is mapped as
# part of the section due to alignment). 0x45e90 starts a 368-byte run of
# zeros before .data
STUB_FILE_OFF = 0x45e90
STUB_VA = IMAGEBASE + STUB_FILE_OFF  # since text VMA == file off for this dll
STUB_LEN = 21

# expected original bytes at function entry, sanity-checked vs unexpected DLL
EXPECTED_ENTRY = bytes([
    0x55,                    # push rbp
    0x41, 0x55,              # push r13
    0x41, 0x54,              # push r12
])

# already-patched marker (the E9 = jmp near opcode at function entry)
PATCHED_FIRST_BYTE = 0xe9


def build_stub() -> bytes:
    """build the 21-byte stub.

    layout (offsets within stub):
       +0  test rcx, rcx              48 85 c9        (3)
       +3  je   stub_fail (+10)       74 0a           (2)
       +5  push rbp                    55              (1)
       +6  push r13                    41 55           (2)
       +8  push r12                    41 54           (2)
      +10  jmp near (to RESUME_VA)    e9 XX XX XX XX  (5)
      +15  mov eax, 0x80004005        b8 05 40 00 80  (5)
      +20  ret                         c3              (1)
    """
    # disp32 for the jmp at offset +10 to RESUME_VA
    jmp_src_next = STUB_VA + 10 + 5  # VA after jmp instruction
    jmp_disp = RESUME_VA - jmp_src_next
    if not (-0x80000000 <= jmp_disp <= 0x7fffffff):
        raise RuntimeError(f"stub->resume disp out of range: {jmp_disp}")
    return (
        b"\x48\x85\xc9"
        + b"\x74\x0a"
        + b"\x55"
        + b"\x41\x55"
        + b"\x41\x54"
        + b"\xe9" + struct.pack("<i", jmp_disp)
        + b"\xb8\x05\x40\x00\x80"
        + b"\xc3"
    )


def build_trampoline_jmp() -> bytes:
    """5-byte near jmp from function entry (VA FUNC_VA) to stub at STUB_VA."""
    src_next = FUNC_VA + 5
    disp = STUB_VA - src_next
    if not (-0x80000000 <= disp <= 0x7fffffff):
        raise RuntimeError(f"entry->stub disp out of range: {disp}")
    return b"\xe9" + struct.pack("<i", disp)


def patch_one(dll: Path) -> None:
    data = bytearray(dll.read_bytes())

    if data[FUNC_FILE_OFF] == PATCHED_FIRST_BYTE:
        # could be our patch or someone else's. verify by checking stub
        if data[STUB_FILE_OFF:STUB_FILE_OFF + 3] == b"\x48\x85\xc9":
            print(f"  already patched: {dll}")
            return
        print(f"  WARNING: {dll} has 0xe9 at function entry but no stub at expected location", file=sys.stderr)
        print(f"           refusing to repatch, inspect manually", file=sys.stderr)
        return

    # sanity-check the original bytes at entry
    actual = bytes(data[FUNC_FILE_OFF:FUNC_FILE_OFF + len(EXPECTED_ENTRY)])
    if actual != EXPECTED_ENTRY:
        raise RuntimeError(
            f"unexpected bytes at function entry: {actual.hex()} (expected {EXPECTED_ENTRY.hex()}), wrong DLL version?"
        )

    # sanity-check stub region is empty
    stub_region = bytes(data[STUB_FILE_OFF:STUB_FILE_OFF + STUB_LEN + 8])
    if any(b != 0 for b in stub_region):
        raise RuntimeError(
            f"stub region at 0x{STUB_FILE_OFF:x} not empty: {stub_region.hex()}"
        )

    backup = dll.with_suffix(dll.suffix + ".orig-pre-dwrite-fix")
    if not backup.exists():
        shutil.copy2(dll, backup)

    # plant stub
    stub = build_stub()
    data[STUB_FILE_OFF:STUB_FILE_OFF + len(stub)] = stub

    # plant trampoline jmp at function entry
    tramp = build_trampoline_jmp()
    data[FUNC_FILE_OFF:FUNC_FILE_OFF + len(tramp)] = tramp

    # phials' files are sometimes ro
    if not dll.stat().st_mode & 0o200:
        dll.chmod(dll.stat().st_mode | 0o600)
    dll.write_bytes(bytes(data))
    print(f"  patched: {dll}")


def main() -> int:
    for target in TARGETS:
        if not target.exists():
            print(f"WARNING: {target} not found, skipping")
            continue
        print(f"patching {target}")
        try:
            patch_one(target)
        except Exception as exc:  # noqa: BLE001
            print(f"  ERROR: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
