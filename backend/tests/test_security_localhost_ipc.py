"""
Offline security CI suite for OpenSolen v2.0 Milestone 2.1:
Zero-Loopback-Trust IPC, HostAndOriginGuardMiddleware, Dynamic Port Security,
Health HMAC Proof, and Desktop Cookie Exchange.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest

from app.brand import get_brand
from app.core.config import settings
from app.core.ipc import (
    bind_exclusive_socket,
    desktop_cookie_name,
    ingest_ipc_from_stdin,
    ipc_state,
)
from app.main import app
from app.middleware.host_origin_guard import HostAndOriginGuardMiddleware
from app.services.llm.freellmapi_client import freellmapi_client


def _stub_health_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        freellmapi_client,
        "ahealth_check",
        AsyncMock(return_value=(True, "ok")),
    )


async def _run_raw_asgi(
    asgi_app,
    *,
    path: str = "/api/health",
    method: str = "GET",
    raw_headers: list[tuple[bytes, bytes]],
) -> tuple[int, dict[str, str], bytes]:
    """Invoke an ASGI app directly with raw header tuples (preserving duplicates)."""
    status_code = 0
    resp_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": raw_headers,
        "client": ("127.0.0.1", 51234),
        "server": ("127.0.0.1", 8080),
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
            for k, v in message.get("headers") or []:
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body") or b"")

    await asgi_app(scope, receive, send)
    return status_code, resp_headers, b"".join(body_chunks)


async def _ok_inner_app(scope, receive, send):
    body = b'{"ok":true}'
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


@pytest.mark.asyncio
async def test_missing_or_duplicate_security_headers_return_400():
    guard = HostAndOriginGuardMiddleware(_ok_inner_app, allow_testserver=False)

    # Missing Host -> 400
    status, _, _ = await _run_raw_asgi(guard, raw_headers=[])
    assert status == 400

    # Duplicate Host -> 400
    status, _, _ = await _run_raw_asgi(
        guard,
        raw_headers=[
            (b"host", b"127.0.0.1:8080"),
            (b"host", b"127.0.0.1:8080"),
        ],
    )
    assert status == 400

    # Duplicate Origin -> 400
    origin_val = f"http://127.0.0.1:{settings.opensolen_port}".encode("ascii")
    status, _, _ = await _run_raw_asgi(
        guard,
        raw_headers=[
            (b"host", f"127.0.0.1:{settings.opensolen_port}".encode("ascii")),
            (b"origin", origin_val),
            (b"origin", origin_val),
        ],
    )
    assert status == 400

    # Duplicate Sec-Fetch-Site -> 400
    status, _, _ = await _run_raw_asgi(
        guard,
        raw_headers=[
            (b"host", f"127.0.0.1:{settings.opensolen_port}".encode("ascii")),
            (b"sec-fetch-site", b"same-origin"),
            (b"sec-fetch-site", b"cross-site"),
        ],
    )
    assert status == 400


@pytest.mark.asyncio
async def test_dns_rebinding_and_invalid_hosts_rejected():
    guard = HostAndOriginGuardMiddleware(_ok_inner_app, allow_testserver=False)

    for bad_host in (b"evil.com:8080", b"0.0.0.0:8080", b"*", b"attacker.local:8080"):
        status, _, _ = await _run_raw_asgi(
            guard,
            raw_headers=[(b"host", bad_host)],
        )
        assert status == 403, f"Expected 403 for Host {bad_host!r}, got {status}"

    for good_host in (
        f"127.0.0.1:{settings.opensolen_port}".encode("ascii"),
        f"localhost:{settings.opensolen_port}".encode("ascii"),
        f"[::1]:{settings.opensolen_port}".encode("ascii"),
    ):
        status, _, _ = await _run_raw_asgi(
            guard,
            raw_headers=[(b"host", good_host)],
        )
        assert status == 200, f"Expected 200 for Host {good_host!r}, got {status}"


@pytest.mark.asyncio
async def test_origin_null_and_sec_fetch_site_cross_or_same_site_blocked_on_api():
    guard = HostAndOriginGuardMiddleware(_ok_inner_app, allow_testserver=False)
    valid_host = f"127.0.0.1:{settings.opensolen_port}".encode("ascii")

    # Origin: null -> 403
    status, _, _ = await _run_raw_asgi(
        guard,
        path="/api/conversations",
        raw_headers=[(b"host", valid_host), (b"origin", b"null")],
    )
    assert status == 403

    # Untrusted Origin -> 403
    evil_origin = ("https" + "://" + "evil.example").encode("ascii")
    status, _, _ = await _run_raw_asgi(
        guard,
        path="/api/conversations",
        raw_headers=[(b"host", valid_host), (b"origin", evil_origin)],
    )
    assert status == 403

    # Sec-Fetch-Site: cross-site and same-site -> 403
    for blocked_sfs in (b"cross-site", b"same-site"):
        status, _, _ = await _run_raw_asgi(
            guard,
            path="/api/conversations",
            raw_headers=[(b"host", valid_host), (b"sec-fetch-site", blocked_sfs)],
        )
        assert status == 403

    # Sec-Fetch-Site: same-origin and none -> 200
    for allowed_sfs in (b"same-origin", b"none"):
        status, _, _ = await _run_raw_asgi(
            guard,
            path="/api/conversations",
            raw_headers=[(b"host", valid_host), (b"sec-fetch-site", allowed_sfs)],
        )
        assert status == 200

    # Tauri bundled origins allowed
    for scheme in ("http", "https"):
        tauri_origin = f"{scheme}://tauri.localhost".encode("ascii")
        status, _, _ = await _run_raw_asgi(
            guard,
            path="/api/conversations",
            raw_headers=[(b"host", valid_host), (b"origin", tauri_origin)],
        )
        assert status == 200


def test_health_challenge_returns_exact_hmac_sha256_proof(monkeypatch: pytest.MonkeyPatch):
    _stub_health_ok(monkeypatch)
    token = "ephemeral-ipc-secret-token-256bit"
    bound_port = 18080
    ipc_state.configure(ipc_token=token, router_token="ephemeral-router-token", bound_port=bound_port)

    client = TestClient(app)
    challenge = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    resp = client.get(f"/api/health?challenge={challenge}")
    assert resp.status_code == 200

    proof_header = get_brand().health_proof_header
    received_proof = resp.headers.get(proof_header)
    assert received_proof is not None

    expected_proof = hmac.new(
        token.encode("utf-8"),
        f"{challenge}:{bound_port}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    assert received_proof == expected_proof
    assert ipc_state.verify_health_proof(challenge, received_proof)
    assert not ipc_state.verify_health_proof(challenge, "0" * 64)
    # Token must NEVER leak in /api/health JSON payload
    assert token not in resp.text


def test_desktop_exchange_requires_ipc_token_and_mints_strict_httponly_cookie():
    token = "desktop-ipc-token-xyz-999"
    ipc_state.configure(ipc_token=token, bound_port=8080)
    ipc_header = get_brand().ipc_header

    client = TestClient(app, client=("127.0.0.1", 52000))

    # Missing header -> 401
    missing = client.post("/api/auth/desktop-exchange")
    assert missing.status_code == 401

    # Wrong token -> 401
    wrong = client.post("/api/auth/desktop-exchange", headers={ipc_header: "wrong-token"})
    assert wrong.status_code == 401

    # Valid token -> 200 + HttpOnly; SameSite=Strict cookie
    ok = client.post("/api/auth/desktop-exchange", headers={ipc_header: token})
    assert ok.status_code == 200
    assert ok.json() == {"ok": True}

    set_cookie = ok.headers.get("set-cookie", "")
    assert f"{desktop_cookie_name()}=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=strict" in set_cookie.lower()
    assert token not in set_cookie

    # Exchanged desktop cookie unlocks protected API on direct loopback without exposing ipc_token
    conv_resp = client.get("/api/conversations")
    assert conv_resp.status_code == 200


def test_localhost_bypass_enforces_all_three_conditions_in_ipc_mode(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", True)
    token = "ipc-zero-loopback-trust-secret"
    ipc_state.configure(ipc_token=token, bound_port=8080)
    ipc_header = get_brand().ipc_header

    client = TestClient(app, client=("127.0.0.1", 53000))

    # 1. Loopback WITHOUT X-OpenSolen-IPC-Token -> 401
    no_token = client.get("/api/conversations")
    assert no_token.status_code == 401

    # 2. Loopback WITH valid X-OpenSolen-IPC-Token AND X-Forwarded-For -> 401 (proxy header disqualifies bypass)
    with_xff = client.get(
        "/api/conversations",
        headers={ipc_header: token, "X-Forwarded-For": "100.64.0.10"},
    )
    assert with_xff.status_code == 401

    # 3. Loopback WITH valid X-OpenSolen-IPC-Token AND Tailscale-User-Login -> 401
    with_ts = client.get(
        "/api/conversations",
        headers={ipc_header: token, "Tailscale-User-Login": "alice@example.com"},
    )
    assert with_ts.status_code == 401

    # 4. Loopback WITH valid X-OpenSolen-IPC-Token AND zero proxy headers -> 200
    valid = client.get("/api/conversations", headers={ipc_header: token})
    assert valid.status_code == 200


def test_stdin_ipc_ingestion_and_router_token_header_and_exclusive_socket():
    stdin_buf = io.StringIO(
        json.dumps({"ipc_token": "stdin-ipc-tok", "router_token": "stdin-router-tok"}) + "\n"
    )
    meta = ingest_ipc_from_stdin(stdin_buf)
    assert meta == {"ipc_active": True, "router_token_present": True}
    assert ipc_state.verify_ipc_token("stdin-ipc-tok")
    assert freellmapi_client._headers()["Authorization"] == "Bearer stdin-router-tok"

    sock, bound_port = bind_exclusive_socket("127.0.0.1", preferred_port=0, fallback_ports=())
    try:
        assert bound_port > 0
        assert ipc_state.bound_port == bound_port
    finally:
        sock.close()


def test_clean_desktop_install_auto_auth_handshake_without_passphrase(
    monkeypatch: pytest.MonkeyPatch,
):
    """Simulate a fresh desktop install (--ipc-stdin active, NO passphrase/token set)."""
    monkeypatch.setattr(settings, "opensolen_access_token", "")
    monkeypatch.setattr(settings, "opensolen_access_passphrase_hash", "")
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", True)

    token = "clean-install-ephemeral-ipc-token-256bit"
    ipc_state.configure(ipc_token=token, bound_port=8080)
    ipc_header = get_brand().ipc_header

    client = TestClient(app, client=("127.0.0.1", 54123))

    # 1. GET /api/auth/status WITHOUT IPC token -> unauthenticated (blocks untrusted browser tabs)
    unauth = client.get("/api/auth/status")
    assert unauth.status_code == 200
    assert unauth.json() == {
        "auth_enabled": True,
        "authenticated": False,
        "localhost_bypass": False,
    }

    # 2. POST /api/auth/desktop-exchange WITH valid IPC token -> 200 + HttpOnly; SameSite=Strict cookie
    exch = client.post("/api/auth/desktop-exchange", headers={ipc_header: token})
    assert exch.status_code == 200
    assert exch.json() == {"ok": True}
    set_cookie = exch.headers.get("set-cookie", "")
    assert f"{desktop_cookie_name()}=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=strict" in set_cookie.lower()

    # 3. Subsequent GET /api/auth/status with exchanged cookie (and with IPC header) -> authenticated: True
    authed_via_cookie = client.get("/api/auth/status")
    assert authed_via_cookie.status_code == 200
    assert authed_via_cookie.json() == {
        "auth_enabled": True,
        "authenticated": True,
        "localhost_bypass": True,
    }

    authed_via_header = client.get("/api/auth/status", headers={ipc_header: token})
    assert authed_via_header.status_code == 200
    assert authed_via_header.json() == {
        "auth_enabled": True,
        "authenticated": True,
        "localhost_bypass": True,
    }


def test_freellmapi_client_discovers_router_unified_api_key_from_freeapi_db(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
):
    import sqlite3

    db_path = tmp_path / "freeapi.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('unified_api_key', 'freellmapi-test-unified-key-123456')"
        )
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setenv("FREEAPI_DB_PATH", str(db_path))
    freellmapi_client._discovered_router_key = ""
    freellmapi_client._discovered_router_key_db_path = ""
    try:
        headers = freellmapi_client._headers()
        assert headers["Authorization"] == "Bearer freellmapi-test-unified-key-123456"
    finally:
        freellmapi_client._discovered_router_key = ""
        freellmapi_client._discovered_router_key_db_path = ""
