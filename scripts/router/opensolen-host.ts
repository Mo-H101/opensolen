import '../../router/freellmapi/server/src/env.js';
import http from 'node:http';
import tls from 'node:tls';
import { X509Certificate } from 'node:crypto';
import type { AddressInfo } from 'node:net';
import { createApp } from '../../router/freellmapi/server/src/app.js';
import { initDb, getDb } from '../../router/freellmapi/server/src/db/index.js';
import { loadConfig } from '../../router/freellmapi/server/src/lib/config.js';
import { installLogRedaction } from '../../router/freellmapi/server/src/lib/log-redaction.js';
import { installProcessSafetyNet } from '../../router/freellmapi/server/src/lib/process-safety-net.js';
import { installGracefulShutdown } from '../../router/freellmapi/server/src/lib/graceful-shutdown.js';
import { restoreProxySettings } from '../../router/freellmapi/server/src/lib/proxy.js';
import { NodeScheduler } from '../../router/freellmapi/server/src/lib/scheduler.js';
import { applyDeclarativeConfigFromEnv } from '../../router/freellmapi/server/src/services/declarative-config.js';
import { cleanupExpiredCooldowns } from '../../router/freellmapi/server/src/services/ratelimit.js';
import { loadCacheFromDb } from '../../router/freellmapi/server/src/services/cache.js';
import { startCooldownProbe } from '../../router/freellmapi/server/src/services/cooldown-probe.js';
import { startRetentionSweep } from '../../router/freellmapi/server/src/services/request-retention.js';
import { startBackupScheduler } from '../../router/freellmapi/server/src/services/backups.js';

installLogRedaction();

function isCertificateOutOfDate(pem: string, now: number = Date.now()): boolean {
  try {
    const cert = new X509Certificate(pem);
    const from = Date.parse(cert.validFrom);
    const to = Date.parse(cert.validTo);
    return (Number.isFinite(to) && to < now) || (Number.isFinite(from) && from > now);
  } catch {
    return false;
  }
}

function trustSystemCertificates(): void {
  try {
    if (
      typeof tls.getCACertificates !== 'function' ||
      typeof tls.setDefaultCACertificates !== 'function'
    ) {
      return;
    }
    const system = tls.getCACertificates('system');
    if (system.length === 0) return;
    const merged = [...new Set([...tls.getCACertificates('default'), ...system])];
    const usable = merged.filter((pem) => !isCertificateOutOfDate(pem));
    tls.setDefaultCACertificates(usable);
  } catch {
    // Best-effort: retain Node's bundled root CAs if OS store cannot be read.
  }
}

function resolveBindPort(): number {
  const raw = process.env.PORT;
  if (raw !== undefined && raw.trim() !== '') {
    const parsed = Number(raw.trim());
    if (Number.isInteger(parsed) && parsed > 0 && parsed <= 65535) {
      return parsed;
    }
  }
  return 0;
}

async function main(): Promise<void> {
  installProcessSafetyNet();

  const config = loadConfig();
  initDb(config.dbPath ?? undefined);
  applyDeclarativeConfigFromEnv();
  cleanupExpiredCooldowns();
  restoreProxySettings();
  trustSystemCertificates();
  loadCacheFromDb();

  const app = createApp({
    ...config,
    host: '127.0.0.1',
    serveStaticAssets: false,
  });

  const requestedPort = resolveBindPort();
  const server = http.createServer((req, res) => {
    // Reject duplicate Host headers before Express (RFC 9112 §3.2 / DNS-rebinding defense)
    let hostHeaderCount = 0;
    for (let i = 0; i < req.rawHeaders.length; i += 2) {
      if (req.rawHeaders[i].toLowerCase() === 'host') {
        hostHeaderCount += 1;
        if (hostHeaderCount > 1) {
          res.statusCode = 403;
          res.setHeader('Content-Type', 'application/json');
          res.end(JSON.stringify({ error: 'Duplicate Host header rejected' }));
          return;
        }
      }
    }
    // Embedded OpenSolen router is backend-only (no browser dashboard):
    // strip upstream CORS allow headers (including default localhost:5173).
    const origSetHeader = res.setHeader.bind(res);
    res.setHeader = ((name: string, value: number | string | readonly string[]) => {
      const lower = name.toLowerCase();
      if (
        lower === 'access-control-allow-origin' ||
        lower === 'access-control-allow-credentials'
      ) {
        return res;
      }
      return origSetHeader(name, value);
    }) as typeof res.setHeader;
    app(req, res);
  });
  server.listen(requestedPort, '127.0.0.1', () => {
    const addr = server.address() as AddressInfo | null;
    const actualPort = addr && typeof addr === 'object' ? addr.port : requestedPort;

    const scheduler = new NodeScheduler();
    startRetentionSweep(scheduler);
    if (process.env.OPENSOLEN_ROUTER_BACKUP_SCHEDULER === '1') {
      startBackupScheduler(scheduler);
    }
    if (process.env.COOLDOWN_PROBE_DISABLED !== '1') {
      startCooldownProbe(scheduler);
    }

    process.stdout.write(
      `OPENSOLEN_ROUTER_READY ${JSON.stringify({ host: '127.0.0.1', port: actualPort })}\n`,
    );
  });

  server.keepAliveTimeout = 75_000;
  server.headersTimeout = 76_000;

  installGracefulShutdown({
    servers: () => (server.listening ? [server] : []),
    closeDb: () => {
      const db = getDb() as { pragma?: (sql: string) => unknown; close?: () => void };
      try {
        db.pragma?.('wal_checkpoint(TRUNCATE)');
      } catch {
        // Ignore checkpoint error if DB is already closing.
      }
      db.close?.();
    },
  });

  server.on('error', (err: NodeJS.ErrnoException) => {
    console.error(`[opensolen-router] Failed to bind 127.0.0.1:${requestedPort}: ${err?.message ?? err}`);
    process.exit(1);
  });
}

main().catch((err) => {
  console.error(`[opensolen-router] Failed to start: ${err instanceof Error ? err.message : String(err)}`);
  process.exit(1);
});
