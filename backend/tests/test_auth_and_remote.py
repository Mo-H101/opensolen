"""
Offline-safe tests for OpenSolen v1.6 Phone Access:
- Passphrase/PIN Auth Gate (HMAC-SHA256 signed cookies + Bearer auth)
- Reverse-proxy / Tailscale header bypass protection
- Per-IP brute-force 429 throttle
- Single-origin SPA static serving with path traversal protection
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.main import app
from app.services.auth import SESSION_COOKIE_NAME
from app.services.llm.freellmapi_client import freellmapi_client


def _stub_health_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        freellmapi_client,
        "ahealth_check",
        AsyncMock(return_value=(True, "ok")),
    )


def test_auth_disabled_by_default_allows_api(monkeypatch: pytest.MonkeyPatch):
    _stub_health_ok(monkeypatch)
    monkeypatch.setattr(settings, "opensolen_access_token", "")

    client = TestClient(app)
    status_resp = client.get("/api/auth/status")
    assert status_resp.status_code == 200
    assert status_resp.json() == {
        "auth_enabled": False,
        "authenticated": True,
        "localhost_bypass": False,
    }

    conv_resp = client.get("/api/conversations")
    assert conv_resp.status_code == 200


def test_auth_enabled_blocks_protected_routes_but_allows_public_routes(
    monkeypatch: pytest.MonkeyPatch,
):
    _stub_health_ok(monkeypatch)
    monkeypatch.setattr(settings, "opensolen_access_token", "opensolen-secret-pin-2026")
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", False)

    client = TestClient(app)
    # Public endpoints remain reachable
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200

    status_resp = client.get("/api/auth/status")
    assert status_resp.status_code == 200
    assert status_resp.json() == {
        "auth_enabled": True,
        "authenticated": False,
        "localhost_bypass": False,
    }

    # Protected API routes must return 401
    for path in (
        "/api/conversations",
        "/api/dashboard/summary",
        "/api/memories",
        "/api/files/retention",
        "/api/notebooks",
        "/api/tasks",
    ):
        resp = client.get(path)
        assert resp.status_code == 401, f"Expected 401 on {path}, got {resp.status_code}"
        assert resp.json()["detail"] == "Authentication required."


def test_login_sets_signed_httponly_cookie_and_logout_clears_it(
    monkeypatch: pytest.MonkeyPatch,
):
    secret = "super-secret-passphrase-99"
    monkeypatch.setattr(settings, "opensolen_access_token", secret)
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", False)

    client = TestClient(app, base_url="https://testserver")
    # Invalid token fails with 401
    bad = client.post("/api/auth/login", json={"token": "wrong-pin"})
    assert bad.status_code == 401

    # Valid login over HTTPS proxy sets Secure, HttpOnly, SameSite=Lax signed cookie
    ok = client.post(
        "/api/auth/login",
        json={"token": secret},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert ok.status_code == 200
    assert ok.json() == {"authenticated": True}

    set_cookie_header = ok.headers.get("set-cookie", "")
    assert f"{SESSION_COOKIE_NAME}=" in set_cookie_header
    assert "httponly" in set_cookie_header.lower()
    assert "samesite=lax" in set_cookie_header.lower()
    assert "secure" in set_cookie_header.lower()
    # Raw passphrase must NEVER appear inside the cookie value
    assert secret not in set_cookie_header

    # Authenticated session unlocks /api/*
    assert client.get("/api/conversations").status_code == 200
    assert client.get("/api/auth/status").json() == {
        "auth_enabled": True,
        "authenticated": True,
        "localhost_bypass": False,
    }

    # Rotating OPENSOLEN_ACCESS_TOKEN immediately invalidates existing cookie
    monkeypatch.setattr(settings, "opensolen_access_token", "rotated-new-token")
    assert client.get("/api/conversations").status_code == 401

    # Restore original token and verify logout clears session
    monkeypatch.setattr(settings, "opensolen_access_token", secret)
    assert client.get("/api/conversations").status_code == 200

    logout_resp = client.post("/api/auth/logout")
    assert logout_resp.status_code == 200
    assert logout_resp.json() == {"authenticated": False}
    assert client.get("/api/conversations").status_code == 401


def test_bearer_auth_and_tampered_cookie_rejection(monkeypatch: pytest.MonkeyPatch):
    secret = "bearer-test-token-42"
    monkeypatch.setattr(settings, "opensolen_access_token", secret)
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", False)

    client = TestClient(app)
    # Valid Bearer succeeds
    ok = client.get(
        "/api/conversations",
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert ok.status_code == 200

    # Invalid Bearer fails
    bad_bearer = client.get(
        "/api/conversations",
        headers={"Authorization": "Bearer not-the-token"},
    )
    assert bad_bearer.status_code == 401

    # Tampered cookie fails
    client.cookies.set(SESSION_COOKIE_NAME, "eyJleHAiOjk5OTk5OTk5OTl9.tamperedsig")
    bad_cookie = client.get("/api/conversations")
    assert bad_cookie.status_code == 401


def test_localhost_bypass_works_directly_but_is_disabled_with_proxy_headers(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "opensolen_access_token", "remote-pin-777")
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", True)

    # Direct loopback socket with NO proxy headers -> bypasses auth
    local_client = TestClient(app, client=("127.0.0.1", 51234))
    status_resp = local_client.get("/api/auth/status")
    assert status_resp.status_code == 200
    assert status_resp.json() == {
        "auth_enabled": True,
        "authenticated": True,
        "localhost_bypass": True,
    }
    assert local_client.get("/api/conversations").status_code == 200

    # Same 127.0.0.1 socket WITH X-Forwarded-For (reverse proxy) -> MUST require auth!
    proxied_xff = local_client.get(
        "/api/conversations",
        headers={"X-Forwarded-For": "100.64.0.12"},
    )
    assert proxied_xff.status_code == 401

    proxied_status = local_client.get(
        "/api/auth/status",
        headers={"X-Forwarded-For": "100.64.0.12"},
    )
    assert proxied_status.json() == {
        "auth_enabled": True,
        "authenticated": False,
        "localhost_bypass": False,
    }

    # Same 127.0.0.1 socket WITH Tailscale-User-Login (tailscale serve) -> MUST require auth!
    proxied_ts = local_client.get(
        "/api/conversations",
        headers={"Tailscale-User-Login": "user@example.com"},
    )
    assert proxied_ts.status_code == 401


def test_login_brute_force_rate_limit_returns_429(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "opensolen_access_token", "correct-passphrase")
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", False)

    client = TestClient(app)
    for _ in range(5):
        resp = client.post(
            "/api/auth/login",
            json={"token": "wrong-guess"},
            headers={"X-Forwarded-For": "203.0.113.55"},
        )
        assert resp.status_code == 401

    throttled = client.post(
        "/api/auth/login",
        json={"token": "correct-passphrase"},
        headers={"X-Forwarded-For": "203.0.113.55"},
    )
    assert throttled.status_code == 429
    assert "Retry-After" in throttled.headers
    assert int(throttled.headers["Retry-After"]) >= 1

    # Different IP is unaffected
    other_ip = client.post(
        "/api/auth/login",
        json={"token": "correct-passphrase"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    assert other_ip.status_code == 200


def test_spa_static_serving_and_security(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    dist_dir = tmp_path / "frontend_dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body><div id='root'>OpenSolen SPA</div></body></html>",
        encoding="utf-8",
    )
    (assets_dir / "app.js").write_text("console.log('opensolen');", encoding="utf-8")
    (dist_dir / "manifest.webmanifest").write_text('{"name":"OpenSolen"}', encoding="utf-8")

    # Secret file outside dist_dir that must never be served via path traversal
    secret_outside = tmp_path / "secret.txt"
    secret_outside.write_text("TOP_SECRET", encoding="utf-8")

    monkeypatch.setattr(settings, "opensolen_serve_frontend", True)
    monkeypatch.setattr(settings, "opensolen_frontend_dist_dir", str(dist_dir))
    monkeypatch.setattr(settings, "opensolen_access_token", "lock-screen-token")
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", False)

    client = TestClient(app)
    # Root & SPA routes load even while unauthenticated (so Lock Screen can render)
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "OpenSolen SPA" in root_resp.text

    spa_route = client.get("/chat/some-conversation")
    assert spa_route.status_code == 200
    assert "OpenSolen SPA" in spa_route.text

    # Static assets & manifest load
    asset_resp = client.get("/assets/app.js")
    assert asset_resp.status_code == 200
    assert "console.log('opensolen')" in asset_resp.text

    manifest_resp = client.get("/manifest.webmanifest")
    assert manifest_resp.status_code == 200
    assert '"name":"OpenSolen"' in manifest_resp.text

    # Missing static asset returns 404 (not index.html)
    missing_asset = client.get("/assets/does-not-exist.js")
    assert missing_asset.status_code == 404

    # Path traversal attempts are blocked
    for traversal in ("/%2e%2e/secret.txt", "/assets/%2e%2e/%2e%2e/secret.txt"):
        trav_resp = client.get(traversal)
        assert trav_resp.status_code == 404
        assert "TOP_SECRET" not in trav_resp.text

    # Authenticated /api/nonexistent MUST return 404 (never swallowed by SPA fallback!)
    api_404 = client.get(
        "/api/nonexistent-endpoint-xyz",
        headers={"Authorization": "Bearer lock-screen-token"},
    )
    assert api_404.status_code == 404
    assert "OpenSolen SPA" not in api_404.text

    # Non-GET requests to unknown /api/* routes MUST return 404 (never 405 Method Not Allowed)
    for serve_flag in (True, False):
        monkeypatch.setattr(settings, "opensolen_serve_frontend", serve_flag)
        put_resp = client.put(
            "/api/does-not-exist",
            headers={"Authorization": "Bearer lock-screen-token"},
            json={"content": "test"},
        )
        assert put_resp.status_code == 404, (
            f"Expected 404 on PUT /api/does-not-exist (serve={serve_flag}), got {put_resp.status_code}"
        )
        post_resp = client.post(
            "/api/does-not-exist",
            headers={"Authorization": "Bearer lock-screen-token"},
            json={"content": "test"},
        )
        assert post_resp.status_code == 404, (
            f"Expected 404 on POST /api/does-not-exist (serve={serve_flag}), got {post_resp.status_code}"
        )
