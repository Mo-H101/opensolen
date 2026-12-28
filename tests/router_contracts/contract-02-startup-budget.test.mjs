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

// Keep the strict < 100 MB budget on Windows (shipping platform); on Linux CI,
// VmRSS includes the full Node 24 binary, shared libraries, and initial V8 heap right after cold boot.
const IDLE_RSS_BUDGET_MB = process.platform === 'linux' ? 160 : 100;

test(`contract-02: cold boot GET /api/ping returns 200 in < 1,500 ms and idle RSS < ${IDLE_RSS_BUDGET_MB} MB (${process.platform})`, async () => {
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
        Number.isFinite(rssMb) && rssMb > 0 && rssMb < IDLE_RSS_BUDGET_MB,
        `Idle router RSS was ${rssMb.toFixed(1)} MB (budget < ${IDLE_RSS_BUDGET_MB} MB on ${process.platform})`,
      );
    } finally {
      await router.stop();
    }
  } finally {
    cleanupDir(tmpDir);
  }
});
