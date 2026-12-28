import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import path from 'node:path';
import {
  TEST_ADMIN_EMAIL,
  TEST_ADMIN_PASSWORD,
  cleanupDir,
  getUnifiedApiKeyFromDb,
  loginAdmin,
  makeTempDir,
  spawnRouter,
} from './_helpers.mjs';

const CANARY_KEY = 'sk-opensolen-canary-secret-9876543210abcdef';

function startEchoErrorUpstream() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      let body = '';
      req.on('data', (c) => { body += c.toString('utf8'); });
      req.on('end', () => {
        if (req.url === '/v1/models') {
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({
            object: 'list',
            data: [
              { id: 'err-401', object: 'model' },
              { id: 'err-429', object: 'model' },
              { id: 'err-502', object: 'model' },
            ],
          }));
          return;
        }
        const parsed = JSON.parse(body || '{}');
        const auth = req.headers.authorization || '';
        const status = parsed.model === 'err-401' ? 401 : parsed.model === 'err-429' ? 429 : 502;
        res.writeHead(status, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({
          error: {
            message: `Upstream rejected key ${CANARY_KEY} (header=${auth}) with HTTP ${status}`,
          },
        }));
      });
    });
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve({
        baseUrl: `http://127.0.0.1:${addr.port}/v1`,
        close: () => new Promise((r) => server.close(r)),
      });
    });
  });
}

test('contract-06: zero plaintext secret leaks across 401/429/502 in stdout, stderr, headers, error JSON, and /api/logs', async () => {
  const tmpDir = makeTempDir('opensolen-c06-');
  const dbPath = path.join(tmpDir, 'freeapi.db');
  const upstream = await startEchoErrorUpstream();

  try {
    const router = spawnRouter({
      dbPath,
      envOverrides: {
        FREEAPI_CONFIG_JSON: JSON.stringify({
          admin: { email: TEST_ADMIN_EMAIL, password: TEST_ADMIN_PASSWORD },
          customProviders: [
            {
              baseUrl: upstream.baseUrl,
              apiKey: CANARY_KEY,
              label: 'canary-provider',
              models: ['err-401', 'err-429', 'err-502'],
            },
          ],
        }),
      },
    });
    try {
      const { host, port } = await router.readyPromise;
      const baseUrl = `http://${host}:${port}`;
      const apiKey = getUnifiedApiKeyFromDb(dbPath);
      const admin = await loginAdmin(baseUrl);

      for (const model of ['err-401', 'err-429', 'err-502']) {
        const res = await fetch(`${baseUrl}/v1/chat/completions`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${apiKey}`,
          },
          body: JSON.stringify({
            model,
            stream: false,
            messages: [{ role: 'user', content: `trigger ${model}` }],
          }),
        });
        const respText = await res.text();
        const headerStr = JSON.stringify(Object.fromEntries(res.headers.entries()));
        assert.ok(!respText.includes(CANARY_KEY), `Canary key leaked in ${model} error JSON: ${respText}`);
        assert.ok(!headerStr.includes(CANARY_KEY), `Canary key leaked in ${model} response headers`);
      }

      const logsRes = await fetch(`${baseUrl}/api/logs`, { headers: admin.headers });
      assert.equal(logsRes.status, 200, `Expected 200 from authenticated GET /api/logs, got ${logsRes.status}`);
      const logsText = await logsRes.text();
      assert.ok(!logsText.includes(CANARY_KEY), 'Canary key leaked in GET /api/logs');

      assert.ok(!router.getStdout().includes(CANARY_KEY), 'Canary key leaked in router stdout');
      assert.ok(!router.getStderr().includes(CANARY_KEY), 'Canary key leaked in router stderr');
    } finally {
      await router.stop();
    }
  } finally {
    await upstream.close();
    cleanupDir(tmpDir);
  }
});
