# OpenSolen v2.0.0 — Clean-VM Release QA Checklist

Run this checklist on a **clean Windows 10 (22H2) or Windows 11 (23H2/24H2) x64 Sandbox / VM** with **zero developer tools installed** (no Python, no Node.js, no Rust, no Visual Studio, and no system-wide Visual C++ Redistributable pre-installed).

## Pre-Test Verification
- [ ] Download `OpenSolen-Setup.exe`, `OpenSolen-v2.0.0-Portable.zip`, and `SHA256SUMS.txt` from the **Draft** GitHub Release.
- [ ] Verify `OpenSolen-Setup.exe` size is strictly `< 200 MB` (`< 209,715,200` bytes).
- [ ] Verify SHA-256 digests of both archives match `SHA256SUMS.txt` via `Get-FileHash`.
- [ ] If SignPath signing is active (`v2.0.1+`), verify `signtool verify /pa /v OpenSolen-Setup.exe` and `OpenSolen.exe` succeed and that bundled `python.exe`, `node.exe`, and `msvcp140.dll` are NOT signed by the OpenSolen certificate.

---

## Track A — Windows Installer (`OpenSolen-Setup.exe`)

### 1. First-Run Install & Zero-Friction Onboarding (`< 90s`)
- [ ] Run `OpenSolen-Setup.exe` (standard user, no UAC admin prompt required for user-scope install).
- [ ] Confirm `runtime.tar` unpacks cleanly into `%LOCALAPPDATA%\Programs\OpenSolen\runtime` (or chosen `$INSTDIR\runtime`) with zero error dialogs.
- [ ] Launch `OpenSolen.exe` and start a stopwatch: complete the First-Run Wizard (paste a free API key or connect local Ollama) and send your first chat message in **`< 90 seconds`**.
- [ ] Confirm **zero** `onnxruntime` Error 1114 / missing `msvcp140.dll` errors in `%LOCALAPPDATA%\OpenSolen\logs\`.
- [ ] Confirm **zero** Windows Defender Firewall prompts appear (all services bind strictly to `127.0.0.1`).
- [ ] Confirm **zero** unexpected outbound network connections on idle (`CATALOG_SYNC_DISABLED=1`, all UI fonts loaded offline).

### 2. Cold Start & Memory Budgets
- [ ] Quit OpenSolen completely (tray -> **Quit OpenSolen**), then measure cold start to `GET /api/health` HTTP 200 via `scripts\measure-perf.ps1`: **`< 3.0s`**.
- [ ] Measure **Active-Idle RAM** (main window open, idle 30s) across `OpenSolen.exe` + `msedgewebview2.exe` + `python.exe` + `node.exe`: **`< 300 MB`** Working Set.
- [ ] Close window to system tray, wait 60s, and measure **Tray-Idle RAM**: **`< 200 MB`** Working Set.
- [ ] Verify global hotkey `Ctrl+Shift+V` summons and hides the window cleanly.

### 3. Rich Rendering, Bilingual RTL & Native PDF Export (`PrintToPdf`)
- [ ] Send a prompt producing **mixed English + Persian (RTL)** text, inline & block **KaTeX** equations, fenced syntax-highlighted code, and a **Mermaid** diagram.
- [ ] Export the conversation to PDF via the UI export action (`PrintToPdf`) and open the resulting PDF:
  - [ ] English and Persian (Vazirmatn) glyphs render crisply with correct RTL punctuation/directionality.
  - [ ] KaTeX formulas and Mermaid SVG diagrams render cleanly without clipping or blank boxes.

### 4. Accessibility (NVDA + High Contrast + 200% Scaling)
- [ ] Enable Windows **200% text scaling** (Settings -> Accessibility -> Text size -> 200%): verify zero horizontal overflow, overlapping buttons, or clipped composer controls.
- [ ] Enable **Windows High Contrast** theme: verify focus rings, borders, buttons, and chat bubbles remain clearly legible.
- [ ] Test keyboard-only navigation (`Tab`, `Shift+Tab`, `Escape`, `Ctrl+K` Command Palette) with **NVDA** screen reader active: verify landmarks, dialog focus traps, and live-region status announcements work cleanly.

### 5. In-Place Upgrade & Safe Uninstall Verification
- [ ] Create a test note in `%USERPROFILE%\Documents\OpenSolen Workspace\keep-me.txt` and send a test chat message.
- [ ] Re-run `OpenSolen-Setup.exe /UPDATE` while OpenSolen is running: confirm `NSIS_HOOK_PREINSTALL` waits cleanly for `OpenSolen.exe` and its children to exit without Restart Manager errors, and confirm chats + `%LOCALAPPDATA%\OpenSolen\` + Workspace are 100% preserved.
- [ ] Uninstall OpenSolen via Windows Settings -> Installed Apps:
  - [ ] Confirm the `deleteAppData` checkbox is **unchecked by default** and reads: *"Also delete my local chats, memories, downloaded packs, and settings (%LOCALAPPDATA%\OpenSolen\). Your Workspace folder in Documents is never deleted."*
  - [ ] Test uninstall with checkbox **checked**: confirm `%LOCALAPPDATA%\OpenSolen\` is removed AND `%USERPROFILE%\Documents\OpenSolen Workspace\keep-me.txt` is **completely untouched**.

---

## Track B — Portable `.zip` (`OpenSolen-v2.0.0-Portable.zip`)
- [ ] Extract `OpenSolen-v2.0.0-Portable.zip` into a fresh directory (e.g., `C:\Temp\OpenSolen-Portable\`).
- [ ] Verify `.portable`, `OpenSolen.exe`, `runtime/`, `THIRD_PARTY_LICENSES.txt`, and `NOTICE` are present.
- [ ] Launch `OpenSolen.exe`, complete onboarding, and verify all database/vault/memory files are written strictly inside `C:\Temp\OpenSolen-Portable\portable-data\` and **nothing** is written to `%LOCALAPPDATA%\OpenSolen\`.
- [ ] Verify Scoop marker behavior: create an empty `.managed-by-scoop` file beside `OpenSolen.exe`, relaunch, and confirm built-in self-updater defers cleanly to Scoop.

---

## Sign-Off
- [ ] All Track A & Track B checks passed on clean Windows 10/11 VM.
- [ ] Promote Draft GitHub Release to **Published** (triggers `winget-release.yml` when `WINGET_TOKEN` is configured).
