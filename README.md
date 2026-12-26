<div align="center">

<img src="frontend/public/icons/icon.svg" alt="OpenSolen logo" width="88" height="88" />

# OpenSolen

**A calm, local-first AI desktop workbench for Windows — multi-model routing, private memory, Deep Research Studio, and live browser automation.**

`Apache-2.0` · `Windows 10 / 11 x64` · `v2.0.0` · `Zero Telemetry`

[Download Latest Release](https://github.com/Mo-H101/opensolen/releases/latest) · [Architecture](./docs/ARCHITECTURE.md) · [Development](./docs/DEVELOPMENT.md) · [Privacy](./PRIVACY.md) · [Security](./SECURITY.md)

</div>

---

## Visual Overview

<!-- Drop PNG screenshots into docs/images/ and uncomment when ready:
<p align="center">
  <img src="docs/images/opensolen-workbench.png" alt="OpenSolen Chat & Workspace" width="820" />
</p>
<p align="center">
  <img src="docs/images/opensolen-deep-research.png" alt="OpenSolen Deep Research Studio" width="405" />
  <img src="docs/images/opensolen-live-browser.png" alt="OpenSolen Live Browser Agent" width="405" />
</p>
-->

```mermaid
flowchart LR
    Prompt["Chat & Task Workspace<br/>EN · FA RTL · PDF/Image Drop"] --> Router["Multi-Provider Router<br/>BYOK Cloud + Local Ollama"]
    Prompt --> Research["Deep Research Studio<br/>Plan -> Sources -> PDF Report"]
    Prompt --> Browser["Live Browser Agent<br/>Take Over / Hand Back Control"]
    Prompt <--> Memory["Private Markdown Memory<br/>Editable · [[wikilinks]] · Incognito"]
    Router --> Vault["100% Local Data & DPAPI Vault<br/>Zero Telemetry"]
    Research --> Vault
    Browser --> Vault
    Memory --> Vault
```

---

## Why OpenSolen

- **Local-First & Private:** Zero telemetry, zero background pings (`CATALOG_SYNC_DISABLED=1`), offline bundled fonts, Windows DPAPI secret encryption, and plain-text Markdown memory stored strictly on your device.
- **Multi-Provider Auto Router & BYOK + Local Ollama:** Route across Groq, Google AI Studio, OpenRouter, OpenAI, Anthropic, and DeepSeek with your own keys, or run 100% offline with local **Ollama / LM Studio** models.
- **Deep Research Studio:** Turn complex questions into structured multi-wave investigations (`Plan -> Verified Sources -> Split-Pane Report`) complete with inline source citations and native PDF export.
- **Live Resizable Browser Agent:** Watch Playwright browse in real time inside a split pane, click **Take over control** for logins or manual steps, and **Hand back control** when ready — protected by an SSRF-filtering proxy.
- **Chat & Task Workspace Modes:** Work in a clean chat or switch to Task mode with a sandboxed folder picker, drag-and-drop PDF/image analysis, human-in-the-loop tool approvals, and interactive Mermaid diagram zoom/pan.
- **Personal Intelligence & Cross-Chat Memory:** Transparent, editable Markdown memory (`[[wikilinks]]`) with OWASP ASI06 safeguards and one-click **Incognito mode** whenever you want a clean slate.
- **Bilingual English & Persian RTL + Offline Neural Voices:** First-class English and Persian (`Vazirmatn`) bidirectional layout paired with opt-in offline neural TTS (**Kokoro-82M** English & isolated **Piper** Persian).
- **Crafted Themes:** Switch effortlessly between **Atelier Clay** and **Emerald Pine** in both Dark and Light surfaces.

---

## Quick Install (Windows 10 / 11 x64)

- **Direct Download (Recommended):** Grab `OpenSolen-Setup.exe` (`< 200 MB`, no Python/Node install required) or `OpenSolen-v2.0.0-Portable.zip` from [GitHub Releases](https://github.com/Mo-H101/opensolen/releases/latest).
- **winget:**
  ```powershell
  winget install OpenSolen.OpenSolen
  ```
- **Scoop:**
  ```powershell
  scoop bucket add opensolen https://github.com/Mo-H101/scoop-opensolen
  scoop install opensolen/opensolen
  ```

<details>
<summary>Verify SHA-256 checksum (PowerShell)</summary>

Before running `OpenSolen-Setup.exe` (or `OpenSolen-v2.0.0-Portable.zip`), verify its SHA-256 digest against `SHA256SUMS.txt` from the release page:

```powershell
$file = "OpenSolen-Setup.exe"; $actual = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant(); $expected = (Select-String -Path .\SHA256SUMS.txt -Pattern ([regex]::Escape($file))).Line.Split()[0].ToLowerInvariant(); if ($actual -eq $expected) { Write-Host "SHA-256 VERIFIED: $actual" -ForegroundColor Green } else { throw "HASH MISMATCH: expected $expected, got $actual" }
```

</details>

---

## Documentation & Policies

| Document | Description |
| --- | --- |
| [Architecture](./docs/ARCHITECTURE.md) | Tauri v2 + FastAPI system architecture, Mermaid diagram, Tier 1/Tier 2 packs, SQLite WAL/FTS5, and security invariants |
| [Development & Release Guide](./docs/DEVELOPMENT.md) | Local dev setup, test & compliance gates, performance benchmarks, 5-job release pipeline, and winget/Scoop packaging |
| [Privacy Policy](./PRIVACY.md) | Zero-telemetry pledge, on-device vs. outbound data flows, and free-tier provider notices |
| [Security Policy](./SECURITY.md) | Private vulnerability reporting, DPAPI vault, IPC auth, CSP/EchoLeak defense, and threat scope |
| [Code Signing Policy](./CODE_SIGNING_POLICY.md) | SignPath Foundation OSS signing scope, governance, and third-party binary rules |
| [Contributing](./CONTRIBUTING.md) | Contribution workflow and DCO (`Signed-off-by:`) requirement |
| [Disclaimer](./DISCLAIMER.md) & [Remote Access](./REMOTE_ACCESS.md) | Usage disclaimers and optional LAN/mobile PWA access guide |

---

## License & Attribution

OpenSolen is open-source software licensed under the **Apache License, Version 2.0** — see [LICENSE](./LICENSE), [NOTICE](./NOTICE), [THIRD_PARTY_LICENSES.txt](./THIRD_PARTY_LICENSES.txt), and [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md).

Free code signing provided by SignPath.io, certificate by SignPath Foundation.
