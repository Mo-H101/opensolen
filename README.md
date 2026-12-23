# OpenSolen (`v2.0.0`)

**OpenSolen** is a local-first, **Apache-2.0** Windows AI desktop workbench designed for speed, privacy, and everyday depth. It pairs a warm *Atelier Clay* editorial interface with native Markdown memory, free multi-provider routing, local model support, and defense-in-depth desktop security.

## Highlights

- **Warm *Atelier Clay* Editorial UI:** Accessible, zero-CDN desktop interface with bundled offline variable fonts (`Inter`, `JetBrains Mono`, `Vazirmatn`), comfortable/compact density, and full **bilingual English & Persian (RTL)** layout support.
- **Native Markdown Memory (`[[wikilinks]]`):** Built-in local memory engine backed by plain `.md` files, Persian/English SQLite FTS5 full-text search, and optional ChromaDB vector retrieval — no external memory server required.
- **Built-In Free Multi-Provider Router + Local Models:** Ships with an isolated FreeLLMAPI router supporting Groq, Google AI Studio, OpenRouter, OpenAI, Anthropic, DeepSeek, and local **Ollama / LM Studio** endpoints.
- **Zero-Loopback-Trust Security & Windows DPAPI Vault:** Per-session CSPRNG IPC tokens (`X-OpenSolen-IPC-Token`), HMAC-SHA256 health proofs (`X-OpenSolen-Health-Proof`), Windows `CryptProtectData` (DPAPI) secret encryption at rest, strict WebView2 CSP, MCP tool schema pinning, and SSRF-filtered browser automation.
- **Notebooks, Agent Mode & PDF Export:** Organize project files and PDFs into RAG-indexed notebooks, run policy-gated tools with human-in-the-loop approval, and export mixed EN/FA + KaTeX + Mermaid conversations via native WebView2 `PrintToPdf`.

---

## Zero Telemetry & Privacy Guarantee

- **Telemetry: Disabled.** OpenSolen collects zero analytics, crash reports, usage metrics, or device identifiers.
- **Zero Unsolicited Background Requests:** `CATALOG_SYNC_DISABLED=1` is enforced by default; all UI fonts and assets are bundled offline.
- **Full Transparency:** Review our [Privacy Policy](./PRIVACY.md), [Security Policy](./SECURITY.md), [Code Signing Policy](./CODE_SIGNING_POLICY.md), and [Disclaimer](./DISCLAIMER.md).

Free code signing provided by SignPath.io, certificate by SignPath Foundation.

---

## Installation (Windows 10 / 11 x64)

### 1. Windows Installer (`< 200 MB`, Recommended)
Download `OpenSolen-Setup.exe` from the [GitHub Releases](https://github.com/Mo-H101/opensolen/releases/latest) page and run it. No Python, Node.js, or Visual C++ Redistributable installation is required.

### 2. Portable `.zip` (USB / Zero-Install)
Download `OpenSolen-v2.0.0-Portable.zip` from [GitHub Releases](https://github.com/Mo-H101/opensolen/releases/latest), extract anywhere, and run `OpenSolen.exe`. All app data stays inside `portable-data/` beside the executable.

### 3. `winget`
```powershell
winget install OpenSolen.OpenSolen
```

### 4. Official Scoop Bucket
```powershell
scoop bucket add opensolen https://github.com/Mo-H101/scoop-opensolen
scoop install opensolen/opensolen
```

### Day-1 `v2.0.0` SHA-256 Verification (Before SignPath Signing Graduates in `v2.0.1`)
Before running `OpenSolen-Setup.exe` (or `OpenSolen-v2.0.0-Portable.zip`), verify its SHA-256 digest against `SHA256SUMS.txt` from the release page in PowerShell:

```powershell
$file = "OpenSolen-Setup.exe"; $actual = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant(); $expected = (Select-String -Path .\SHA256SUMS.txt -Pattern ([regex]::Escape($file))).Line.Split()[0].ToLowerInvariant(); if ($actual -eq $expected) { Write-Host "SHA-256 VERIFIED: $actual" -ForegroundColor Green } else { throw "HASH MISMATCH: expected $expected, got $actual" }
```

---

## Optional Feature Packs (100% Opt-In Post-Install)

Core installation stays lean (`< 200 MB`) and zero-copyleft. Optional packs can be downloaded on demand from **Settings -> Packs & Runtimes** (every download is SHA-256 verified):

| Pack | Purpose | Notes |
| --- | --- | --- |
| **Kokoro-82M (English TTS)** | Offline neural English voice synthesis via `sherpa-onnx` | Apache-2.0; runs locally on CPU |
| **Persian Piper Helper (`fa_IR`)** | Process-isolated offline Persian neural TTS (`piper-helper.exe --stdio`) | Strictly opt-in; never bundled in core installer |
| **`bge-small-en-v1.5` RAG Pack** | Local dense embeddings for PDF/Markdown Notebook RAG & semantic memory | MIT; runs offline via ONNX/sentence-transformers |
| **Playwright Browser Agent** | Isolated web automation MCP routed through OpenSolen's SSRF-filtering proxy | Blocks private/loopback/metadata IP ranges |

---

## Local Development & Testing

Prerequisites: **Windows 10/11**, **Python 3.12+**, **Node.js 24 LTS**, and **Rust stable** (with Tauri CLI v2).

```powershell
# 1. Configure environment (optional; provider keys are stored in the encrypted DPAPI vault)
Copy-Item backend\env.example backend\.env

# 2. Backend tests & zero-copyleft wheel gate
Set-Location backend; .\.venv\Scripts\pytest -v
Set-Location backend; .\.venv\Scripts\python ..\scripts\check_python_wheels.py

# 3. Frontend accessibility lint, unit tests & production build
Set-Location frontend; npm run lint:a11y
Set-Location frontend; npm test -- --run
Set-Location frontend; npm run build

# 4. Rust Tauri shell tests
Set-Location desktop\src-tauri; cargo test

# 5. Regenerate & verify compliance notices (THIRD_PARTY_LICENSES.txt, NOTICE, licenses.json)
Set-Location backend; .\.venv\Scripts\python ..\scripts\build_notices.py --verify-clean
```

---

## License

OpenSolen is licensed under the **Apache License, Version 2.0**. See [LICENSE](./LICENSE), [NOTICE](./NOTICE), and [THIRD_PARTY_LICENSES.txt](./THIRD_PARTY_LICENSES.txt). Contributions require a `Signed-off-by:` DCO trailer — see [CONTRIBUTING.md](./CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md).
