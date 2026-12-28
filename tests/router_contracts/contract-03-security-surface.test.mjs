import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import {
  TEST_ADMIN_EMAIL,
  TEST_ADMIN_PASSWORD,
  cleanupDir,
  makeTempDir,
  rawHttpRequest,
  spawnRouter,
} from './_helpers.mjs';

test('contract-03: security surface lockdown (loopback, Host guard, setup 409, desktop-session blocked, /mcp 403, /api/keys 401, no CORS)', async () => {
  const tmpDir = makeTempDir('opensolen-c03-');
  const dbPath = path.join(tmpDir, 'freeapi.db');

  try {
    const router = spawnRouter({ dbPath });
    try {
      const { host, port } = await router.readyPromise;
      assert.equal(host, '127.0.0.1', 'Router must bind strictly to 127.0.0.1');
      assert.ok(port > 0, 'Router must bind to an OS-assigned ephemeral port');

      const baseUrl = `http://${host}:${port}`;

      // 1. Evil Host header -> 403
      const evilHostRes = await rawHttpRequest({
        host,
        port,
        rawRequestBytes: Buffer.from(
          'GET /api/ping HTTP/1.1\r\nHost: evil.attacker.invalid\r\nConnection: close\r\n\r\n',
        ),
      });
      assert.equal(evilHostRes.status, 403, `Expected 403 on evil Host, got ${evilHostRes.status}`);

      // 2. Duplicate Host header -> 403 (or 400 from Node HTTP parser)
      const dupHostRes = await rawHttpRequest({
        host,
        port,
        rawRequestBytes: Buffer.from(
          `GET /api/ping HTTP/1.1\r\nHost: 127.0.0.1:${port}\r\nHost: evil.attacker.invalid\r\nConnection: close\r\n\r\n`,
        ),
      });
      assert.ok(
        dupHostRes.status === 403 || dupHostRes.status === 400,
        `Expected 403 (or 400) on duplicate Host, got ${dupHostRes.status}`,
      );

      // 3. POST /api/auth/setup -> 409 (admin already provisioned via FREEAPI_CONFIG_JSON)
      const setupRes = await fetch(`${baseUrl}/api/auth/setup`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: TEST_ADMIN_EMAIL, password: TEST_ADMIN_PASSWORD }),
      });
      assert.equal(setupRes.status, 409, `Expected 409 on /api/auth/setup, got ${setupRes.status}`);

      // 4. POST /api/auth/desktop-session -> 403 or 404 (FREEAPI_DESKTOP unset)
      const desktopRes = await fetch(`${baseUrl}/api/auth/desktop-session`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      });
      assert.ok(
        desktopRes.status === 403 || desktopRes.status === 404,
        `Expected 403/404 on /api/auth/desktop-session, got ${desktopRes.status}`,
      );

      // 5. /mcp -> 403 (or 401/404 if locked)
      const mcpRes = await fetch(`${baseUrl}/mcp`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/list' }),
      });
      assert.equal(mcpRes.status, 403, `Expected 403 on /mcp, got ${mcpRes.status}`);

      // 6. Unauthenticated GET /api/keys -> 401
      const keysRes = await fetch(`${baseUrl}/api/keys`);
      assert.equal(keysRes.status, 401, `Expected 401 on unauthenticated GET /api/keys, got ${keysRes.status}`);

      // 7. No Access-Control-Allow-Origin for local Vite origin
      const devOrigin = 'http' + '://localhost:5173';
      const corsRes = await fetch(`${baseUrl}/api/ping`, {
        headers: { Origin: devOrigin },
      });
      assert.equal(
        corsRes.headers.get('access-control-allow-origin'),
        null,
        `Expected no Access-Control-Allow-Origin for ${devOrigin}`,
      );
    } finally {
      await router.stop();
    }
  } finally {
    cleanupDir(tmpDir);
  }
});
