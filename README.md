# photoshop 2021 linux

what i did to get adobe photoshop 2021 (v22.5.6) running on arch + wayland +
nvidia under wine. layered on top of phials' `wine-adobe-installers`
(<https://github.com/PhialsBasement/wine-adobe-installers>) which handles 
the installer. this repo handles everything that was still broken at
runtime.

## quick start

already-installed prefix:

```bash
./scripts/apply-tweaks.sh
photoshop
```

to retain CEP start panel:

```bash
./scripts/apply-tweaks.sh --keep-ccx-start
photoshop
```

from scratch:

```bash
# 1. bootstrap wineprefix + winetricks deps
./scripts/setup-prefix.sh

# 2. install photoshop (byo installer)
WINEPREFIX=~/.wine-photoshop-pge wine /path/to/installer.exe

# 3. apply patches + reg tweaks
./scripts/apply-tweaks.sh

# 4. install launcher
install -m755 launcher/photoshop ~/.local/bin/photoshop
photoshop
```

## layout

```
.
├── README.md
├── reg/                             registry tweaks
│   ├── 01-wine-version.reg          win10 build/version override
│   ├── 03-default-open-dir.reg      file→open initial folder = $HOME
│   └── 04-scrollbar-colors.reg      scrollbar rail fallback colour
├── scripts/
│   ├── patch_winrtsupport.py        binary patch - skip CC library null deref
│   ├── patch_cabinet.py             binary patch - add cabinet.dll ordinal 40 stub
│   ├── patch_dwrite.py              binary patch - graceful null-collection return
│   ├── patch_msstyles_scrollbar.py  theme INI - disable wine scrollbar paint
│   ├── patch_uxtheme_scrollbar.py   uxtheme patch - UXTHEME_ScrollBarDraw ret
│   ├── disable_ccx_start.sh         disable CEP start panel 
│   ├── setup-prefix.sh              bootstrap the wineprefix
│   └── apply-tweaks.sh              apply all reg tweaks + run all patch scripts
└── launcher/
    └── photoshop                    launcher (copy to ~/.local/bin/photoshop)
```

## patches

each is idempotent (writes a marker, re-runs skip) and saves a `.orig` backup
next to the file it modifies (copy back to undo). all of them patch both the
prefix copy and phials' bundled copy.  wineboot restores the prefix from the
bundle on every full launch.

- **patch_winrtsupport.py** - photoshop's `WinRTSupport.dll` null-derefs when
  CCLibraryProcess isn't around. one internal function patched to return 0.
  caller's only branch on that handles 0.
- **patch_cabinet.py** - adds ordinal-40 stub export to wine's `cabinet.dll`.
  DirectML calls it for compression, wine doesn't implement it. without the
  stub wine traps and aborts the process.
- **patch_dwrite.py** - `create_matching_font` in wine's dwrite returns
  E_FAIL on null collection instead of segfaulting. caller's existing
  fallback path then runs. needs `winetricks tahoma` too (the fallback
  asks for "Tahoma" specifically).
- **patch_msstyles_scrollbar.py** - sets `BgType = None` for scrollbar parts
  in wine's bundled `light.msstyles` INI so themed drawing is a no-op.
  photoshop's own scrollbar then displays properly.
- **patch_uxtheme_scrollbar.py** - `push rbp` → `ret` on
  `UXTHEME_ScrollBarDraw`. this is the themed scrollbar painter wine
  routes through when a theme is active. without it the rail still changes
  colour on hover.
