import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import {
  cleanupDir,
  ensureRouterBuilt,
  makeTempDir,
  spawnRouter,
} from './_helpers.mjs';

function getProcessRssBytes(pid) {
  if (process.platform === 'win32') {
    const out = execFileSync(
      'powershell.exe',
      ['-NoProfile', '-Command', `(Get-Process -Id ${pid}).WorkingSet64`],
      { encoding: 'utf8', timeout: 5000 },
    ).trim();
    return Number(out);
  }
  const out = execFileSync('ps', ['-o', 'rss=', '-p', String(pid)], { encoding: 'utf8' }).trim();
  return Number(out) * 1024;
}

test('contract-02: cold boot GET /api/ping returns 200 in < 1,500 ms and idle RSS < 100 MB', async () => {
  ensureRouterBuilt();
  const tmpDir = makeTempDir('opensolen-c02-');
  const dbPath = path.join(tmpDir, 'freeapi.db');

  try {
    const started = performance.now();
    const router = spawnRouter({ dbPath });
    try {
      const { host, port } = await router.readyPromise;
      const pingRes = await fetch(`http://${host}:${port}/api/ping`);
      const elapsedMs = performance.now() - started;

      assert.equal(pingRes.status, 200, 'Expected GET /api/ping to return 200');
      assert.ok(
        elapsedMs < 1500,
        `Cold boot + /api/ping took ${elapsedMs.toFixed(1)} ms (budget < 1500 ms)`,
      );

      const rssBytes = getProcessRssBytes(router.child.pid);
      const rssMb = rssBytes / (1024 * 1024);
      assert.ok(
        Number.isFinite(rssMb) && rssMb > 0 && rssMb < 100,
        `Idle router RSS was ${rssMb.toFixed(1)} MB (budget < 100 MB)`,
      );
    } finally {
      await router.stop();
    }
  } finally {
    cleanupDir(tmpDir);
  }
});
