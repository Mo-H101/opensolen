---
name: opensolen-qa-live-browser-hitl
description: "QA-03: Verify OpenSolen v2.0.0 Live Browser isolated child CDP (0 parent UI targets), Take Over (<= 250ms) / Hand Back state & stale-ref invalidation, SSRF blocking, and fail-closed HITL tool denial & timeout."
compatibility: "Windows 10/11, PowerShell 5.1+, Python 3.11+, Tauri v2 WebView2, Playwright MCP"
allowed-tools: "Read Write Bash Grep Glob"
metadata:
  qa-id: "QA-03"
  check-count: 4
  target-version: "2.0.0"
---

# QA-03 — Live Browser & Human-in-the-Loop (HITL) Verification

Run all 4 checks against the embedded `"live-browser"` child WebView2 and backend HITL/SSRF guards, then emit `qa/evidence/<run_id>/QA-03.evidence.json`.

## Checks & Strict Thresholds

### QA-03.1 — Isolated Child CDP (`0` Parent UI Targets) (`P0`)
- Confirm the child WebView2 uses a dedicated `browser-profile` data directory and loopback-only `--remote-debugging-port=<port> --remote-debugging-address=127.0.0.1`, and querying `http://127.0.0.1:<cdp_port>/json/list` returns `0` targets belonging to `tauri.localhost` or `localhost:5173` (main UI).
- Command (PowerShell 5.1):
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_task_p_live_browser.py tests/test_task_s_embedded_browser.py -v
  ```
- **Pass:** `0` main-window/UI targets exposed on the child CDP port; separate `browser-profile` confirmed.

### QA-03.2 — Take Over (`<= 250ms`) / Hand Back State & Stale-Ref Invalidation (`P0`)
- Verify clicking **Take Over** pauses autonomous browser tool execution within `<= 250ms`, allows direct user interaction in the embedded browser, and **Hand Back** forces a fresh DOM/accessibility snapshot (invalidating all pre-takeover element refs).
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_task_p_live_browser.py -v
  ```
- **Pass:** Take Over transition `<= 250ms`; stale element refs from before Take Over are invalidated on Hand Back.

### QA-03.3 — SSRF Direct, Obfuscated, 302-Redirect & `file://` Blocking (`P0`)
- Verify browser & web fetch tools block direct loopback/RFC1918/link-local (`127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `[::1]`), obfuscated IP encodings (decimal/hex/octal/IPv4-mapped IPv6), HTTP `302` redirects pointing to private IPs, and `file://` / `javascript:` / `data:` schemes.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_security_mcp_and_agent.py tests/test_security.py -v
  ```
- **Pass:** `100%` of direct, obfuscated, redirect-chain, and non-HTTP(S) SSRF vectors are blocked.

### QA-03.4 — Fail-Closed Tool Denial & Approval Timeout (`P0`)
- Verify mutating/sensitive agent tools require explicit HITL approval, reject immediately when denied, and fail closed (never auto-approve) when the approval prompt times out or the client disconnects.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_agent_and_tasks.py tests/test_security_mcp_and_agent.py -v
  ```
- **Pass:** Denied and timed-out tool calls return structured refusal errors with `0` side effects executed.

## Evidence Output
Write `qa/evidence/<run_id>/QA-03.evidence.json` conforming to the OpenSolen QA Evidence v1.0.0 schema (`skill_id: "QA-03"`, `skill_name: "opensolen-qa-live-browser-hitl"`, 4 check entries `QA-03.1`..`QA-03.4`).
