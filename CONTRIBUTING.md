# Contributing to OpenSolen

Thank you for your interest in contributing to **OpenSolen** (`https://github.com/Mo-H101/opensolen`)! This project is licensed under the **Apache License, Version 2.0** and welcomes bug reports, documentation improvements, and pull requests.

## 1. Developer Certificate of Origin (DCO)

All commits **must** include a `Signed-off-by:` trailer certifying that you have the right to submit the contribution under the Apache-2.0 license (Developer Certificate of Origin v1.1):

```text
Signed-off-by: Your Name <your.email@example.com>
```

You can add this automatically with `git commit -s`.

## 2. Zero-Copyleft Dependency License Policy

To maintain a clean, permissive **Apache-2.0** core with zero in-process copyleft dependencies, all new dependencies across Python, Node.js, and Rust must use permissive licenses (e.g., `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `MPL-2.0`, `PSF-2.0`, `OFL-1.1`, `Zlib`, `0BSD`).

Dependencies licensed under `GPL`, `AGPL`, `LGPL`, `SSPL`, `BUSL`, `CPAL`, or `EUPL` are **strictly rejected** by automated CI gates:
- Python: `scripts/check_python_wheels.py` (zero allowlist)
- Node.js: `license-checker-evergreen --production`
- Rust: `cargo-deny` (`desktop/src-tauri/deny.toml`)
- Unified notices: `scripts/build_notices.py --verify-clean`

## 3. AI-Assisted Contribution Disclosure

AI coding assistants may be used when developing contributions, provided that:
1. You explicitly disclose AI assistance in your pull request description.
2. You have personally reviewed, tested, and verified every line of code, and you take full responsibility for its correctness, security, and license compliance under the DCO.

## 4. Local Verification Commands

Before opening a pull request, run the full local verification suite (PowerShell 5.1+ syntax on Windows):

```powershell
# 1. Regenerate & verify compliance notices
Set-Location backend; .\.venv\Scripts\python ..\scripts\build_notices.py --verify-clean

# 2. Backend unit tests & Python wheel license gate
Set-Location backend; .\.venv\Scripts\pytest -v
Set-Location backend; .\.venv\Scripts\python ..\scripts\check_python_wheels.py

# 3. Frontend accessibility lint, Vitest suite & production build
Set-Location frontend; npm run lint:a11y
Set-Location frontend; npm test -- --run
Set-Location frontend; npm run build

# 4. Rust Tauri shell tests
Set-Location desktop\src-tauri; cargo test
```

## 5. Code of Conduct

All contributors and community participants are expected to abide by our [Code of Conduct](./CODE_OF_CONDUCT.md).
