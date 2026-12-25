---
name: opensolen-qa-packaging-compliance
description: "QA-09: Verify OpenSolen v2.0.0 NSIS installer (<200 MB) + SHA-256 integrity, polyglot zero-copyleft Rust/Python/Node/DLL/NOTICE audit, and clean-machine offline Windows Sandbox (.wsb) install/upgrade/downgrade-block/uninstall & Portable ZIP zero-AppData check."
compatibility: "Windows 10/11, PowerShell 5.1+, Windows Sandbox (.wsb), Python 3.11+"
allowed-tools: "Read Write Bash Grep Glob"
metadata:
  qa-id: "QA-09"
  check-count: 3
  target-version: "2.0.0"
---

# QA-09 — Packaging, Licensing Compliance & Clean-Machine Sandbox Verification

Run all 3 release-packaging and compliance checks, then emit `qa/evidence/<run_id>/QA-09.evidence.json`.

## Checks & Strict Thresholds

### QA-09.1 — NSIS Installer (`< 200 MB`) + SHA-256 Integrity (`P0`)
- Verify the built `OpenSolen-Setup.exe` installer size is strictly `< 200 MB` (`209,715,200` bytes) and its computed `Get-FileHash -Algorithm SHA256` matches the published `SHA256SUMS.txt` manifest.
- Command (PowerShell 5.1):
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_packaging_and_reliability_v2.py -v
  ```
- **Pass:** Installer `< 200 MB`, SHA-256 matches `SHA256SUMS.txt` verbatim, and packaging tests pass.

### QA-09.2 — Polyglot Zero-Copyleft Rust / Python / Node / DLL / `NOTICE` Audit (`P0`)
- Run `scripts/build_notices.py --verify-clean` and compliance test suite to verify `0` banned copyleft licenses (`GPL`, `LGPL`, `AGPL`, `SSPL`, `BUSL`, `CPAL`, `EUPL`) across Rust, Python, Node, and bundled runtime DLLs (`msvcp140.dll`, `vcruntime140.dll`, `python-build-standalone`, portable `node.exe`, `@fontsource-variable/*` OFL-1.1), plus all 9 repository policy files.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_compliance_and_release_v2.py tests/test_license_checker.py -v
  ```
- **Pass:** `build_notices.py --verify-clean` exits `0`, `0` copyleft findings, and all policy/SignPath invariants pass.

### QA-09.3 — Clean-Machine Offline Windows Sandbox (`.wsb`) Install / Upgrade / Downgrade-Block / Uninstall & Portable ZIP Zero-AppData Check (`P0`)
- Launch the generated `.wsb` from `qa/sandbox-scripts/opensolen-qa.wsb.template` with `<Networking>Disable</Networking>` running `qa/sandbox-scripts/verify-clean-machine.ps1` to validate:
  1. Silent install of `OpenSolen-Setup.exe` (`OpenSolen.exe` launches & `/api/health` responds `200`).
  2. In-place upgrade preserves user data.
  3. Downgrade attempt is blocked by installer hooks.
  4. Clean uninstall removes binaries & shortcuts cleanly.
  5. Portable ZIP (`OpenSolen-Portable.zip`) runs self-contained with `0` files written under `%APPDATA%\OpenSolen` or `%LOCALAPPDATA%\OpenSolen`.
- Command (PowerShell 5.1):
  ```powershell
  # Instantiate template with local dist path and launch Windows Sandbox:
  # WindowsSandbox.exe qa\evidence\<run_id>\opensolen-qa.wsb
  ```
- **Pass:** `verify-clean-machine.ps1` writes `sandbox-result.json` with `status: "PASS"`, `0` Portable AppData leaks, and `0` orphan processes after uninstall.

## Evidence Output
Write `qa/evidence/<run_id>/QA-09.evidence.json` conforming to the OpenSolen QA Evidence v1.0.0 schema (`skill_id: "QA-09"`, `skill_name: "opensolen-qa-packaging-compliance"`, 3 check entries `QA-09.1`..`QA-09.3`).
