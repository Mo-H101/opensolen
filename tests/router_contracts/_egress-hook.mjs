/**
 * Preload hook (`--import`) for contract-01-zero-idle-egress.
 * Intercepts http.request, https.request, net.connect / Socket.prototype.connect,
 * and globalThis.fetch to log any non-loopback outbound socket attempt to a file.
 */
import fs from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import net from 'node:net';

const logFile = process.env.OPENSOLEN_EGRESS_LOG;

function isLoopbackHost(host) {
  if (!host) return true;
  const h = String(host).trim().toLowerCase().replace(/^\[|\]$/g, '');
  if (!h || h === 'localhost' || h === '127.0.0.1' || h === '::1') return true;
  if (h.startsWith('127.')) return true;
  if (h.startsWith('::ffff:127.')) return true;
  return false;
}

function recordIfExternal(source, target) {
  if (!logFile) return;
  let host = '';
  if (typeof target === 'string') {
    try {
      host = new URL(target).hostname;
    } catch {
      host = target;
    }
  } else if (target && typeof target === 'object') {
    host = target.hostname || target.host || '';
    if (host.includes(':') && !host.startsWith('[')) {
      host = host.split(':')[0];
    }
  }
  if (!isLoopbackHost(host)) {
    fs.appendFileSync(logFile, `${source} ${host}\n`, 'utf8');
  }
}

const origHttpRequest = http.request;
http.request = function wrappedHttpRequest(...args) {
  recordIfExternal('http.request', args[0]);
  return origHttpRequest.apply(this, args);
};

const origHttpsRequest = https.request;
https.request = function wrappedHttpsRequest(...args) {
  recordIfExternal('https.request', args[0]);
  return origHttpsRequest.apply(this, args);
};

const origNetConnect = net.connect;
net.connect = function wrappedNetConnect(...args) {
  const first = args[0];
  if (typeof first === 'object' && first !== null) {
    recordIfExternal('net.connect', first);
  } else if (typeof args[1] === 'string') {
    recordIfExternal('net.connect', { host: args[1] });
  }
  return origNetConnect.apply(this, args);
};

const origSocketConnect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function wrappedSocketConnect(...args) {
  const first = args[0];
  if (Array.isArray(first)) {
    const opts = first[0];
    if (opts && typeof opts === 'object') {
      recordIfExternal('Socket.connect', opts);
    }
  } else if (first && typeof first === 'object') {
    recordIfExternal('Socket.connect', first);
  } else if (typeof args[1] === 'string') {
    recordIfExternal('Socket.connect', { host: args[1] });
  }
  return origSocketConnect.apply(this, args);
};

if (typeof globalThis.fetch === 'function') {
  const origFetch = globalThis.fetch;
  globalThis.fetch = function wrappedFetch(input, init) {
    const urlStr = typeof input === 'string' ? input : input?.url || String(input);
    recordIfExternal('undici.fetch', urlStr);
    return origFetch.call(this, input, init);
  };
}
