import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import {
  TEST_ENCRYPTION_KEY,
  cleanupDir,
  encryptApiKey,
  makeTempDir,
  openRouterDb,
  spawnRouter,
} from './_helpers.mjs';

test('contract-01: zero idle non-loopback egress over 15s on a seeded DB with healthy keys', async () => {
  const tmpDir = makeTempDir('opensolen-c01-');
  const dbPath = path.join(tmpDir, 'freeapi.db');
  const egressLog = path.join(tmpDir, 'egress.log');
  const hookUrl = pathToFileURL(path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')), '_egress-hook.mjs')).href;

  try {
    // 1. First boot to initialize full schema, then seed a healthy provider key.
    const bootstrap = spawnRouter({ dbPath });
    try {
      await bootstrap.readyPromise;
    } finally {
      await bootstrap.stop();
    }

    const db = openRouterDb(dbPath);
    try {
      const enc = encryptApiKey('gsk_healthy_idle_contract_test_key_1234567890', TEST_ENCRYPTION_KEY);
      db.prepare(
        `INSERT INTO api_keys (platform, label, encrypted_key, iv, auth_tag, status, enabled)
         VALUES ('groq', 'opensolen-c01-healthy', ?, ?, ?, 'healthy', 1)`,
      ).run(enc.encrypted_key, enc.iv, enc.auth_tag);
    } finally {
      db.close();
    }

    // 2. Boot with egress preload hook and idle for 15 seconds with healthy keys.
    const router = spawnRouter({
      dbPath,
      nodeArgs: ['--import', hookUrl],
      envOverrides: {
        FREEAPI_CONFIG_JSON: undefined,
        OPENSOLEN_EGRESS_LOG: egressLog,
      },
    });
    try {
      const { host, port } = await router.readyPromise;
      const ping = await fetch(`http://${host}:${port}/api/ping`);
      assert.equal(ping.status, 200);

      await new Promise((resolve) => setTimeout(resolve, 15_000));

      const logged = fs.existsSync(egressLog) ? fs.readFileSync(egressLog, 'utf8').trim() : '';
      assert.equal(
        logged,
        '',
        `Expected 0 non-loopback egress attempts during 15s idle, got:\n${logged}`,
      );
    } finally {
      await router.stop();
    }
  } finally {
    cleanupDir(tmpDir);
  }
});
