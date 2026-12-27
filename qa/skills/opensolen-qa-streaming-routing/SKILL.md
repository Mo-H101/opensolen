---
name: opensolen-qa-streaming-routing
description: "QA-02: Verify OpenSolen v2.0.0 SSE anti-buffering headers, Ctrl+R mid-stream 40/40 token resume, HTTP 429 provider failover under 500ms, and local Ollama (:11434) & LM Studio (:1234) discovery and offline handling."
compatibility: "Windows 10/11, PowerShell 5.1+, Python 3.11+, FastAPI (:8080), FreeLLMAPI (:3001)"
allowed-tools: "Read Write Bash Grep Glob"
metadata:
  qa-id: "QA-02"
  check-count: 4
  target-version: "2.0.0"
---

# QA-02 — Streaming SSE, Mid-Stream Resume & Model Routing Verification

Run all 4 checks against the OpenSolen backend (`127.0.0.1:8080`) and FreeLLMAPI router (`127.0.0.1:3001`), then emit `qa/evidence/<run_id>/QA-02.evidence.json`.

## Checks & Strict Thresholds

### QA-02.1 — SSE Anti-Buffering Headers & Chunk Cadence (`P0`)
- Verify `/api/chat` SSE responses return `Content-Type: text/event-stream`, `Cache-Control: no-cache`, and `X-Accel-Buffering: no`, and flush incremental token chunks without proxy/middleware buffering.
- Command (PowerShell 5.1):
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_chat_streaming_v2.py -v
  ```
- **Pass:** Required SSE anti-buffering headers present on every streaming response and inter-chunk cadence shows incremental streaming (not single-shot buffered payload).

### QA-02.2 — `Ctrl+R` Mid-Stream `40/40` Token Resume (`P0`)
- Verify refreshing the frontend (`Ctrl+R`) mid-generation reconnects to the active stream/persisted partial assistant turn and delivers `40/40` expected tokens with zero duplication or dropped tail.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_chat_streaming_v2.py tests/test_functional_fixes.py -v
  ```
- **Pass:** `40/40` tokens recovered cleanly after mid-stream reload with zero duplicate chunks and persisted DB parity.

### QA-02.3 — HTTP 429 Failover `< 500ms` (`P0`)
- Verify that when an upstream provider returns `HTTP 429`, the router/backend fails over to the next healthy provider or model candidate in `< 500ms` without crashing the SSE stream or exposing raw API keys.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_router_key_sync.py tests/test_phase8_search_routing_export.py -v
  ```
- **Pass:** Failover switch latency `< 500ms` (measured via test/probe timestamps), stream completes cleanly, and `0` secrets leaked in error frames.

### QA-02.4 — Ollama (`:11434`) & LM Studio (`:1234`) Discovery, Dialect & Offline Handling (`P1`)
- Verify local runtime discovery probes `127.0.0.1:11434` (Ollama) and `127.0.0.1:1234` (LM Studio), maps OpenAI-compatible vs. Ollama dialects accurately, and degrades gracefully (non-blocking UI status, no 500 crash) when either local server is offline.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_onboarding_and_settings.py tests/test_task_u_fixes.py -v
  ```
- **Pass:** Local discovery succeeds when services are up and returns clean offline status in `< 2s` when ports `:11434` / `:1234` are closed.

## Evidence Output
Write `qa/evidence/<run_id>/QA-02.evidence.json` conforming to the OpenSolen QA Evidence v1.0.0 schema (`skill_id: "QA-02"`, `skill_name: "opensolen-qa-streaming-routing"`, 4 check entries `QA-02.1`..`QA-02.4`).
