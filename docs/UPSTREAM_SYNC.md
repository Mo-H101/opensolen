# FreeLLMAPI Upstream Sync Playbook

This playbook keeps OpenSolen's bundled Model Router (`tashfeenahmed/freellmapi`) pinned, auditable, and upgradeable in **under 30 minutes** without introducing upstream dashboard UI, idle background traffic, or copyleft native dependencies.

**Current pinned release:** `v0.16.86` (`e7950f788f49bc773ca04916ca0ade78517db491`, Dec 25, 2026).

## Guardrails

1. **Always pin an annotated or released tag's 40-char commit SHA** — never track untagged `main`.
2. **Never bundle `sharp` / `@img/sharp-libvips-*`** (`LGPL-3.0-or-later`). OpenSolen sets `IMAGE_NORMALIZE=off` on the router and normalizes vision images natively in Python via MIT-CMU Pillow (`backend/app/services/files/image_normalize.py`).
3. **Never serve upstream's React dashboard or Premium UI** — `scripts/router/opensolen-host.ts` always calls `createApp({ ...config, serveStaticAssets: false })`.
4. **Keep `better-sqlite3` until `node:sqlite` is benchmarked for parity** (WAL reliability + speed).

## Step-by-Step Upgrade Procedure (< 30 Minutes)

### 1. Resolve the Target Release Tag SHA (~2 min)

```powershell
$tag = "v0.16.XX"
git ls-remote https://github.com/tashfeenahmed/freellmapi.git "refs/tags/${tag}" "refs/tags/${tag}^{}"
```

Use the dereferenced commit SHA (`^{}` if annotated, or the tag ref itself if lightweight). Verify it is a clean release commit on GitHub.

### 2. Verify Upstream License & Production Dependencies (~3 min)

Checkout the target commit in `router/freellmapi`:

```powershell
git -C router/freellmapi fetch --depth 1 origin tag $tag
git -C router/freellmapi checkout --detach <40-char-sha>
```

Confirm:
- `router/freellmapi/LICENSE` still matches the MIT License verbatim (`Copyright (c) 2026 Tashfeen Ahmed`).
- Inspect `router/freellmapi/server/package.json` for any newly added native or copyleft (`GPL`/`AGPL`/`LGPL`/`SSPL`/`BSL`) production dependencies.

### 3. Diff Migrations, Boot Sequence & Outbound Timers (~5 min)

Compare the previous pinned SHA against the new SHA:

```powershell
git -C router/freellmapi diff --stat <old-sha>..<new-sha> -- `
  server/src/index.ts `
  desktop/src/server-host.ts `
  desktop/scripts/bundle-server.mjs `
  server/src/db/ `
  server/src/lib/config.ts
```

Check for:
- New required initialization steps in `server/src/index.ts` or `desktop/src/server-host.ts` that must be mirrored in `scripts/router/opensolen-host.ts`.
- Any new background timers/schedulers — ensure NO idle outbound timers (`startHealthChecker`, `startCatalogSync`, `startModelProbe`, `startWakeDetect`, `startDbBackupPump`, `startCustomModelSync`, `startBuiltinModelDiscovery`) are started in `opensolen-host.ts`.
- Any schema migrations in `server/src/db/migrate/` that could affect existing user `freeapi.db` files.

### 4. Update Pinned References & Rebuild `router.mjs` (~5 min)

Update `$RouterReleaseTag` and `$RouterCommitSha` in:
- `scripts/stage-windows-runtimes.ps1`
- `docs/UPSTREAM_SYNC.md` (header above)
- `router/README.md`

Rebuild OpenSolen's custom ESM router bundle:

```powershell
node scripts/router/build-router.mjs
```

### 5. Run All 8 Router Contract Tests (~5 min)

```powershell
node --test tests/router_contracts/contract-*.test.mjs
```

All 8 contracts must pass before merging:
1. `contract-01-zero-idle-egress` — 0 non-loopback sockets over 15s idle on healthy keys.
2. `contract-02-startup-budget` — cold boot `/api/ping` 200 in `< 1,500 ms`, idle RSS `< 100 MB`.
3. `contract-03-security-surface` — `127.0.0.1` bind only, `403` on evil/duplicate `Host`, `409` on `/api/auth/setup`, `403`/`404` on `/api/auth/desktop-session`, `403` on `/mcp`, `401` on unauth `/api/keys`, no CORS `ACAO` for `http://localhost:5173`.
4. `contract-04-migration-continuity` — prior-schema fixture DB migrates cleanly (`PRAGMA integrity_check === 'ok'`), decrypts existing keys, and rejects missing/placeholder `ENCRYPTION_KEY` in production.
5. `contract-05-streaming-routing` — parallel streamed `tool_calls` omitting `index`, terminal `choices: []` usage chunk, and `402` model-scoped isolation (sibling model stays ready).
6. `contract-06-secret-redaction` — zero canary key leaks across `401`/`429`/`502` in stdout, stderr, headers, error JSON, and `/api/logs`.
7. `contract-07-dos-resilience` — `GHSA-27r3-jxmh-p828` trailing-bytes gzip payload returns `400` without crashing `/api/ping`, and oversized JSON returns `413`.
8. `contract-08-legal-and-windows` — MIT `LICENSE` verbatim, 0 copyleft/sharp production deps, `better-sqlite3` loads on Node 24, and 128 KB loopback POST round-trip succeeds (Windows 11 BBR2 check).

### 6. Refresh Third-Party Notices & Run Full Verification (~5 min)

```powershell
.\backend\.venv\Scripts\python.exe scripts\build_notices.py
powershell -ExecutionPolicy Bypass -File scripts/stage-windows-runtimes.ps1 -DryRun
cd backend && .\.venv\Scripts\pytest -v
cd ..\desktop\src-tauri && cargo test --lib
```
