"""
Offline security CI suite for OpenSolen v2.0 Milestone 2.1:
Argon2id Remote AuthGateMiddleware, Zero-Loopback-Exemption Progressive Backoff,
Rotatable 256-Bit Session HMAC Key, Active SSE Stream Revocation, and LAN Bind Guard.
"""

from __future__ import annotations

import asyncio
import time

from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.core.ipc import validate_bind_host_security
from app.main import app
from app.services.auth import (
    HTTPS_SESSION_COOKIE_NAME,
    LOCKOUT_SCHEDULE_SECONDS,
    LoginRateLimiter,
    active_remote_streams,
    create_session_cookie_value,
    get_remote_session_hmac_key,
    hash_passphrase,
    hash_passphrase_async,
    login_rate_limiter,
    verify_passphrase_hash,
    verify_passphrase_hash_async,
    verify_session_cookie_value,
    _session_store,
)


@pytest.mark.asyncio
async def test_argon2id_hash_and_verify_round_trip_off_loop():
    secret = "correct-horse-battery-staple-2026"
    hashed = await hash_passphrase_async(secret)

    assert hashed.startswith("$argon2id$")
    assert "m=65536,t=3,p=1" in hashed
    assert await verify_passphrase_hash_async(hashed, secret) is True
    assert await verify_passphrase_hash_async(hashed, "wrong-passphrase") is False
    # Random 16-byte salt guarantees distinct hashes for identical passphrases
    hashed_2 = hash_passphrase(secret)
    assert hashed_2 != hashed
    assert verify_passphrase_hash(hashed_2, secret) is True


def test_argon2id_login_sets_host_prefixed_cookie_on_https(monkeypatch: pytest.MonkeyPatch):
    secret = "opensolen-remote-passphrase-v2"
    monkeypatch.setattr(settings, "opensolen_access_passphrase_hash", hash_passphrase(secret))
    monkeypatch.setattr(settings, "opensolen_access_token", "")
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", False)

    client = TestClient(app, base_url="https://testserver")
    resp = client.post(
        "/api/auth/login",
        json={"token": secret},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"authenticated": True}

    set_cookie = resp.headers.get("set-cookie", "")
    assert f"{HTTPS_SESSION_COOKIE_NAME}=" in set_cookie
    assert "secure" in set_cookie.lower()
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()
    assert secret not in set_cookie

    assert client.get("/api/conversations").status_code == 200


def test_progressive_backoff_enforced_on_loopback_and_ignores_spoofed_xff(
    monkeypatch: pytest.MonkeyPatch,
):
    secret = "loopback-throttle-secret"
    monkeypatch.setattr(settings, "opensolen_access_token", secret)
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", False)
    monkeypatch.setattr(settings, "opensolen_trust_proxy_headers", False)

    # Direct 127.0.0.1 client trying to spoof X-Forwarded-For on every attempt
    client = TestClient(app, client=("127.0.0.1", 54321))
    for i in range(5):
        resp = client.post(
            "/api/auth/login",
            json={"token": f"wrong-guess-{i}"},
            headers={"X-Forwarded-For": f"198.51.100.{i + 1}"},
        )
        assert resp.status_code == 401

    # 6th attempt from 127.0.0.1 MUST be 429 even with yet another spoofed X-Forwarded-For
    blocked = client.post(
        "/api/auth/login",
        json={"token": secret},
        headers={"X-Forwarded-For": "198.51.100.250"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 55

    # Verify progressive lockout schedule 60 -> 120 -> 300 -> 900 directly
    limiter = LoginRateLimiter(max_failures=5, window_seconds=60)
    durations = []
    for expected in LOCKOUT_SCHEDULE_SECONDS:
        for _ in range(4):
            assert limiter.record_failure("127.0.0.1") == 0
        durations.append(limiter.record_failure("127.0.0.1"))
    assert tuple(durations) == (60, 120, 300, 900)


def test_logout_all_rotates_hmac_key_invalidates_cookies_and_cancels_active_streams(
    monkeypatch: pytest.MonkeyPatch,
):
    secret = "logout-all-test-secret"
    monkeypatch.setattr(settings, "opensolen_access_token", secret)
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", False)

    client = TestClient(app, client=("192.168.1.55", 50000))
    login_resp = client.post("/api/auth/login", json={"token": secret})
    assert login_resp.status_code == 200
    assert client.get("/api/conversations").status_code == 200

    key_before = get_remote_session_hmac_key()
    # Register two simulated active remote SSE streams
    cancelled_callbacks: list[str] = []
    ev1 = asyncio.Event()
    ev2 = asyncio.Event()
    active_remote_streams.register(
        "stream-1",
        cancel_event=ev1,
        on_cancel=lambda: cancelled_callbacks.append("stream-1"),
    )
    active_remote_streams.register(
        "stream-2",
        cancel_event=ev2,
        on_cancel=lambda: cancelled_callbacks.append("stream-2"),
    )
    assert active_remote_streams.active_count() == 2

    # Save a copy of the cookie from a second remote device before logout-all
    other_device_cookie = create_session_cookie_value()
    assert verify_session_cookie_value(other_device_cookie) is True

    logout_all_resp = client.post("/api/auth/logout-all")
    assert logout_all_resp.status_code == 200
    body = logout_all_resp.json()
    assert body["authenticated"] is False
    assert body["revoked_all"] is True
    assert body["cancelled_streams"] == 2

    # HMAC key rotated -> all existing remote cookies invalidated immediately
    assert get_remote_session_hmac_key() != key_before
    assert verify_session_cookie_value(other_device_cookie) is False
    assert client.get("/api/conversations").status_code == 401

    # Active SSE streams signalled for cancellation
    assert ev1.is_set() is True
    assert ev2.is_set() is True
    assert set(cancelled_callbacks) == {"stream-1", "stream-2"}
    assert active_remote_streams.active_count() == 0


def test_idle_ttl_expires_stale_remote_session(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "opensolen_access_token", "idle-ttl-secret")
    monkeypatch.setattr(settings, "opensolen_session_idle_ttl_hours", 24)

    cookie = create_session_cookie_value()
    assert verify_session_cookie_value(cookie) is True

    # Simulate 25 hours of inactivity on the session ID
    for sid in list(_session_store._session_last_seen.keys()):
        _session_store.set_last_seen_for_tests(sid, time.time() - (25 * 3600))

    assert verify_session_cookie_value(cookie) is False


def test_lan_bind_refused_without_remote_auth_configured(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "opensolen_access_passphrase_hash", "")
    monkeypatch.setattr(settings, "opensolen_access_token", "")

    # Loopback bind is always allowed without remote auth
    validate_bind_host_security("127.0.0.1")
    validate_bind_host_security("::1")
    validate_bind_host_security("localhost")

    # Non-loopback LAN / wildcard bind MUST be refused
    with pytest.raises(RuntimeError, match="Refusing to bind non-loopback host"):
        validate_bind_host_security("0.0.0.0")

    with pytest.raises(RuntimeError, match="Refusing to bind non-loopback host"):
        validate_bind_host_security("192.168.1.42")

    # Once Argon2id passphrase hash is configured, LAN bind is permitted
    monkeypatch.setattr(settings, "opensolen_access_passphrase_hash", hash_passphrase("strong-lan-pass"))
    validate_bind_host_security("0.0.0.0")
    validate_bind_host_security("192.168.1.42")
