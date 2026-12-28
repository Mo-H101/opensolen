import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import zlib from 'node:zlib';
import {
  cleanupDir,
  getUnifiedApiKeyFromDb,
  makeTempDir,
  rawHttpRequest,
  spawnRouter,
} from './_helpers.mjs';

test('contract-07: GHSA-27r3-jxmh-p828 gzip trailing garbage returns 400 without crashing, > REQUEST_BODY_LIMIT_MB returns 413', async () => {
  const tmpDir = makeTempDir('opensolen-c07-');
  const dbPath = path.join(tmpDir, 'freeapi.db');

  try {
    const router = spawnRouter({
      dbPath,
      envOverrides: {
        REQUEST_BODY_LIMIT_MB: '1',
      },
    });
    try {
      const { host, port } = await router.readyPromise;
      const baseUrl = `http://${host}:${port}`;
      const apiKey = getUnifiedApiKeyFromDb(dbPath);

      const validGzip = zlib.gzipSync(
        Buffer.from(JSON.stringify({ model: 'auto', messages: [{ role: 'user', content: 'hi' }] })),
      );
      const craftedBody = Buffer.concat([
        validGzip,
        Buffer.from([0x00]),
        Buffer.alloc(100 * 1024, 0x58),
      ]);

      const head = Buffer.from(
        `POST /v1/chat/completions HTTP/1.1\r\n` +
        `Host: 127.0.0.1:${port}\r\n` +
        `Authorization: Bearer ${apiKey}\r\n` +
        `Content-Type: application/json\r\n` +
        `Content-Encoding: gzip\r\n` +
        `Content-Length: ${craftedBody.length}\r\n` +
        `Connection: close\r\n\r\n`,
      );
      const gzipRes = await rawHttpRequest({
        host,
        port,
        rawRequestBytes: Buffer.concat([head, craftedBody]),
      });
      assert.equal(gzipRes.status, 400, `Expected HTTP 400 for malformed trailing-bytes gzip payload, got ${gzipRes.status}`);

      const pingRes = await fetch(`${baseUrl}/api/ping`);
      assert.equal(pingRes.status, 200, 'Router /api/ping must still return 200 after GHSA-27r3-jxmh-p828 replay');

      const oversizedPayload = JSON.stringify({
        model: 'auto',
        messages: [{ role: 'user', content: 'A'.repeat(1_500_000) }],
      });
      const bigRes = await fetch(`${baseUrl}/v1/chat/completions`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${apiKey}`,
        },
        body: oversizedPayload,
      });
      assert.equal(bigRes.status, 413, `Expected HTTP 413 for payload exceeding REQUEST_BODY_LIMIT_MB, got ${bigRes.status}`);
    } finally {
      await router.stop();
    }
  } finally {
    cleanupDir(tmpDir);
  }
});
