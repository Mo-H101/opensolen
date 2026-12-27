---
name: opensolen-qa-offline-tts-remote-auth
description: "QA-07: Verify OpenSolen v2.0.0 100% offline Kokoro EN (24kHz) & Piper FA (22.05kHz) TTS WAV/RTF, Tailscale (100.64.0.0/10) & loopback socket binding with fail-closed no-auth guard, OWASP Argon2id v=19 audit, and 25-login burst rate-limit with <200 MiB RAM cap."
compatibility: "Windows 10/11, PowerShell 5.1+, Python 3.11+, FastAPI (:8080)"
allowed-tools: "Read Write Bash Grep Glob"
metadata:
  qa-id: "QA-07"
  check-count: 4
  target-version: "2.0.0"
---

# QA-07 — Offline Bilingual TTS & Remote Access Auth Hardening Verification

Run all 4 checks against the OpenSolen TTS engine and remote authentication middleware, then emit `qa/evidence/<run_id>/QA-07.evidence.json`.

## Checks & Strict Thresholds

### QA-07.1 — 100% Offline Kokoro EN (`24kHz`) & Piper FA (`22.05kHz`) WAV / RTF (`P0`)
- Verify local TTS synthesis runs 100% offline (zero external network calls) for both Kokoro English (`24000 Hz` PCM WAV) and Piper Persian (`22050 Hz` PCM WAV), producing valid `RIFF`/`WAVE` headers and real-time factor `RTF < 1.0`.
- Command (PowerShell 5.1):
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_tts.py tests/test_pdf_and_tts_v2.py -v
  ```
- **Pass:** Valid WAV output at `24000 Hz` (EN) and `22050 Hz` (FA), `0` outbound network calls, and `RTF < 1.0`.

### QA-07.2 — Tailscale (`100.64.0.0/10`) & Loopback Socket Binding + Fail-Closed No-Auth Check (`P0`)
- Verify default mode binds strictly to `127.0.0.1:8080`; Tailscale/LAN remote mode refuses to bind non-loopback interfaces when `OPENSOLEN_ACCESS_TOKEN` / password auth is unconfigured (fail-closed), and restricts trusted remote peers appropriately.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_auth_and_remote.py tests/test_security_remote_auth.py -v
  ```
- **Pass:** Non-loopback start without auth fails closed; unauthenticated remote requests return `401`/`403`.

### QA-07.3 — OWASP Argon2id (`v=19`) Parameter Audit (`P0`)
- Verify password hashing uses Argon2id (`$argon2id$v=19$...`) meeting OWASP minimums (`m >= 19456` KiB / 19 MiB, `t >= 2`, `p >= 1`), constant-time verification, and zero plaintext password storage.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_security_remote_auth.py -v
  ```
- **Pass:** Argon2id `v=19` parameters meet or exceed OWASP floor; `0` weak hashes (`sha256`/`md5`/plain) accepted.

### QA-07.4 — 25-Login Burst Rate-Limit & `< 200 MiB` RAM Cap (`P0`)
- Fire a 25-request rapid login burst against the auth endpoint and verify brute-force rate limiting triggers `HTTP 429` with `Retry-After` while backend RSS stays `< 200 MiB` (preventing Argon2id concurrency DoS).
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_security_remote_auth.py tests/test_auth_and_remote.py -v
  ```
- **Pass:** Rate limiter returns `429` before burst completes and peak RSS delta remains `< 200 MiB`.

## Evidence Output
Write `qa/evidence/<run_id>/QA-07.evidence.json` conforming to the OpenSolen QA Evidence v1.0.0 schema (`skill_id: "QA-07"`, `skill_name: "opensolen-qa-offline-tts-remote-auth"`, 4 check entries `QA-07.1`..`QA-07.4`).
