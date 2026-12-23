"""
Outermost pure-ASGI HostAndOriginGuardMiddleware for OpenSolen v2.0 (Milestone 2.1).

Defends against:
- HTTP request smuggling / header ambiguity via missing `Host` or duplicate
  `Host`, `Origin`, or `Sec-Fetch-Site` headers (400 Bad Request).
- DNS-rebinding attacks via exact mode-aware `Host` allowlisting (never allowing
  `0.0.0.0` or `*`).
- Cross-origin / sandboxed-iframe (`Origin: null`) and cross-site/same-site
  browser requests to `/api/*` and WebSockets via strict `Origin` and
  `Sec-Fetch-Site` enforcement (403 Forbidden).
"""

from __future__ import annotations

import ipaddress
import json
import os
import sys
from typing import Iterable

from app.core.config import settings
from app.core.ipc import ipc_state

_TAURI_HOST = "tauri.localhost"
_TESTSERVER_HOST = "testserver"
_VITE_DEV_PORT = 5173


def _origin(scheme: str, authority: str) -> str:
    return f"{scheme}://{authority}"


def _is_testclient_runtime() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules


def _is_rfc1918_ip(raw_host: str) -> bool:
    cleaned = (raw_host or "").strip().strip("[]")
    if not cleaned:
        return False
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    return isinstance(addr, ipaddress.IPv4Address) and addr.is_private and not addr.is_loopback


def _active_ports() -> tuple[int, ...]:
    ports: list[int] = []
    if ipc_state.bound_port is not None:
        ports.append(int(ipc_state.bound_port))
    cfg_port = int(settings.opensolen_port)
    if cfg_port not in ports:
        ports.append(cfg_port)
    return tuple(ports)


def build_allowed_hosts(*, allow_testserver: bool | None = None) -> set[str]:
    """Compute the exact mode-aware allowed `Host` header values (lowercased)."""
    allowed: set[str] = set()
    ports = _active_ports()

    # Local-only loopback hosts with exact port
    for port in ports:
        allowed.add(f"127.0.0.1:{port}")
        allowed.add(f"localhost:{port}")
        allowed.add(f"[::1]:{port}")
        if port in (80, 443):
            allowed.add("127.0.0.1")
            allowed.add("localhost")
            allowed.add("[::1]")

    # Tailscale Serve MagicDNS hostname (when configured)
    ts_host = (getattr(settings, "opensolen_tailscale_hostname", "") or "").strip().lower()
    if ts_host and ts_host not in ("*", "0.0.0.0"):
        allowed.add(ts_host)
        allowed.add(f"{ts_host}:443")
        for port in ports:
            allowed.add(f"{ts_host}:{port}")

    # LAN mode RFC 1918 IP + port (when configured or bound to RFC 1918 IP)
    lan_candidates: list[str] = []
    lan_cfg = (getattr(settings, "opensolen_lan_host", "") or "").strip()
    if lan_cfg:
        lan_candidates.append(lan_cfg)
    if _is_rfc1918_ip(settings.opensolen_host):
        lan_candidates.append(settings.opensolen_host.strip())
    for lan_ip in lan_candidates:
        if _is_rfc1918_ip(lan_ip):
            for port in ports:
                allowed.add(f"{lan_ip}:{port}")
                if port in (80, 443):
                    allowed.add(lan_ip)

    # Explicit additional hosts (never allowing '*' or '0.0.0.0')
    extra_raw = (getattr(settings, "opensolen_allowed_hosts", "") or "").strip()
    if extra_raw:
        for entry in extra_raw.split(","):
            cleaned = entry.strip().lower()
            if not cleaned or cleaned == "*" or cleaned.startswith("0.0.0.0"):
                continue
            allowed.add(cleaned)

    # Allow Starlette/FastAPI TestClient synthetic host ONLY in test mode
    use_testserver = _is_testclient_runtime() if allow_testserver is None else allow_testserver
    if use_testserver:
        allowed.update({_TESTSERVER_HOST, f"{_TESTSERVER_HOST}:80", f"{_TESTSERVER_HOST}:443"})

    return allowed


def build_allowed_origins(*, allow_testserver: bool | None = None) -> set[str]:
    """Compute the exact mode-aware allowed `Origin` header values (lowercased)."""
    allowed: set[str] = set()
    ports = _active_ports()

    for port in ports:
        allowed.add(_origin("http", f"127.0.0.1:{port}"))
        allowed.add(_origin("http", f"localhost:{port}"))
        allowed.add(_origin("http", f"[::1]:{port}"))

    # Vite dev server origins
    allowed.add(_origin("http", f"localhost:{_VITE_DEV_PORT}"))
    allowed.add(_origin("http", f"127.0.0.1:{_VITE_DEV_PORT}"))

    # Tauri v2 bundled WebView2 origins
    allowed.add(_origin("http", _TAURI_HOST))
    allowed.add(_origin("https", _TAURI_HOST))

    # Tailscale Serve origin
    ts_host = (getattr(settings, "opensolen_tailscale_hostname", "") or "").strip().lower()
    if ts_host and ts_host not in ("*", "0.0.0.0"):
        allowed.add(_origin("https", ts_host))

    # LAN mode RFC 1918 origins
    lan_candidates: list[str] = []
    lan_cfg = (getattr(settings, "opensolen_lan_host", "") or "").strip()
    if lan_cfg:
        lan_candidates.append(lan_cfg)
    if _is_rfc1918_ip(settings.opensolen_host):
        lan_candidates.append(settings.opensolen_host.strip())
    for lan_ip in lan_candidates:
        if _is_rfc1918_ip(lan_ip):
            for port in ports:
                allowed.add(_origin("http", f"{lan_ip}:{port}"))
                allowed.add(_origin("https", f"{lan_ip}:{port}"))

    use_testserver = _is_testclient_runtime() if allow_testserver is None else allow_testserver
    if use_testserver:
        allowed.update({_origin("http", _TESTSERVER_HOST), _origin("https", _TESTSERVER_HOST)})

    return allowed


async def _send_json_error(send, status_code: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


async def _reject_scope(scope: dict, send, status_code: int, detail: str) -> None:
    if scope.get("type") == "websocket":
        await send({"type": "websocket.close", "code": 1008, "reason": detail})
        return
    await _send_json_error(send, status_code, detail)


def _extract_security_headers(
    raw_headers: Iterable[tuple[bytes, bytes]],
) -> tuple[list[str], list[str], list[str]]:
    hosts: list[str] = []
    origins: list[str] = []
    sec_fetch_sites: list[str] = []
    for raw_name, raw_value in raw_headers:
        name = raw_name.decode("latin-1").lower()
        if name == "host":
            hosts.append(raw_value.decode("latin-1").strip())
        elif name == "origin":
            origins.append(raw_value.decode("latin-1").strip())
        elif name == "sec-fetch-site":
            sec_fetch_sites.append(raw_value.decode("latin-1").strip())
    return hosts, origins, sec_fetch_sites


class HostAndOriginGuardMiddleware:
    """Outermost pure-ASGI middleware enforcing Host, Origin, and Sec-Fetch-Site invariants."""

    def __init__(self, app, *, allow_testserver: bool | None = None) -> None:
        self.app = app
        self._allow_testserver = allow_testserver

    async def __call__(self, scope, receive, send):
        scope_type = scope.get("type")
        if scope_type not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        raw_headers = scope.get("headers") or ()
        hosts, origins, sec_fetch_sites = _extract_security_headers(raw_headers)

        # 1. Missing Host OR duplicate Host / Origin / Sec-Fetch-Site -> 400 Bad Request
        if len(hosts) == 0:
            return await _reject_scope(scope, send, 400, "Missing Host header.")
        if len(hosts) > 1:
            return await _reject_scope(scope, send, 400, "Duplicate Host header.")
        if len(origins) > 1:
            return await _reject_scope(scope, send, 400, "Duplicate Origin header.")
        if len(sec_fetch_sites) > 1:
            return await _reject_scope(scope, send, 400, "Duplicate Sec-Fetch-Site header.")

        # 2. Exact mode-aware Host allowlist (blocks DNS rebinding, 0.0.0.0, *)
        host_value = hosts[0].lower()
        if not host_value or host_value == "*" or host_value.startswith("0.0.0.0"):
            return await _reject_scope(scope, send, 403, "Invalid Host header.")

        allowed_hosts = build_allowed_hosts(allow_testserver=self._allow_testserver)
        if host_value not in allowed_hosts:
            return await _reject_scope(scope, send, 403, "Host not allowed.")

        # 3. Strict Origin & Sec-Fetch-Site enforcement on /api/* and WebSocket
        path = str(scope.get("path") or "")
        is_api_or_ws = scope_type == "websocket" or path == "/api" or path.startswith("/api/")
        if is_api_or_ws:
            if origins:
                origin_value = origins[0].lower()
                if origin_value == "null":
                    return await _reject_scope(scope, send, 403, "Null Origin is forbidden.")
                allowed_origins = build_allowed_origins(allow_testserver=self._allow_testserver)
                if origin_value not in allowed_origins:
                    return await _reject_scope(scope, send, 403, "Origin not allowed.")

            if sec_fetch_sites:
                sfs_value = sec_fetch_sites[0].lower()
                if sfs_value in ("cross-site", "same-site") or sfs_value not in ("same-origin", "none"):
                    return await _reject_scope(
                        scope,
                        send,
                        403,
                        "Cross-site or same-site request blocked.",
                    )

        return await self.app(scope, receive, send)
