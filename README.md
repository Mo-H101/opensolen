<div align="center">

<img src="frontend/public/icons/icon.svg" alt="OpenSolen logo" width="88" height="88" />

# OpenSolen

**A calm, local-first AI desktop workbench for Windows — multi-model routing, private memory, Deep Research Studio, and live browser automation.**

`Apache-2.0` · `Windows 10 / 11 x64` · `v2.1.0` · `Zero Telemetry` · [CI Workflow](./.github/workflows/ci.yml)

[Download Latest Release](https://github.com/Mo-H101/opensolen/releases/latest) · [Architecture](./docs/ARCHITECTURE.md) · [Development](./docs/DEVELOPMENT.md) · [Privacy](./PRIVACY.md) · [Security](./SECURITY.md)

</div>

> **Release status:** `v2.1.0` is the current stable release (`v2.0.0` was a pre-release — upgrade in place via `OpenSolen-Setup.exe`).

---

## Visual Overview

<p align="center">
  <img src="docs/images/workspace-dark.png" alt="OpenSolen v2.1.0 Workspace in Dark Atelier Clay theme" width="880" />
  <br />
  <sub><em>OpenSolen v2.1.0 Workspace — Dark Atelier Clay</em></sub>
</p>

| Light Atelier Clay | Embedded Live Browser Split-Pane | Redesigned 7-Tab Settings |
| :---: | :---: | :---: |
| <img src="docs/images/workspace-light.png" alt="OpenSolen v2.1.0 Workspace in Light Atelier Clay theme" width="280" /> | <img src="docs/images/live-browser.png" alt="OpenSolen Embedded Live Browser Split-Pane with Take Over control" width="280" /> | <img src="docs/images/settings.png" alt="OpenSolen Redesigned 7-Tab Settings panel" width="280" /> |

<details>
<summary>System Architecture Diagram</summary>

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

</details>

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

- **Direct Download (Recommended):** Grab `OpenSolen-Setup.exe` (`< 200 MB`, no Python/Node install required) or `OpenSolen-v2.1.0-portable.zip` from [GitHub Releases](https://github.com/Mo-H101/opensolen/releases/latest).
- **WinGet (Pending Microsoft Review):** The `OpenSolen.OpenSolen` manifest is submitted and awaiting review in [microsoft/winget-pkgs#518738](https://github.com/microsoft/winget-pkgs/pull/518738). Once merged, you will be able to install via `winget install OpenSolen.OpenSolen`.
- **Scoop:** Coming soon (official `opensolen` bucket manifest pending publication).

> **Windows SmartScreen & Signing Notice:** `v2.1.0` binaries are currently unsigned while our SignPath Foundation application is under review. If Windows SmartScreen warns *"Windows protected your PC"*, click **More info → Run anyway** after verifying the download with `SHA256SUMS.txt` below.

<details>
<summary>Verify SHA-256 checksum (PowerShell)</summary>

Before running `OpenSolen-Setup.exe` (or `OpenSolen-v2.1.0-portable.zip`), verify its SHA-256 digest against `SHA256SUMS.txt` from the release page:

```powershell
$file = "OpenSolen-Setup.exe"; $actual = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant(); $expected = (Select-String -Path .\SHA256SUMS.txt -Pattern ([regex]::Escape($file))).Line.Split()[0].ToLowerInvariant(); if ($actual -eq $expected) { Write-Host "SHA-256 VERIFIED: $actual" -ForegroundColor Green } else { throw "HASH MISMATCH: expected $expected, got $actual" }
```

</details>

---

## Requirements, Data Location & Uninstall

- **Requirements:** Windows 10 (1903+) or Windows 11 on 64-bit (`x64`) with Microsoft Edge WebView2 Runtime (pre-installed on Windows 11 and modern Windows 10). Python and Node.js are bundled — no separate runtime install is needed.
- **First Run:** Bring your own API keys (Groq, Google AI Studio, OpenRouter, OpenAI, Anthropic, or DeepSeek) and/or connect a local **Ollama** or **LM Studio** instance during onboarding.
- **Data & Binary Locations:**
  - Installed app binaries: `%LOCALAPPDATA%\Programs\OpenSolen`
  - App data, SQLite database, Markdown memory, and DPAPI vault: `%LOCALAPPDATA%\OpenSolen`
  - Portable mode (`OpenSolen-v2.1.0-portable.zip`) keeps all data self-contained inside its extracted folder (`portable-data\`).
  - Source-repo development uses the repository's `workspace/` directory as the default sandboxed task workspace.
- **Clean Uninstall:** Open **Windows Settings → Apps → Installed apps → OpenSolen → Uninstall** to remove binaries from `%LOCALAPPDATA%\Programs\OpenSolen`. To also wipe local chats, memory, and settings, delete `%LOCALAPPDATA%\OpenSolen`. For the Portable ZIP, simply delete the extracted folder.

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

Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/). *(Note: `v2.1.0` binaries are currently unsigned while our SignPath Foundation application is under review; if Windows SmartScreen warns "Windows protected your PC", click **More info → Run anyway** and verify with `SHA256SUMS.txt`.)*
