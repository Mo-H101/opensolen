# OpenSolen Development & Release Guide

This guide covers local development setup, test & compliance gates, performance benchmarking, and the Windows release/packaging pipeline.

---

## Prerequisites

- **OS:** Windows 10 or Windows 11 (x64)
- **Python:** 3.12+ (with virtual environment in `backend\.venv`)
- **Node.js:** 24 LTS (matching `.github/workflows/release.yml`; CI runs Node 22/24)
- **Rust:** Stable toolchain + [Tauri CLI v2](https://v2.tauri.app/) (`npm install --global @tauri-apps/cli@2`)
- **NSIS (Optional, for installer hook checks):** `makensis.exe`

> **PowerShell 5.1 Note:** Use `;` (not `&&`) when chaining commands in Windows PowerShell 5.1.

---

## Local Development Setup

### 1. Configure Environment (Optional)
Provider API keys are managed inside the Windows DPAPI encrypted vault via Settings, so `.env` is optional for local development:

```powershell
Copy-Item backend\env.example backend\.env
```

### 2. Launch the Local Stack
Use the included launcher script to start the backend, router, and frontend together:

```powershell
powershell -ExecutionPolicy Bypass -File .\start-opensolen.ps1
```

For mobile/LAN PWA access during local testing, see [REMOTE_ACCESS.md](../REMOTE_ACCESS.md).

### 3. Build the Desktop App Locally
To build the frontend production bundle and Tauri desktop shell:

```powershell
powershell -ExecutionPolicy Bypass -File .\build-desktop.ps1
```

---

## Verification, Test & Compliance Gates

Run these commands from the repository root (`D:\Projects\OpenSolen`):

### Backend (Python + Zero-Copyleft Wheel Gate)
```powershell
Set-Location backend; .\.venv\Scripts\python -m compileall -q app
Set-Location backend; .\.venv\Scripts\python ..\scripts\check_python_wheels.py
Set-Location backend; .\.venv\Scripts\pytest -v
```

Targeted compliance & packaging suites:
```powershell
Set-Location backend; .\.venv\Scripts\pytest tests/test_compliance_and_release_v2.py tests/test_packaging_and_reliability_v2.py -v
```

### Frontend (Accessibility Lint, Vitest & Production Build)
```powershell
Set-Location frontend; npm run lint:a11y
Set-Location frontend; npm test -- --run
Set-Location frontend; npm run build
```

### Desktop Shell (Rust + License Gate + NSIS Hooks)
```powershell
Set-Location desktop\src-tauri; cargo test
powershell -ExecutionPolicy Bypass -File .\scripts\test-nsis-hooks.ps1
```

### Unified Compliance Notices (`THIRD_PARTY_LICENSES.txt`, `NOTICE`, `licenses.json`)
```powershell
Set-Location backend; .\.venv\Scripts\python ..\scripts\build_notices.py --verify-clean
```

### Runtime Staging Dry-Run
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\stage-windows-runtimes.ps1 -DryRun
```

---

## Performance Benchmarking

OpenSolen tracks three Windows desktop performance budgets via `scripts/measure-perf.ps1`:

- **Cold Start to `GET /api/health` HTTP 200:** `< 3.0s`
- **Active-Idle Combined RAM:** `< 300 MB`
- **Tray-Idle Combined RAM:** `< 200 MB`

```powershell
# Dry-run validation
powershell -ExecutionPolicy Bypass -File .\scripts\measure-perf.ps1 -DryRun

# Measure against a running local stack
powershell -ExecutionPolicy Bypass -File .\scripts\measure-perf.ps1 -SkipLaunch -Mode ActiveIdle

# Full cold-start + Active-Idle + Tray-Idle benchmark on release binary
powershell -ExecutionPolicy Bypass -File .\scripts\measure-perf.ps1 -AppPath .\desktop\src-tauri\target\release\OpenSolen.exe -Mode Both
```

---

## Release Pipeline Overview

Releases are built exclusively in public GitHub Actions via [`.github/workflows/release.yml`](../.github/workflows/release.yml) (never on local workstations) using a 5-job pipeline:

1. **`stage-and-build`:** Runs frontend lint/tests, stages isolated Python + Node.js runtimes via `scripts/stage-windows-runtimes.ps1` (enforcing the `scripts/verify-staged-runtime.py` smoke gate), regenerates verified compliance notices (`build_notices.py`), generates a CycloneDX 1.6 SBOM (`sbom.cdx.json`), and builds `OpenSolen.exe` (`tauri build --no-bundle`).
2. **`sign-app-exe` (SignPath Gate 1):** Submits only first-party `OpenSolen.exe` to SignPath Foundation when `vars.SIGNPATH_ENABLED == 'true'`.
3. **`package-artifacts`:** Packages `OpenSolen-v<version>-Portable.zip` (with `.portable` marker) and builds the NSIS installer `OpenSolen-Setup.exe` (`/SOLID lzma`), enforcing the hard **`< 200 MB`** (`209,715,200` bytes) size gate.
4. **`sign-installer` (SignPath Gate 2):** Submits `OpenSolen-Setup.exe` to SignPath Foundation when `vars.SIGNPATH_ENABLED == 'true'`.
5. **`publish-draft-release`:** Signs the final installer post-Authenticode with `tauri signer sign --app-version`, generates `latest.json` and `SHA256SUMS.txt`, and publishes a **Draft** GitHub Release for clean-VM verification (see [`packaging/CLEAN_VM_QA_CHECKLIST.md`](../packaging/CLEAN_VM_QA_CHECKLIST.md)).

---

## Packaging & Distribution Manifests

- **winget:** [`packaging/winget/OpenSolen.yaml`](../packaging/winget/OpenSolen.yaml) + automated publisher [`.github/workflows/winget-release.yml`](../.github/workflows/winget-release.yml) (`OpenSolen.OpenSolen`).
- **Scoop:** [`packaging/scoop/opensolen.json`](../packaging/scoop/opensolen.json) for the official `Mo-H101/scoop-opensolen` bucket (persists `portable-data/` and sets `.managed-by-scoop`).
- **Code Signing Governance:** See [CODE_SIGNING_POLICY.md](../CODE_SIGNING_POLICY.md).
- **Contributions & DCO:** All commits require a `Signed-off-by:` trailer (`git commit -s`). See [CONTRIBUTING.md](../CONTRIBUTING.md).
