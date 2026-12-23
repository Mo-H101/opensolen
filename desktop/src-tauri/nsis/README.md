# OpenSolen Desktop NSIS Packaging Notes (M6.1 / SPEC_05)

## Compression & Single-Stream Runtime Unpacking
- `tauri.conf.json` configures `bundle.windows.nsis.compression: "lzma"` (NSIS `/SOLID lzma`).
- `scripts/stage-windows-runtimes.ps1` packs `staged/runtime/` into an uncompressed POSIX pax archive (`desktop/src-tauri/resources/runtime.tar`) via `%WINDIR%\System32\tar.exe --format=pax`.
- `NSIS_HOOK_POSTINSTALL` extracts `runtime.tar` atomically into `$INSTDIR\runtime.new`, verifies `runtime-manifest.json`, swaps it into `$INSTDIR\runtime`, and deletes `runtime.tar`.

## Per-User `$INSTDIR` Collision Prevention
- Tauri v2 `currentUser` NSIS installers default `$INSTDIR` to `$LOCALAPPDATA\Programs\${PRODUCTNAME}` (distinct from app data at `$LOCALAPPDATA\${PRODUCTNAME}`).
- Never point `$INSTDIR` directly to `$LOCALAPPDATA\${PRODUCTNAME}`, which would collide with user databases, vaults, and memories during uninstall or upgrade.

## Uninstall Safety Guarantees
- `deleteAppData` is unchecked by default (`English.nsh` overrides the checkbox label).
- `NSIS_HOOK_POSTUNINSTALL` deletes `$LOCALAPPDATA\${PRODUCTNAME}` **only** when `$DeleteAppDataCheckboxState == 1` **and** `/UPDATE` is **not** present on the command line.
- `%USERPROFILE%\Documents\OpenSolen Workspace` and external `data_root.json` directories are **never** modified or deleted by the uninstaller.
