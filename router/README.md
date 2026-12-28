# OpenSolen Router Sidecar (FreeLLMAPI)

OpenSolen delegates LLM routing, provider failover, and free-tier model catalogs to a locked-down local **FreeLLMAPI** sidecar pinned to release **`v0.16.86`** (`e7950f788f49bc773ca04916ca0ade78517db491`).

In desktop and staged builds, OpenSolen compiles `scripts/router/opensolen-host.ts` via `esbuild` into an ESM bundle (`router.mjs`) that:
- Binds strictly to an OS-assigned ephemeral loopback port (`127.0.0.1:0`) and emits `OPENSOLEN_ROUTER_READY {"host":"127.0.0.1","port":<actual_port>}` — eliminating `:3001` port conflicts.
- Disables upstream's React dashboard and Premium UI (`serveStaticAssets: false`).
- Runs with zero idle outbound traffic (only local retention sweep + smart `startCooldownProbe` when keys are actively cooling).
- Strips LGPL-3.0-or-later `sharp` / `libvips` (`IMAGE_NORMALIZE=off`); OpenSolen normalizes vision images natively in Python via MIT-CMU Pillow.

See `docs/UPSTREAM_SYNC.md` for the full upgrade and verification playbook.

## Local Development Checkout

```powershell
cd router
git clone https://github.com/tashfeenahmed/freellmapi.git
cd freellmapi
git fetch --depth 1 origin tag v0.16.86
git checkout --detach e7950f788f49bc773ca04916ca0ade78517db491
```

Build OpenSolen's custom router bundle:

```powershell
node scripts/router/build-router.mjs
```

Run the 8-test router contract suite:

```powershell
node --test tests/router_contracts/contract-*.test.mjs
```
