# OpenSolen Architecture

OpenSolen is a local-first Windows desktop AI workbench built on **Tauri v2 (Rust)**, **React + TypeScript (Vite)**, **FastAPI (Python 3.12)**, and an isolated **FreeLLMAPI** multi-provider model router (Node.js 24 LTS). All user data, memory, notebooks, and credentials stay on the local machine by default.

---

## High-Level System Architecture

```mermaid
flowchart TB
    subgraph Desktop["Tauri v2 Desktop Shell (Rust / WebView2)"]
        UI["React + TypeScript UI<br/>Atelier Clay & Emerald Pine · EN / FA RTL"]
        Tray["System Tray, Job Object & Power Manager"]
        PDF["Native WebView2 PrintToPdf Export"]
        IPC["IPC Token & Health Proof Guard"]
    end

    subgraph Backend["FastAPI Local Backend (127.0.0.1, Python 3.12)"]
        API["REST & SSE Streaming API"]
        RouterSync["Provider & Router Key Sync"]
        Research["Deep Research Studio<br/>Plan -> Multi-Wave Sources -> Report"]
        PI["Personal Intelligence (OWASP ASI06)<br/>Taint Guard, Suppression & Incognito"]
        Memory["Native Markdown Memory Engine<br/>Plain .md + [[wikilinks]] + FTS5"]
        BrowserSvc["Live Browser Service<br/>Playwright + SSRF Proxy + Control Handoff"]
        MCP["MCP Tool Manager<br/>Schema Pinning + Human Approval Broker"]
        Vault["Windows DPAPI Secret Vault<br/>CryptProtectData + Log Redactor"]
    end

    subgraph Storage["Local Persistence (%LOCALAPPDATA%\\OpenSolen or portable-data)"]
        SQLite["SQLite (WAL + FTS5 + DEFENSIVE)<br/>Threads, Messages, Notebooks, Tasks"]
        MDVault["Markdown Memory & Workspace Files"]
        Packs["Tier 2 Opt-In Packs<br/>Kokoro TTS · Piper FA · bge-small · Playwright"]
    end

    subgraph Models["Model Backends"]
        Router["Isolated FreeLLMAPI Router (Node.js 24)<br/>CATALOG_SYNC_DISABLED=1"]
        LocalLLM["Local Ollama / LM Studio"]
        CloudLLM["BYOK Cloud Providers<br/>Groq · Google AI Studio · OpenRouter · OpenAI · Anthropic · DeepSeek"]
    end

    UI <-->|"X-OpenSolen-IPC-Token"| IPC
    IPC <-->|"127.0.0.1 + HMAC Health Proof"| API
    UI --> PDF
    Tray --> Backend
    Tray --> Router

    API --> Research
    API --> PI
    API --> Memory
    API --> BrowserSvc
    API --> MCP
    API --> RouterSync
    API --> Vault

    Memory <--> MDVault
    Memory <--> SQLite
    API <--> SQLite
    BrowserSvc --> Packs
    API --> Packs

    RouterSync --> Router
    Router --> CloudLLM
    API --> LocalLLM
```

---

## Core Subsystems

### 1. Tauri v2 Desktop Shell (`desktop/src-tauri/`)
- **Process Supervision & Job Objects (`job_object.rs`, `services.rs`):** Launches and supervises the bundled Python FastAPI backend and Node.js FreeLLMAPI router inside a Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) so child processes never leak as orphans on exit or crash.
- **Zero-Loopback-Trust IPC:** Generates a per-session CSPRNG secret (`X-OpenSolen-IPC-Token`) and verifies backend readiness with HMAC-SHA256 health proofs (`X-OpenSolen-Health-Proof`). Loopback binding (`127.0.0.1`) is never trusted on its own.
- **Power & Tray Management (`power_manager.rs`):** Supports minimize-to-tray with low idle memory footprint and clean shutdown hooks.
- **Native PDF Export (`pdf_export.rs`):** Exports mixed English/Persian RTL, KaTeX math, and Mermaid diagrams cleanly via WebView2 `PrintToPdf`.

### 2. FastAPI Backend & Model Router (`backend/app/`, `router/`)
- **Multi-Provider Routing (`router_key_sync.py`, `freellmapi_client.py`):** Connects to the isolated FreeLLMAPI Node.js router (with `CATALOG_SYNC_DISABLED=1` enforced by default to guarantee zero unsolicited network traffic) and supports direct local **Ollama / LM Studio** endpoints alongside BYOK cloud keys.
- **Deep Research Studio (`services/research.py`):** Structured multi-stage research pipeline (`Plan -> Multi-Wave Verified Sources -> Split-Pane Report`) with live progress streaming, source citation pills, and PDF export.
- **Chat & Task Modes (`services/chat/`, `services/tasks/`):** Supports streaming SSE responses, message branching/regeneration, drag-and-drop PDF/image analysis, sandboxed workspace folder access, and policy-gated agent tools.

### 3. Native Markdown Memory & Personal Intelligence (`services/memory_engine/`, `services/personal_intelligence.py`)
- **Plain-Text Markdown Storage:** Memories are stored as human-readable `.md` files with YAML frontmatter and `[[wikilinks]]`, indexed locally with SQLite FTS5 (supporting both English and Persian normalization) and optional dense embeddings.
- **OWASP ASI06 Hardening:** Personal Intelligence enforces provenance tagging, taint guards (`services/security/taint_guard.py`), explicit user memory review/suppression, and first-class **Incognito mode** (which suppresses memory reads and writes for sensitive conversations).

### 4. Live Resizable Browser Agent (`services/browser_live.py`, `services/security/ssrf_proxy.py`)
- **Playwright Live View & Control Handoff:** Streams live browser frames into a resizable split pane (`LiveBrowserPane.tsx`) and lets the user click **Take over control** (for logins, CAPTCHAs, or manual edits) and **Hand back control** seamlessly.
- **SSRF-Filtering Proxy:** Routes browser automation traffic through a local proxy that blocks private, loopback, link-local, and cloud metadata IP ranges (`127.0.0.0/8`, `10.0.0.0/8`, `169.254.169.254`, `::1`, etc.) and restricts unsafe protocols.

### 5. SQLite Persistence & Tuning (`backend/app/database/`)
- **SQLite WAL + FTS5 + Defensive Mode (`sqlite_tuning.py`):** Uses Write-Ahead Logging (WAL), FTS5 full-text search indexes, versioned schema migrations (`v001`–`v017`), and defensive SQLite pragmas.
- **Atomic Backup & Restore (`services/backup.py`):** Validates archive paths (rejecting symlinks and traversal) and runs `PRAGMA integrity_check` before swapping active databases.

---

## Tier 1 Core vs. Tier 2 Opt-In Packs

OpenSolen keeps the core Windows installer lean (`< 200 MB`) and strictly zero-copyleft. Heavier or optional runtimes are downloaded strictly on demand from **Settings -> Packs & Runtimes** and verified via SHA-256 (`backend/app/services/packs/packs-manifest.json`):

| Tier | Component | Purpose | License / Isolation |
| --- | --- | --- | --- |
| **Tier 1 (Core)** | Tauri v2 shell, React UI, offline `@fontsource-variable` fonts, FastAPI backend, FreeLLMAPI router, SQLite WAL/FTS5, Markdown Memory | Full chat, routing, notebooks, Deep Research, and local memory out of the box | Apache-2.0 / permissive; zero-copyleft gated |
| **Tier 2 (Opt-In)** | **Kokoro-82M (English TTS)** | Offline neural English speech via `sherpa-onnx` on CPU | Apache-2.0; downloaded on demand |
| **Tier 2 (Opt-In)** | **Persian Piper Helper (`fa_IR`)** | Offline Persian neural TTS via process-isolated `piper-helper.exe --stdio` | Strictly opt-in subprocess; never bundled in core |
| **Tier 2 (Opt-In)** | **`bge-small-en-v1.5` RAG Pack** | Local dense embeddings for PDF/Markdown Notebook RAG & semantic memory | MIT; runs offline via ONNX |
| **Tier 2 (Opt-In)** | **Playwright Browser Agent** | Isolated web automation routed through OpenSolen's SSRF-filtering proxy | Downloaded on demand |

---

## Security Invariants

For full vulnerability reporting and threat-model details, see [SECURITY.md](../SECURITY.md) and [PRIVACY.md](../PRIVACY.md):

- **Zero Telemetry:** No analytics, crash reporting, or background pings (`Telemetry: Disabled`, `CATALOG_SYNC_DISABLED=1`).
- **Windows DPAPI Vault:** Provider keys and secrets are encrypted at rest with `CryptProtectData` scoped to the current Windows user; logs pass through automated secret redaction.
- **EchoLeak & Prompt-Injection Defense:** Strict WebView2 Content Security Policy (`default-src 'self'`, `img-src 'self' blob: data:`, `object-src 'none'`, `frame-ancestors 'none'`) blocks markdown-based data exfiltration.
- **MCP Tool Schema Pinning:** MCP server tool definitions are hashed and pinned to detect and block silent schema rug-pulls before execution.
- **Human-in-the-Loop Approvals:** Destructive or external agent actions pause behind explicit approval cards (`ToolApprovalCard.tsx`).
