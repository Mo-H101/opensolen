"""
Live Network & Tailscale Remote Access Discovery API for OpenSolen v2.0.

Routes (protected by AuthGateMiddleware):
- GET  /api/network/remote-access  — Detect live Tailscale IP/MagicDNS/Serve + Local Wi-Fi LAN IP + listener state
- POST /api/network/tailscale-serve — Enable private `tailscale serve --bg <port>` HTTPS proxy (never Funnel)
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
from typing import Any

from fastapi import APIRouter

from app.core.config import settings
from app.core.ipc import ipc_state
from app.services.auth import is_remote_auth_configured
from app.services.settings_store import settings_store

router = APIRouter(prefix="/api/network", tags=["network"])

_TAILSCALE_WINDOWS_FALLBACK = Path(r"C:\Program Files\Tailscale\tailscale.exe")


def _find_tailscale_binary() -> str | None:
    found = shutil.which("tailscale") or shutil.which("tailscale.exe")
    if found:
        return found
    if os.name == "nt" and _TAILSCALE_WINDOWS_FALLBACK.is_file():
        return str(_TAILSCALE_WINDOWS_FALLBACK)
    return None


def _run_cli_json(argv: list[str], timeout: float = 1.5) -> tuple[bool, Any, str]:
    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "timeout": timeout,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        res = subprocess.run(argv, **kwargs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, None, str(exc)
    out = (res.stdout or b"").decode("utf-8", errors="replace").strip()
    err = (res.stderr or b"").decode("utf-8", errors="replace").strip()
    if res.returncode != 0:
        return False, None, err or out or f"exit code {res.returncode}"
    if not out:
        return True, {}, ""
    try:
        return True, json.loads(out), ""
    except json.JSONDecodeError:
        return True, out, ""


def _detect_lan_ipv4() -> str | None:
    """Detect the primary RFC 1918 local Wi-Fi / LAN IPv4 address without sending network traffic."""
    candidates: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.5)
            sock.connect(("192.0.2.1", 80))
            ip = sock.getsockname()[0]
            if ip:
                candidates.append(ip)
    except OSError:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip and ip not in candidates:
                candidates.append(ip)
    except OSError:
        pass

    for raw in candidates:
        try:
            addr = ipaddress.IPv4Address(raw)
        except ValueError:
            continue
        if addr.is_loopback or addr.is_link_local:
            continue
        # Skip Tailscale CGNAT range (100.64.0.0/10) when looking for local Wi-Fi IP
        if addr in ipaddress.ip_network("100.64.0.0/10"):
            continue
        if addr.is_private:
            return str(addr)
    return None


def _probe_tailscale_status(port: int) -> dict[str, Any]:
    ts_bin = _find_tailscale_binary()
    if not ts_bin:
        return {
            "installed": False,
            "connected": False,
            "ip": None,
            "ip_url": None,
            "dns_name": None,
            "https_url": None,
            "serve_active": False,
        }

    ok, data, _err = _run_cli_json([ts_bin, "status", "--json"], timeout=1.5)
    if not ok or not isinstance(data, dict):
        return {
            "installed": True,
            "connected": False,
            "ip": None,
            "ip_url": None,
            "dns_name": None,
            "https_url": None,
            "serve_active": False,
        }

    backend_state = str(data.get("BackendState") or "")
    connected = backend_state.lower() == "running"
    self_info = data.get("Self") if isinstance(data.get("Self"), dict) else {}
    ts_ips = self_info.get("TailscaleIPs") if isinstance(self_info.get("TailscaleIPs"), list) else []
    ipv4: str | None = None
    for candidate in ts_ips:
        try:
            addr = ipaddress.ip_address(str(candidate).strip())
            if isinstance(addr, ipaddress.IPv4Address):
                ipv4 = str(addr)
                break
        except ValueError:
            continue

    dns_name = str(self_info.get("DNSName") or "").strip().rstrip(".") or None
    ip_url = f"http://{ipv4}:{port}" if ipv4 else None
    https_url = f"https://{dns_name}" if dns_name else None

    serve_active = False
    if connected and dns_name:
        serve_ok, serve_data, _ = _run_cli_json([ts_bin, "serve", "status", "--json"], timeout=1.5)
        if serve_ok and isinstance(serve_data, dict):
            web_map = serve_data.get("Web") or serve_data.get("TCP") or {}
            if isinstance(web_map, dict) and len(web_map) > 0:
                serve_active = True

    return {
        "installed": True,
        "connected": connected and bool(ipv4),
        "ip": ipv4,
        "ip_url": ip_url,
        "dns_name": dns_name,
        "https_url": https_url,
        "serve_active": serve_active,
    }


def _build_remote_access_payload() -> dict[str, Any]:
    raw_settings = settings_store.load_raw()
    privacy_cfg = raw_settings.get("privacy") or {}
    remote_enabled = bool(
        privacy_cfg.get("remote_access_enabled", settings.opensolen_remote_access_enabled)
    )
    active_port = int(ipc_state.bound_port or settings.opensolen_port)
    bind_host = (
        os.environ.get("OPENSOLEN_BIND_HOST") or settings.opensolen_host or "127.0.0.1"
    ).strip()
    configured_host = str(
        privacy_cfg.get("opensolen_host") or ("0.0.0.0" if remote_enabled else bind_host)
    ).strip()

    ts_info = _probe_tailscale_status(active_port)
    lan_ip = _detect_lan_ipv4()
    lan_url = f"http://{lan_ip}:{active_port}" if lan_ip else None

    primary_url: str | None = None
    if ts_info["serve_active"] and ts_info["https_url"]:
        primary_url = ts_info["https_url"]
    elif ts_info["ip_url"]:
        primary_url = ts_info["ip_url"]
    elif lan_url:
        primary_url = lan_url

    vault_secrets = settings_store.get_masked_secrets()
    passphrase_configured = bool(
        (vault_secrets.get("remote_passphrase") or {}).get("configured")
        or is_remote_auth_configured()
    )

    restart_required_for_bind = bool(
        (remote_enabled and bind_host in ("127.0.0.1", "localhost", "::1") and not ts_info["serve_active"])
        or (not remote_enabled and bind_host == "0.0.0.0")
    )

    return {
        "remote_access_enabled": remote_enabled,
        "passphrase_configured": passphrase_configured,
        "bind_host": bind_host,
        "active_bind_host": bind_host,
        "configured_bind_host": configured_host,
        "port": active_port,
        "restart_required_for_bind": restart_required_for_bind,
        "tailscale": ts_info,
        "lan": {
            "ip": lan_ip,
            "url": lan_url,
        },
        "primary_url": primary_url,
    }


@router.get("/remote-access")
async def get_remote_access_info():
    """Return live Tailscale & local Wi-Fi URLs plus remote-access listener status."""
    return await asyncio.to_thread(_build_remote_access_payload)


def _enable_tailscale_serve_sync(port: int) -> dict[str, Any]:
    ts_bin = _find_tailscale_binary()
    if not ts_bin:
        return {
            "ok": False,
            "https_url": None,
            "message": "Tailscale CLI was not found on this machine.",
            "guidance": "Install Tailscale from tailscale.com and sign in to your private tailnet.",
        }

    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "timeout": 5.0,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    try:
        res = subprocess.run([ts_bin, "serve", "--bg", str(int(port))], **kwargs)
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "https_url": None,
            "message": "Timed out enabling Tailscale Serve.",
            "guidance": "Open your Tailscale Admin Console → DNS and ensure HTTPS Certificates are enabled, then retry.",
        }
    except OSError as exc:
        return {
            "ok": False,
            "https_url": None,
            "message": f"Failed to run Tailscale CLI: {exc}",
            "guidance": "Verify Tailscale is installed and running.",
        }

    combined = (
        (res.stdout or b"").decode("utf-8", errors="replace")
        + "\n"
        + (res.stderr or b"").decode("utf-8", errors="replace")
    ).strip()

    ts_info = _probe_tailscale_status(port)
    if res.returncode != 0:
        needs_https_toggle = "https" in combined.lower() or "cert" in combined.lower() or "enable" in combined.lower()
        return {
            "ok": False,
            "https_url": ts_info.get("https_url"),
            "message": combined.splitlines()[-1] if combined else f"tailscale serve exited with code {res.returncode}",
            "guidance": (
                "Enable HTTPS Certificates in your Tailscale Admin Console (DNS → HTTPS Certificates), then click Enable Tailscale HTTPS again."
                if needs_https_toggle
                else "Ensure Tailscale is connected and retry."
            ),
        }

    return {
        "ok": True,
        "https_url": ts_info.get("https_url"),
        "serve_active": True,
        "message": f"Private Tailscale HTTPS enabled at {ts_info.get('https_url') or 'your tailnet URL'}.",
        "guidance": None,
    }


@router.post("/tailscale-serve")
async def enable_tailscale_serve():
    """Run `tailscale serve --bg <port>` to enable private tailnet HTTPS (never Funnel)."""
    active_port = int(ipc_state.bound_port or settings.opensolen_port)
    return await asyncio.to_thread(_enable_tailscale_serve_sync, active_port)
