/**
 * Shared test harness for OpenSolen's 8-test FreeLLMAPI router contract suite.
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const REPO_ROOT = path.resolve(__dirname, '..', '..');
export const ROUTER_SRC_DIR = path.join(REPO_ROOT, 'router', 'freellmapi');
export const ROUTER_NODE_MODULES = path.join(ROUTER_SRC_DIR, 'node_modules');
export const ROUTER_BUNDLE = path.join(REPO_ROOT, 'router', 'dist', 'router.mjs');
export const BUILD_SCRIPT = path.join(REPO_ROOT, 'scripts', 'router', 'build-router.mjs');

export const TEST_ENCRYPTION_KEY = 'a1b2c3d4e5f60718'.repeat(4);
export const TEST_ADMIN_EMAIL = 'opensolen@local.invalid';
export const TEST_ADMIN_PASSWORD = 'f0e1d2c3b4a59687'.repeat(4);

const require = createRequire(import.meta.url);

export function ensureRouterBuilt() {
  if (!fs.existsSync(ROUTER_BUNDLE)) {
    execFileSync(process.execPath, [BUILD_SCRIPT, '--outfile', ROUTER_BUNDLE], {
      cwd: REPO_ROOT,
      stdio: 'pipe',
    });
  }
  return ROUTER_BUNDLE;
}

export function makeTempDir(prefix = 'opensolen-contract-') {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

export function cleanupDir(dir) {
  try {
    fs.rmSync(dir, { recursive: true, force: true });
  } catch {
    // Best-effort cleanup on Windows
  }
}

export function openRouterDb(dbPath) {
  const Database = require(require.resolve('better-sqlite3', { paths: [ROUTER_NODE_MODULES] }));
  return new Database(dbPath);
}

export function encryptApiKey(plaintext, hexKey = TEST_ENCRYPTION_KEY) {
  const key = Buffer.from(hexKey, 'hex');
  const iv = crypto.randomBytes(16);
  const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
  const encrypted = Buffer.concat([cipher.update(plaintext, 'utf8'), cipher.final()]);
  const authTag = cipher.getAuthTag();
  return {
    encrypted_key: encrypted.toString('hex'),
    iv: iv.toString('hex'),
    auth_tag: authTag.toString('hex'),
  };
}

export function decryptApiKey(encryptedHex, ivHex, authTagHex, hexKey = TEST_ENCRYPTION_KEY) {
  const key = Buffer.from(hexKey, 'hex');
  const decipher = crypto.createDecipheriv('aes-256-gcm', key, Buffer.from(ivHex, 'hex'));
  decipher.setAuthTag(Buffer.from(authTagHex, 'hex'));
  const plain = Buffer.concat([
    decipher.update(Buffer.from(encryptedHex, 'hex')),
    decipher.final(),
  ]);
  return plain.toString('utf8');
}

export function defaultLockdownEnv(dbPath, overrides = {}) {
  const env = {
    ...process.env,
    NODE_ENV: 'production',
    HOST: '127.0.0.1',
    PORT: '0',
    ALLOWED_HOSTS: 'localhost,127.0.0.1',
    TRUST_PROXY: 'false',
    ENCRYPTION_KEY: TEST_ENCRYPTION_KEY,
    FREEAPI_DB_PATH: dbPath,
    FREEAPI_DB_DIR_HARDENING: '0',
    FREEAPI_CONFIG_JSON: JSON.stringify({
      admin: { email: TEST_ADMIN_EMAIL, password: TEST_ADMIN_PASSWORD },
    }),
    CATALOG_SYNC_DISABLED: '1',
    FREELLMAPI_UPDATE_CHECK: 'off',
    COOLDOWN_PROBE_DISABLED: '0',
    CLOUDFLARE_NEURON_ANALYTICS: '0',
    MODEL_PROBE_ENABLED: '0',
    WRAPPED_ENABLED: 'false',
    FREEAPI_DB_BACKUP_TARGET: '',
    FALLBACK_DETAIL_HEADER: '0',
    IMAGE_NORMALIZE: 'off',
    IMAGE_NORMALIZE_MAX_PIXELS: '67108864',
    REQUEST_BODY_LIMIT_MB: '25',
    PROXY_RATE_LIMIT_RPM: '0',
    ADMIN_RATE_LIMIT_RPM: '0',
    FALLBACK_MAX_ATTEMPTS: '8',
    FALLBACK_TIME_BUDGET_MS: '30000',
    HEALTH_TRANSPORT_PARK_AFTER: '6',
    STREAM_KEEPALIVE_MS: '0',
    NODE_PATH: ROUTER_NODE_MODULES,
    ...overrides,
  };
  delete env.FREEAPI_DESKTOP;
  for (const [k, v] of Object.entries(overrides)) {
    if (v === undefined) delete env[k];
  }
  return env;
}

export function spawnRouter({ dbPath, envOverrides = {}, nodeArgs = [], timeoutMs = 10_000 }) {
  ensureRouterBuilt();
  const env = defaultLockdownEnv(dbPath, envOverrides);
  const startedAt = performance.now();
  const child = spawn(process.execPath, [...nodeArgs, ROUTER_BUNDLE], {
    cwd: path.dirname(dbPath),
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  let stdout = '';
  let stderr = '';
  child.stderr.on('data', (chunk) => {
    stderr += chunk.toString('utf8');
  });

  const readyPromise = new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error(`Router did not emit OPENSOLEN_ROUTER_READY within ${timeoutMs}ms.\nSTDOUT:\n${stdout}\nSTDERR:\n${stderr}`));
    }, timeoutMs);

    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString('utf8');
      const match = stdout.match(/OPENSOLEN_ROUTER_READY (\{[^\r\n]*\})/);
      if (match) {
        clearTimeout(timer);
        const parsed = JSON.parse(match[1]);
        resolve({
          host: parsed.host,
          port: parsed.port,
          readyMs: performance.now() - startedAt,
        });
      }
    });

    child.once('exit', (code, signal) => {
      clearTimeout(timer);
      reject(new Error(`Router exited before ready (code=${code}, signal=${signal}).\nSTDOUT:\n${stdout}\nSTDERR:\n${stderr}`));
    });
  });

  const stop = async () => {
    if (child.exitCode !== null || child.killed) return;
    await new Promise((resolve) => {
      const killTimer = setTimeout(() => {
        try { child.kill('SIGKILL'); } catch {}
        resolve();
      }, 3000);
      child.once('exit', () => {
        clearTimeout(killTimer);
        resolve();
      });
      try { child.kill('SIGTERM'); } catch {
        clearTimeout(killTimer);
        resolve();
      }
    });
  };

  return {
    child,
    readyPromise,
    stop,
    getStdout: () => stdout,
    getStderr: () => stderr,
  };
}

export async function loginAdmin(baseUrl, email = TEST_ADMIN_EMAIL, password = TEST_ADMIN_PASSWORD) {
  const res = await fetch(`${baseUrl}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    throw new Error(`Admin login failed (${res.status}): ${await res.text()}`);
  }
  const setCookie = res.headers.getSetCookie?.() ?? (res.headers.get('set-cookie') ? [res.headers.get('set-cookie')] : []);
  const cookieHeader = setCookie.map((c) => c.split(';')[0]).join('; ');
  const json = await res.json().catch(() => ({}));
  return {
    cookieHeader,
    token: json.token || null,
    headers: cookieHeader
      ? { Cookie: cookieHeader }
      : json.token
        ? { Authorization: `Bearer ${json.token}` }
        : {},
  };
}

export function getUnifiedApiKeyFromDb(dbPath) {
  const db = openRouterDb(dbPath);
  try {
    const row = db.prepare("SELECT value FROM settings WHERE key = 'unified_api_key'").get();
    return row?.value || '';
  } finally {
    db.close();
  }
}

export function rawHttpRequest({ host = '127.0.0.1', port, rawRequestBytes, timeoutMs = 5000 }) {
  return new Promise((resolve, reject) => {
    const socket = net.connect({ host, port });
    socket.setTimeout(timeoutMs);
    const chunks = [];
    socket.on('connect', () => {
      socket.write(rawRequestBytes);
    });
    socket.on('data', (chunk) => chunks.push(chunk));
    socket.on('end', () => {
      const buf = Buffer.concat(chunks);
      const sepIdx = buf.indexOf('\r\n\r\n');
      const headStr = (sepIdx >= 0 ? buf.subarray(0, sepIdx) : buf).toString('latin1');
      const bodyStr = (sepIdx >= 0 ? buf.subarray(sepIdx + 4) : Buffer.alloc(0)).toString('utf8');
      const lines = headStr.split('\r\n');
      const statusMatch = lines[0]?.match(/^HTTP\/\d\.\d\s+(\d+)/);
      const status = statusMatch ? Number(statusMatch[1]) : 0;
      const headers = {};
      for (const line of lines.slice(1)) {
        const idx = line.indexOf(':');
        if (idx > 0) {
          const k = line.slice(0, idx).trim().toLowerCase();
          const v = line.slice(idx + 1).trim();
          headers[k] = headers[k] ? `${headers[k]}, ${v}` : v;
        }
      }
      resolve({ status, headers, body: bodyStr, rawHead: headStr });
    });
    socket.on('timeout', () => {
      socket.destroy();
      reject(new Error(`rawHttpRequest timed out after ${timeoutMs}ms`));
    });
    socket.on('error', reject);
  });
}
