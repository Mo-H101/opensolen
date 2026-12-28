import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { createRequire } from 'node:module';
import {
  REPO_ROOT,
  ROUTER_NODE_MODULES,
  ROUTER_SRC_DIR,
} from './_helpers.mjs';

const require = createRequire(import.meta.url);

const EXPECTED_MIT_LICENSE = `MIT License

Copyright (c) 2026 Tashfeen Ahmed

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.`;

const DISALLOWED_LICENSE_RE = /\b(A?GPL|LGPL|SSPL|BSL)\b/i;

function walkBetterSqlite3Closure(nodeModulesDir) {
  const visited = new Set();
  const stack = ['better-sqlite3'];
  const findings = [];

  while (stack.length > 0) {
    const pkgName = stack.pop();
    if (!pkgName || visited.has(pkgName)) continue;
    visited.add(pkgName);

    const pkgDir = path.join(nodeModulesDir, ...pkgName.split('/'));
    const pkgJsonPath = path.join(pkgDir, 'package.json');
    if (!fs.existsSync(pkgJsonPath)) continue;

    const pkg = JSON.parse(fs.readFileSync(pkgJsonPath, 'utf8'));
    const lic = typeof pkg.license === 'string' ? pkg.license : JSON.stringify(pkg.license ?? '');
    if (DISALLOWED_LICENSE_RE.test(lic)) {
      findings.push(`${pkgName}: disallowed license "${lic}"`);
    }
    for (const dep of Object.keys(pkg.dependencies ?? {})) {
      stack.push(dep);
    }
    for (const opt of Object.keys(pkg.optionalDependencies ?? {})) {
      if (fs.existsSync(path.join(nodeModulesDir, ...opt.split('/')))) {
        stack.push(opt);
      }
    }
  }
  return { visited, findings };
}

test('contract-08: MIT license verbatim, 0 copyleft/sharp deps, better-sqlite3 on Node 24, and 128 KB loopback POST (BBR2 check)', async () => {
  const licensePath = path.join(ROUTER_SRC_DIR, 'LICENSE');
  assert.ok(fs.existsSync(licensePath), `Upstream LICENSE missing at ${licensePath}`);
  const actualLicense = fs.readFileSync(licensePath, 'utf8').replace(/\r\n/g, '\n').trim();
  assert.equal(actualLicense, EXPECTED_MIT_LICENSE, 'Upstream LICENSE must match MIT License verbatim');

  const { visited, findings } = walkBetterSqlite3Closure(ROUTER_NODE_MODULES);
  assert.ok(visited.has('better-sqlite3'), 'better-sqlite3 must be present in router node_modules');
  assert.deepEqual(findings, [], `Disallowed licenses in router runtime deps: ${findings.join('; ')}`);

  for (const checkDir of [
    ROUTER_NODE_MODULES,
    path.join(REPO_ROOT, 'staged', 'runtime', 'router', 'node_modules'),
  ]) {
    if (!fs.existsSync(checkDir)) continue;
    assert.equal(fs.existsSync(path.join(checkDir, 'sharp')), false, `sharp must NOT be present in ${checkDir}`);
    const imgDir = path.join(checkDir, '@img');
    if (fs.existsSync(imgDir)) {
      const entries = fs.readdirSync(imgDir);
      const banned = entries.filter((e) => /sharp|libvips/i.test(e));
      assert.deepEqual(banned, [], `Banned @img sharp/libvips packages found in ${imgDir}: ${banned.join(', ')}`);
    }
  }

  const major = Number(process.versions.node.split('.')[0]);
  assert.ok(major >= 24, `Expected Node 24+, running Node ${process.versions.node}`);
  const Database = require(require.resolve('better-sqlite3', { paths: [ROUTER_NODE_MODULES] }));
  const db = new Database(':memory:');
  try {
    const row = db.prepare('SELECT 1 AS ok').get();
    assert.equal(row.ok, 1);
  } finally {
    db.close();
  }

  const payload = Buffer.alloc(128 * 1024, 0x61);
  const echoServer = http.createServer((req, res) => {
    let bytes = 0;
    req.on('data', (c) => { bytes += c.length; });
    req.on('end', () => {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ received: bytes }));
    });
  });
  await new Promise((r) => echoServer.listen(0, '127.0.0.1', r));
  try {
    const { port } = echoServer.address();
    const res = await fetch(`http://127.0.0.1:${port}/bbr2-preflight`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: payload,
      signal: AbortSignal.timeout(5000),
    });
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.received, payload.length, '128 KB loopback POST must round-trip all bytes cleanly');
  } finally {
    await new Promise((r) => echoServer.close(r));
  }
});
