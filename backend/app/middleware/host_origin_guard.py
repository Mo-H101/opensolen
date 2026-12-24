"""
Outermost pure-ASGI HostAndOriginGuardMiddleware for OpenSolen v2.0 (Milestone 2.1).

Defends against:
- HTTP request smuggling / header ambiguity via missing `Host` or duplicate
  `Host`, `Origin`, or `Sec-Fetch-Site` headers (400 Bad Request).
- DNS-rebinding attacks via exact mode-aware `Host` allowlisting (never allowing
  `0.0.0.0` or `*`).
- When remote access is enabled (`opensolen_remote_access_enabled=True`,
  `opensolen_host == "0.0.0.0"`, or Tailscale/LAN host configured), permits:
  1. Loopback (`127.0.0.1`, `localhost`, `[::1]`)
  2. Tailscale CGNAT IPs (`100.64.0.0/10`)
  3. Tailscale MagicDNS hostnames (`*.ts.net`)
  4. Private RFC 1918 LAN IPs (`192.168.0.0/16`, `10.0.0.0/8`, `172.16.0.0/12`)
  while continuing to reject arbitrary public/attacker domains (DNS rebinding).
- Cross-origin / sandboxed-iframe (`Origin: null`) and cross-site/same-site
  browser requests to `/api/*` and WebSockets via strict `Origin` and
  `Sec-Fetch-Site` enforcement (403 Forbidden).
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import sys
from typing import Iterable
from urllib.parse import urlsplit

from app.core.config import settings
from app.core.ipc import ipc_state

_TAURI_HOST = "tauri.localhost"
_TESTSERVER_HOST = "testserver"
_VITE_DEV_PORT = 5173

_TAILSCALE_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_RFC1918_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_TS_MAGICDNS_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.ts\.net$"
)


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
    return isinstance(addr, ipaddress.IPv4Address) and any(addr in net for net in _RFC1918_NETS)


def _is_tailscale_cgnat_ip(raw_host: str) -> bool:
    cleaned = (raw_host or "").strip().strip("[]")
    if not cleaned:
        return False
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    return isinstance(addr, ipaddress.IPv4Address) and addr in _TAILSCALE_CGNAT_NET


def _is_tailscale_magicdns(raw_host: str) -> bool:
    cleaned = (raw_host or "").strip().rstrip(".").lower()
    if not cleaned or len(cleaned) > 253:
        return False
    return bool(_TS_MAGICDNS_RE.fullmatch(cleaned))


def _split_host_port(raw_host: str) -> tuple[str, int | None] | None:
    """Split a lowercased Host header into `(hostname, optional_port)` or None if malformed."""
    val = (raw_host or "").strip().lower()
    if not val or any(ch.isspace() for ch in val) or "/" in val or "@" in val:
        return None
    if val.startswith("["):
        end_bracket = val.find("]")
        if end_bracket == -1:
            return None
        host = val[1:end_bracket]
        rest = val[end_bracket + 1:]
        if not rest:
            return host, None
        if not rest.startswith(":"):
            return None
        port_str = rest[1:]
        if not port_str.isdigit():
            return None
        port = int(port_str)
        return (host, port) if 1 <= port <= 65535 else None
    if ":" in val:
        parts = val.rsplit(":", 1)
        if ":" in parts[0] or not parts[1].isdigit():
            return None
        port = int(parts[1])
        return (parts[0], port) if 1 <= port <= 65535 else None
    return val, None


def _active_ports() -> tuple[int, ...]:
    ports: list[int] = []
    if ipc_state.bound_port is not None:
        ports.append(int(ipc_state.bound_port))
    cfg_port = int(settings.opensolen_port)
    if cfg_port not in ports:
        ports.append(cfg_port)
    return tuple(ports)


def is_remote_access_active() -> bool:
    """Return True when remote phone/LAN/Tailscale access is enabled on this instance."""
    if bool(getattr(settings, "opensolen_remote_access_enabled", False)):
        return True
    if (getattr(settings, "opensolen_host", "") or "").strip() == "0.0.0.0":
        return True
    if (getattr(settings, "opensolen_tailscale_hostname", "") or "").strip():
        return True
    if (getattr(settings, "opensolen_lan_host", "") or "").strip():
        return True
    return False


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


def is_host_allowed(host_value: str, *, allow_testserver: bool | None = None) -> bool:
    """Validate an incoming lowercased `Host` header against exact + remote-mode allowlists."""
    cleaned = (host_value or "").strip().lower()
    if not cleaned or cleaned == "*" or cleaned.startswith("0.0.0.0"):
        return False

    allowed_hosts = build_allowed_hosts(allow_testserver=allow_testserver)
    if cleaned in allowed_hosts:
        return True

    if not is_remote_access_active():
        return False

    parsed = _split_host_port(cleaned)
    if parsed is None:
        return False
    hostname, port = parsed
    active_ports = set(_active_ports()) | {80, 443}
    if port is not None and port not in active_ports:
        return False

    if _is_tailscale_cgnat_ip(hostname):
        return True
    if _is_tailscale_magicdns(hostname):
        return True
    if _is_rfc1918_ip(hostname):
        return True
    return False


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


def _is_origin_allowed(
    origin_value: str,
    validated_host: str,
    *,
    allow_testserver: bool | None = None,
) -> bool:
    """Validate an Origin header against static allowlist or same-origin match on a validated remote Host."""
    cleaned = (origin_value or "").strip().lower()
    if not cleaned or cleaned == "null":
        return False
    allowed_origins = build_allowed_origins(allow_testserver=allow_testserver)
    if cleaned in allowed_origins:
        return True
    if is_remote_access_active():
        parsed = urlsplit(cleaned)
        if parsed.scheme in ("http", "https") and not parsed.path and not parsed.query:
            origin_netloc = (parsed.netloc or "").lower()
            if origin_netloc == validated_host:
                return True
            # Also handle default port omission (e.g. https://box.tailnet.ts.net vs box.tailnet.ts.net:443)
            host_no_default = validated_host.removesuffix(":443") if parsed.scheme == "https" else validated_host.removesuffix(":80")
            if origin_netloc == host_no_default:
                return True
    return False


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

        if not is_host_allowed(host_value, allow_testserver=self._allow_testserver):
            return await _reject_scope(scope, send, 403, "Host not allowed.")

        # 3. Strict Origin & Sec-Fetch-Site enforcement on /api/* and WebSocket
        path = str(scope.get("path") or "")
        is_api_or_ws = scope_type == "websocket" or path == "/api" or path.startswith("/api/")
        if is_api_or_ws:
            if origins:
                origin_value = origins[0].lower()
                if origin_value == "null":
                    return await _reject_scope(scope, send, 403, "Null Origin is forbidden.")
                if not _is_origin_allowed(
                    origin_value,
                    host_value,
                    allow_testserver=self._allow_testserver,
                ):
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
