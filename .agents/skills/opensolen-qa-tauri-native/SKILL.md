---
name: opensolen-qa-tauri-native
description: "QA-01: Verify OpenSolen v2.0.0 Tauri v2 native desktop shell, WebView2 150+ runtime, child WebView2 bounds & modal occlusion, external URL scheme blocking, dual-mode DnD, zoom controls, and tray lifecycle with zero orphan processes."
compatibility: "Windows 10/11, PowerShell 5.1+, Rust/Cargo, Tauri v2, Edge WebView2 150+"
allowed-tools: "Read Write Bash Grep Glob"
metadata:
  qa-id: "QA-01"
  check-count: 6
  target-version: "2.0.0"
---

# QA-01 — Tauri v2 Native Desktop Shell & WebView2 Verification

Run all 6 checks against `D:\Projects\OpenSolen\desktop\src-tauri` and the built `OpenSolen.exe` desktop shell, then emit `qa/evidence/<run_id>/QA-01.evidence.json`.

## Checks & Strict Thresholds

### QA-01.1 — WebDriver / WebView2 150+ Runtime Preflight (`P0`)
- Confirm Evergreen WebView2 Runtime is installed (minimum `120.0.2210.61` in `desktop/src-tauri/tauri.conf.json`, target `150+` for QA automation) and `open_embedded_browser` in `desktop/src-tauri/src/lib.rs` is `async fn` (never a blocking sync command on `add_child`).
- Command (PowerShell 5.1):
  ```powershell
  $wv2 = Get-ItemProperty "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" -ErrorAction SilentlyContinue
  $wv2.pv
  Select-String -Path "D:\Projects\OpenSolen\desktop\src-tauri\src\lib.rs" -Pattern "async fn open_embedded_browser"
  ```
- **Pass:** WebView2 version present (`>= 120.0.2210.61`, `150+` recommended for WebDriver) and `async fn open_embedded_browser` matches.

### QA-01.2 — Child WebView2 Bounds (`<= 2px` Drift) & Modal Occlusion (`P0`)
- Verify embedded `"live-browser"` child WebView2 tracks its right split-pane container within `<= 2px` across resize/DPI changes and hides cleanly (`update_embedded_browser_visible(false)`) whenever a Base UI modal/dialog opens so native HWND never occludes app modals.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\desktop\src-tauri; cargo test --lib live_browser -- --nocapture
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_task_s_embedded_browser.py -v
  ```
- **Pass:** All Rust `live_browser` unit tests + backend embedded-browser tests pass; live UI resize/modal check shows `<= 2px` bounds delta and `0` occluded modals.

### QA-01.3 — `open_external_url` Scheme Blocking (`P0`)
- Confirm `open_external_url` and `live_browser::validate_embedded_browser_url` allow only `http://`/`https://` (and `about:blank` for embedded browser) and strictly block `file://`, `javascript:`, `data:`, `cmd:`, `ms-msdt:`, and `powershell:` schemes.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\desktop\src-tauri; cargo test --lib security_tests -- --nocapture
  ```
- **Pass:** `0` unsafe schemes accepted; all Rust security tests pass.

### QA-01.4 — Dual-Mode Drag-and-Drop (`P1`)
- Confirm `dragDropEnabled: false` in `desktop/src-tauri/tauri.conf.json` so HTML5 file drop into chat composer works cleanly without WebView2 navigating away or hijacking dropped local files.
- Command:
  ```powershell
  Select-String -Path "D:\Projects\OpenSolen\desktop\src-tauri\tauri.conf.json" -Pattern '"dragDropEnabled"\s*:\s*false'
  ```
- **Pass:** `dragDropEnabled: false` verified and dropping an image/text file onto the chat composer attaches it without navigating the main WebView2.

### QA-01.5 — Pinch-Zoom & Hotkey Zoom Controls (`P1`)
- Verify `Ctrl++`, `Ctrl+-`, `Ctrl+0`, and touchpad pinch-zoom remain bounded and never clip header controls or break child WebView2 logical coordinates.
- **Pass:** Layout remains usable from `80%` to `150%` zoom and resets cleanly on `Ctrl+0`.

### QA-01.6 — System Tray Restart / Re-Auth & Zero Orphan Processes (`P0`)
- Confirm closing/restarting via system tray cleanly terminates sidecars (`python.exe` uvicorn on `:8080`, `node.exe` router on `:3001`) and leaves `0` orphan processes after exit.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_performance_and_shutdown_v2.py -v
  Get-NetTCPConnection -LocalPort 8080,3001 -State Listen -ErrorAction SilentlyContinue
  ```
- **Pass:** Shutdown/restart tests pass and `0` lingering listeners remain on `:8080` or `:3001` after quitting `OpenSolen.exe`.

## Evidence Output
Write `qa/evidence/<run_id>/QA-01.evidence.json` conforming to the OpenSolen QA Evidence v1.0.0 schema (`skill_id: "QA-01"`, `skill_name: "opensolen-qa-tauri-native"`, 6 check entries `QA-01.1`..`QA-01.6`, and SHA-256 hashes for any captured logs/screenshots).
