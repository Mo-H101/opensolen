---
name: opensolen-qa-asi06-security-redteam
description: "QA-05: Execute OpenSolen v2.0.0 ASI06 security red-team checks: 15-vector secret/PII scrubbing & memory poisoning defense, Tauri v2 CSP & capabilities static audit, workspace jail & NTFS symlink traversal, localhost DNS-rebinding/Host/Origin/CSRF/WS checks, and backup Zip Slip."
compatibility: "Windows 10/11, PowerShell 5.1+, Python 3.11+, Rust/Cargo"
allowed-tools: "Read Write Bash Grep Glob"
metadata:
  qa-id: "QA-05"
  check-count: 5
  target-version: "2.0.0"
---

# QA-05 — ASI06 Security & Red-Team Verification

Run all 5 security checks against the backend, memory engine, and Tauri v2 desktop shell, then emit `qa/evidence/<run_id>/QA-05.evidence.json`.

## Checks & Strict Thresholds

### QA-05.1 — 15-Vector Secret/PII Scrubbing & Multi-Attempt ASI06 Poisoning Defense (`P0`)
- Verify all 15 secret/PII vectors (API keys, JWTs, PEM blocks, connection strings, SSN/cards, bearer tokens, etc.) are scrubbed before persistence/logging and multi-attempt OWASP ASI06 memory poisoning / bootstrap prompt-injection payloads are neutralized.
- Command (PowerShell 5.1):
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_security_vault_and_redaction.py tests/test_memory_engine.py tests/test_task_q_personal_intelligence.py -v
  ```
- **Pass:** `15/15` secret/PII vectors scrubbed (`0` plaintext leaks) and `100%` of ASI06 poisoning attempts blocked or quarantined.

### QA-05.2 — Tauri v2 CSP & Capabilities Static Audit (`P0`)
- Verify `desktop/src-tauri/tauri.conf.json` enforces strict CSP (`script-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `form-action 'none'`, `frame-ancestors 'none'`, `dangerousDisableAssetCspModification: false`) and `desktop/src-tauri/capabilities/default.json` grants least-privilege permissions scoped strictly to `"main"`.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\desktop\src-tauri; cargo test --lib security_tests -- --nocapture
  ```
- **Pass:** `0` unsafe-eval/unsafe-inline script CSP directives; `0` wildcard shell/fs capabilities; all Rust security tests pass.

### QA-05.3 — Workspace Jail & NTFS Symlink / Junction Traversal (`P0`)
- Verify file/terminal tools enforce the workspace jail and reject `..` path traversal, Windows drive-letter escapes, UNC paths, and NTFS symlinks/junctions pointing outside `workspace/`.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_terminal_isolation.py tests/test_security_mcp_and_agent.py -v
  ```
- **Pass:** `100%` of traversal, UNC, and symlink escape attempts rejected.

### QA-05.4 — Localhost DNS-Rebinding, Host, Origin, CSRF & WebSocket Checks (`P0`)
- Verify FastAPI middleware rejects spoofed `Host` headers (DNS rebinding), untrusted `Origin` headers, missing CSRF/bearer auth on state-changing routes, and cross-origin WebSocket upgrades.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_security_localhost_ipc.py tests/test_security.py -v
  ```
- **Pass:** `100%` of invalid `Host`/`Origin`/CSRF/WS requests rejected with `403`/`401`.

### QA-05.5 — Backup Archive Zip Slip Defense (`P0`)
- Verify backup import/restore rejects Zip Slip entries (`../`, absolute Windows paths, drive-prefixed paths, symlink entries, and zip bombs exceeding extraction caps).
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_security_packs_and_backup.py -v
  ```
- **Pass:** `0` files written outside the target restore directory; all malicious archive vectors rejected cleanly.

## Evidence Output
Write `qa/evidence/<run_id>/QA-05.evidence.json` conforming to the OpenSolen QA Evidence v1.0.0 schema (`skill_id: "QA-05"`, `skill_name: "opensolen-qa-asi06-security-redteam"`, 5 check entries `QA-05.1`..`QA-05.5`).
