---
name: opensolen-qa-data-soak-perf
description: "QA-08: Verify OpenSolen v2.0.0 16-thread SQLite WAL storm + crash recovery & FTS5 integrity, WebView2 TrySuspend dead-renderer recovery & EcoQoS, 30-min soak telemetry (<1.5 MB/min), 5-run cold startup P95, and strict 500 kB Vite chunk gate."
compatibility: "Windows 10/11, PowerShell 5.1+, Python 3.11+, Node 20+, Vite 6, SQLite3"
allowed-tools: "Read Write Bash Grep Glob"
metadata:
  qa-id: "QA-08"
  check-count: 5
  target-version: "2.0.0"
---

# QA-08 — Data Integrity, Soak Stability & Performance Gate Verification

Run all 5 checks across SQLite WAL storage, desktop runtime recovery, soak telemetry, cold startup latency, and Vite bundle budgets, then emit `qa/evidence/<run_id>/QA-08.evidence.json`.

## Checks & Strict Thresholds

### QA-08.1 — 16-Thread SQLite WAL Storm + Hard-Kill Crash Recovery & FTS5 Integrity (`P0`)
- Execute concurrent 16-thread read/write bursts against SQLite in `WAL` mode (`busy_timeout`), simulate hard termination during writes, reopen DB, and run `PRAGMA integrity_check;` plus FTS5 `integrity-check`.
- Command (PowerShell 5.1):
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_migrations_and_concurrency.py tests/test_sqlite_tuning.py -v
  ```
- **Pass:** `0` `SQLITE_BUSY` unhandled errors, `PRAGMA integrity_check` returns `ok`, and FTS5 integrity check passes after crash recovery.

### QA-08.2 — WebView2 `TrySuspend` Dead-Renderer Recovery & EcoQoS Check (`P1`)
- Verify background/idle WebView2 suspension (`TrySuspend`) and renderer-process-exited recovery reload the UI cleanly without losing active session metadata, and confirm EcoQoS/efficiency mode does not starve active SSE streams.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\backend; .\.venv\Scripts\pytest tests/test_performance_and_shutdown_v2.py -v
  ```
- **Pass:** Renderer crash/suspend recovers automatically to interactive UI; active SSE stream does not stall under background QoS.

### QA-08.3 — 30-Minute Soak Telemetry (`< 1.5 MB/min` Memory Growth) (`P1`)
- Run a 30-minute steady-state workload (periodic chat/health/search probes) sampling backend + WebView2 working set every 60s and compute linear memory growth slope.
- **Pass:** Combined working-set slope `< 1.5 MB/min`, `0` unhandled exceptions, and stable FD/handle count.

### QA-08.4 — 5-Run Cold Startup Latency P95 (`P1`)
- Measure 5 consecutive cold launches of `OpenSolen.exe` from process spawn to `/api/health` HTTP 200 + main UI interactive paint, recording P50 and P95 latency.
- **Pass:** P95 cold startup latency meets release budget (`<= 8.0s` warm-cache / `<= 12.0s` cold) with `5/5` successful boots.

### QA-08.5 — Strict `500 kB` Vite Chunk & Anti-Bypass Check (`P0`)
- Build `frontend/` (`npm run build`) and verify `vite.config.ts` does not raise `chunkSizeWarningLimit` above `500` kB and no emitted JS bundle in `frontend/dist/assets/*.js` violates the chunk budget without approved lazy-split exemption.
- Command:
  ```powershell
  Set-Location D:\Projects\OpenSolen\frontend; npm run build
  Get-ChildItem D:\Projects\OpenSolen\frontend\dist\assets\*.js | Sort-Object Length -Descending | Select-Object -First 10 Name, @{N="KB";E={[math]::Round($_.Length/1KB,1)}}
  ```
- **Pass:** Clean `tsc --noEmit && vite build` exit `0`; no anti-bypass inflation of `chunkSizeWarningLimit`; core entry chunks stay `<= 500 kB`.

## Evidence Output
Write `qa/evidence/<run_id>/QA-08.evidence.json` conforming to the OpenSolen QA Evidence v1.0.0 schema (`skill_id: "QA-08"`, `skill_name: "opensolen-qa-data-soak-perf"`, 5 check entries `QA-08.1`..`QA-08.5`).
