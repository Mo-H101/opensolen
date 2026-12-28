import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import {
  ROUTER_BUNDLE,
  TEST_ENCRYPTION_KEY,
  cleanupDir,
  decryptApiKey,
  defaultLockdownEnv,
  encryptApiKey,
  ensureRouterBuilt,
  makeTempDir,
  openRouterDb,
  spawnRouter,
} from './_helpers.mjs';

test('contract-04: prior-schema migration continuity, key decryption, and production ENCRYPTION_KEY enforcement', async () => {
  ensureRouterBuilt();
  const tmpDir = makeTempDir('opensolen-c04-');
  const dbPath = path.join(tmpDir, 'freeapi.db');

  try {
    // 1. Initialize a real baseline DB, seed an encrypted key + rename collision rows,
    //    and roll back the schema_migrations watermark to simulate upgrading a prior-schema DB.
    const bootstrap = spawnRouter({ dbPath });
    try {
      await bootstrap.readyPromise;
    } finally {
      await bootstrap.stop();
    }

    const plaintextKey = 'gsk_prior_schema_continuity_secret_abcdef123456';
    const enc = encryptApiKey(plaintextKey, TEST_ENCRYPTION_KEY);
    const seedDb = openRouterDb(dbPath);
    try {
      seedDb.prepare(
        `INSERT INTO api_keys (platform, label, encrypted_key, iv, auth_tag, status, enabled)
         VALUES ('groq', 'opensolen-vault:groq', ?, ?, ?, 'healthy', 1)`,
      ).run(enc.encrypted_key, enc.iv, enc.auth_tag);

      // Seed a legacy/rename-collision model row on the same platform if absent
      seedDb.prepare(
        `INSERT OR IGNORE INTO models (platform, model_id, display_name, enabled)
         VALUES ('groq', 'llama-3.3-70b-versatile', 'Llama 3.3 70B', 1)`,
      ).run();

      // Simulate an older schema version by deleting the most recent migration record (if table exists)
      const migTable = seedDb
        .prepare("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('schema_migrations', '_migrations')")
        .get();
      if (migTable?.name) {
        const cols = seedDb.prepare(`PRAGMA table_info(${migTable.name})`).all().map((c) => c.name);
        const orderCol = cols.includes('id') ? 'id' : cols[0];
        seedDb.prepare(
          `DELETE FROM ${migTable.name} WHERE ${orderCol} = (SELECT MAX(${orderCol}) FROM ${migTable.name})`,
        ).run();
      }
    } finally {
      seedDb.close();
    }

    // 2. Boot upgraded router sidecar against the prior-schema fixture DB.
    const router = spawnRouter({
      dbPath,
      envOverrides: { FREEAPI_CONFIG_JSON: undefined },
    });
    try {
      const { host, port } = await router.readyPromise;
      const ping = await fetch(`http://${host}:${port}/api/ping`);
      assert.equal(ping.status, 200);
    } finally {
      await router.stop();
    }

    // 3. Verify PRAGMA integrity_check === 'ok' and encrypted key still decrypts identically.
    const checkDb = openRouterDb(dbPath);
    try {
      const integrity = checkDb.pragma('integrity_check', { simple: true });
      assert.equal(integrity, 'ok', `Expected PRAGMA integrity_check === 'ok', got ${integrity}`);

      const row = checkDb
        .prepare("SELECT encrypted_key, iv, auth_tag FROM api_keys WHERE label = 'opensolen-vault:groq'")
        .get();
      assert.ok(row, 'Existing encrypted api_keys row must survive migration');
      assert.equal(
        decryptApiKey(row.encrypted_key, row.iv, row.auth_tag, TEST_ENCRYPTION_KEY),
        plaintextKey,
      );
    } finally {
      checkDb.close();
    }

    // 4. Verify NODE_ENV=production exits non-zero when ENCRYPTION_KEY is missing or placeholder.
    for (const badKey of [undefined, '', 'your-64-char-hex-key-here']) {
      const badDb = path.join(tmpDir, `bad-${badKey ?? 'missing'}.db`);
      const env = defaultLockdownEnv(badDb, { ENCRYPTION_KEY: badKey });
      const res = spawnSync(process.execPath, [ROUTER_BUNDLE], {
        cwd: tmpDir,
        env,
        encoding: 'utf8',
        timeout: 8000,
      });
      assert.notEqual(
        res.status,
        0,
        `Expected non-zero exit when NODE_ENV=production and ENCRYPTION_KEY=${String(badKey)}`,
      );
    }
  } finally {
    cleanupDir(tmpDir);
  }
});
