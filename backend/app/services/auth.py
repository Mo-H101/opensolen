"""
Hardened authentication service for OpenSolen v2.0 (Milestone 2.1):

Provides:
- Argon2id passphrase hashing (time_cost=3, memory_cost=65536, parallelism=1,
  16-byte random salt; hashlib.scrypt fallback), offloaded via asyncio.to_thread
  behind asyncio.Semaphore(4)
- Legacy OPENSOLEN_ACCESS_TOKEN plaintext fallback preserved cleanly for CLI/tests
- Rotatable 256-bit remote_session_hmac_key decoupled from the passphrase
- 7-day absolute TTL + 24-hour idle TTL on remote sessions
- __Host-opensolen_session (Secure; HttpOnly; SameSite=Lax; Path=/) on HTTPS/Tailscale
  and opensolen_session on explicit HTTP LAN
- Progressive exponential backoff (60s -> 120s -> 300s -> 900s + global cap)
  with ZERO 127.0.0.1 exemption and no X-Forwarded-For trust on direct sockets
- Hardened AUTH_LOCALHOST_BYPASS requiring loopback socket + zero proxy headers
  + valid X-OpenSolen-IPC-Token (or exchanged desktop cookie) whenever IPC mode is active
- ActiveRemoteStreamRegistry for immediate SSE stream cancellation on logout-all
"""

from __future__ import annotations

import asyncio
import base64
from collections import defaultdict, deque
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import sys
import threading
import time
from typing import Callable, Mapping

from app.brand import get_brand
from app.core.config import settings
from app.core.ipc import desktop_cookie_name, ipc_state

_ARGON2_LOAD_LOCK = threading.Lock()
_ARGON2_LOADED = False
_ARGON2_HASHER = None
_ARGON2_ERRORS: tuple[type[BaseException], ...] = (ValueError,)


def _get_argon2_hasher():
    """Lazily import and construct Argon2id PasswordHasher on first use (saves ~280ms at boot)."""
    global _ARGON2_LOADED, _ARGON2_HASHER, _ARGON2_ERRORS
    if _ARGON2_LOADED:
        return _ARGON2_HASHER
    with _ARGON2_LOAD_LOCK:
        if _ARGON2_LOADED:
            return _ARGON2_HASHER
        try:
            from argon2 import PasswordHasher, Type as Argon2Type
            from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

            _ARGON2_HASHER = PasswordHasher(
                time_cost=3,
                memory_cost=65536,
                parallelism=1,
                hash_len=32,
                salt_len=16,
                type=Argon2Type.ID,
            )
            _ARGON2_ERRORS = (VerifyMismatchError, VerificationError, InvalidHashError)
        except Exception:  # pragma: no cover - fallback only if argon2-cffi unavailable
            _ARGON2_HASHER = None
            _ARGON2_ERRORS = (ValueError,)
        _ARGON2_LOADED = True
        return _ARGON2_HASHER

SESSION_COOKIE_NAME = "opensolen_session"
HTTPS_SESSION_COOKIE_NAME = "__Host-opensolen_session"
_SIGNING_DOMAIN = b"opensolen-session-v2"

ABSOLUTE_SESSION_TTL_MAX_SECONDS = 7 * 24 * 3600  # 7 days
DEFAULT_IDLE_SESSION_TTL_SECONDS = 24 * 3600  # 24 hours

# Any of these headers indicates the request arrived via a reverse proxy (e.g. Tailscale Serve,
# Caddy, Nginx) and must NEVER be treated as a direct host-PC localhost request.
PROXY_FORWARDING_HEADERS: frozenset[str] = frozenset(
    {
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-proto",
        "x-real-ip",
        "forwarded",
        "tailscale-user-login",
        "tailscale-user-name",
        "tailscale-user-profile-pic",
    }
)

LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 60
LOCKOUT_SCHEDULE_SECONDS: tuple[int, ...] = (60, 120, 300, 900)
GLOBAL_LOGIN_MAX_FAILURES = 30
GLOBAL_LOGIN_WINDOW_SECONDS = 300
GLOBAL_LOCKOUT_SECONDS = 60

_ARGON2_MAX_CONCURRENCY = 4
_argon2_semaphore_lock = threading.Lock()
_argon2_semaphores: dict[int, asyncio.Semaphore] = {}


def _get_argon2_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    loop_id = id(loop)
    with _argon2_semaphore_lock:
        sem = _argon2_semaphores.get(loop_id)
        if sem is None:
            sem = asyncio.Semaphore(_ARGON2_MAX_CONCURRENCY)
            _argon2_semaphores[loop_id] = sem
        return sem


# ---------------------------------------------------------------------------
# Argon2id (with scrypt fallback) passphrase hashing & verification
# ---------------------------------------------------------------------------


def hash_passphrase(passphrase: str) -> str:
    """Hash a remote access passphrase using Argon2id (t=3, m=65536, p=1, 16B salt)."""
    if not passphrase:
        raise ValueError("Passphrase must be non-empty.")
    hasher = _get_argon2_hasher()
    if hasher is not None:
        return hasher.hash(passphrase)
    # Fallback: hashlib.scrypt (N=2^14, r=8, p=1)
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"$scrypt$n=16384,r=8,p=1${_b64url_encode(salt)}${_b64url_encode(dk)}"


def verify_passphrase_hash(stored_hash: str, candidate: str) -> bool:
    """Verify a candidate passphrase against an Argon2id or scrypt hash."""
    cleaned = (stored_hash or "").strip()
    if not cleaned or not candidate:
        return False
    if cleaned.startswith("$argon2"):
        hasher = _get_argon2_hasher()
        if hasher is None:
            return False
        try:
            return bool(hasher.verify(cleaned, candidate))
        except _ARGON2_ERRORS:
            return False
        except Exception:
            return False
    if cleaned.startswith("$scrypt$"):
        try:
            parts = cleaned.split("$")
            # ['', 'scrypt', 'n=16384,r=8,p=1', salt_b64, dk_b64]
            if len(parts) != 5:
                return False
            params = dict(item.split("=", 1) for item in parts[2].split(","))
            n = int(params["n"])
            r = int(params["r"])
            p = int(params["p"])
            salt = _b64url_decode(parts[3])
            expected_dk = _b64url_decode(parts[4])
            actual_dk = hashlib.scrypt(
                candidate.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected_dk)
            )
            return hmac.compare_digest(actual_dk, expected_dk)
        except Exception:
            return False
    return False


async def hash_passphrase_async(passphrase: str) -> str:
    """Offload Argon2id hashing to a worker thread behind asyncio.Semaphore(4)."""
    sem = _get_argon2_semaphore()
    async with sem:
        return await asyncio.to_thread(hash_passphrase, passphrase)


async def verify_passphrase_hash_async(stored_hash: str, candidate: str) -> bool:
    """Offload Argon2id verification to a worker thread behind asyncio.Semaphore(4)."""
    sem = _get_argon2_semaphore()
    async with sem:
        return await asyncio.to_thread(verify_passphrase_hash, stored_hash, candidate)


# ---------------------------------------------------------------------------
# Credential configuration helpers
# ---------------------------------------------------------------------------


def _read_vault_auth_secret(*keys: str) -> str:
    """Safely read a remote-auth secret from the encrypted DPAPI secrets.vault."""
    try:
        from app.core.vault import get_vault

        vault = get_vault()
        if not vault.exists():
            return ""
        for key in keys:
            val = (vault.get(key) or "").strip()
            if val:
                return val
    except Exception:
        return ""
    return ""


def get_configured_passphrase_hash() -> str:
    """Return the configured Argon2id/scrypt passphrase hash from env/settings OR DPAPI vault."""
    env_or_live = (getattr(settings, "opensolen_access_passphrase_hash", "") or "").strip()
    if env_or_live:
        return env_or_live
    return _read_vault_auth_secret("OPENSOLEN_ACCESS_PASSPHRASE_HASH", "auth_passphrase_hash")


def get_configured_token() -> str:
    """Return the configured legacy access token from env/settings OR DPAPI vault."""
    env_or_live = (settings.opensolen_access_token or "").strip()
    if env_or_live:
        return env_or_live
    return _read_vault_auth_secret("OPENSOLEN_ACCESS_TOKEN")


def is_remote_auth_configured() -> bool:
    """Return True when an Argon2id passphrase hash or access token exists in env OR DPAPI vault."""
    return bool(get_configured_passphrase_hash() or get_configured_token())


def is_auth_enabled() -> bool:
    """Return True when remote auth is configured OR ephemeral desktop IPC mode is active."""
    return is_remote_auth_configured() or ipc_state.is_ipc_mode_active()


def _active_credential_fingerprint() -> bytes:
    """Return a non-secret digest of active configured remote credentials."""
    h = get_configured_passphrase_hash()
    t = get_configured_token()
    material = f"hash:{h}|token:{t}".encode("utf-8")
    return hashlib.sha256(material).digest()


def verify_access_token(candidate: str | None) -> bool:
    """Synchronously verify a passphrase/PIN candidate against Argon2id hash or legacy token."""
    if not candidate:
        return False
    stored_hash = get_configured_passphrase_hash()
    if stored_hash:
        if verify_passphrase_hash(stored_hash, candidate):
            return True
    configured = get_configured_token()
    if configured:
        return hmac.compare_digest(candidate.encode("utf-8"), configured.encode("utf-8"))
    return False


async def verify_access_token_async(candidate: str | None) -> bool:
    """Asynchronously verify a passphrase/PIN candidate (Argon2id offloaded off event loop)."""
    if not candidate:
        return False
    stored_hash = get_configured_passphrase_hash()
    if stored_hash:
        if await verify_passphrase_hash_async(stored_hash, candidate):
            return True
    configured = get_configured_token()
    if configured:
        return hmac.compare_digest(candidate.encode("utf-8"), configured.encode("utf-8"))
    return False


# ---------------------------------------------------------------------------
# Rotatable 256-bit Remote Session HMAC Key & Idle TTL Tracking
# ---------------------------------------------------------------------------


class _RemoteSessionStore:
    """Manages rotatable 256-bit remote_session_hmac_key and per-session idle TTLs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hmac_key: bytes | None = None
        self._session_last_seen: dict[str, float] = {}

    def _is_test_env(self) -> bool:
        return "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules

    def _key_file_path(self):
        return settings.app_data_path / "remote_session.key"

    def _load_key_from_vault_locked(self) -> bytes | None:
        from app.core.vault import get_vault

        try:
            hex_val = get_vault().get("remote_session_hmac_key")
            if hex_val:
                raw = bytes.fromhex(hex_val.strip())
                if len(raw) == 32:
                    return raw
        except Exception:
            pass
        return None

    def get_hmac_key(self) -> bytes:
        from app.core.redaction import secret_redactor

        with self._lock:
            if self._hmac_key is not None:
                return self._hmac_key
            if not self._is_test_env():
                vault_key = self._load_key_from_vault_locked()
                if vault_key is not None:
                    self._hmac_key = vault_key
                    secret_redactor.register(vault_key.hex())
                    return self._hmac_key
                path = self._key_file_path()
                try:
                    if path.is_file():
                        raw = bytes.fromhex(path.read_text(encoding="ascii").strip())
                        if len(raw) == 32:
                            self._hmac_key = raw
                            self._persist_key_locked(self._hmac_key)
                            secret_redactor.register(raw.hex())
                            return self._hmac_key
                except Exception:
                    pass
            self._hmac_key = secrets.token_bytes(32)
            self._persist_key_locked(self._hmac_key)
            secret_redactor.register(self._hmac_key.hex())
            return self._hmac_key

    def _persist_key_locked(self, key: bytes) -> None:
        if self._is_test_env():
            return
        from app.core.vault import get_vault

        try:
            get_vault().set("remote_session_hmac_key", key.hex())
            # Remove legacy plaintext remote_session.key once safely stored in secrets.vault
            legacy_path = self._key_file_path()
            if legacy_path.is_file():
                try:
                    legacy_path.unlink()
                except OSError:
                    pass
        except Exception:
            try:
                path = self._key_file_path()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(key.hex(), encoding="ascii")
            except Exception:
                pass

    def rotate_key(self) -> bytes:
        from app.core.redaction import secret_redactor

        with self._lock:
            new_key = secrets.token_bytes(32)
            self._hmac_key = new_key
            self._session_last_seen.clear()
            self._persist_key_locked(new_key)
            secret_redactor.register(new_key.hex())
            return new_key

    def record_session_created(self, sid: str, now: float) -> None:
        with self._lock:
            self._session_last_seen[sid] = now

    def check_and_touch_session(self, sid: str, issued_at: float, now: float, idle_ttl: int) -> bool:
        with self._lock:
            last_seen = self._session_last_seen.get(sid, issued_at)
            if (now - last_seen) > idle_ttl:
                self._session_last_seen.pop(sid, None)
                return False
            self._session_last_seen[sid] = now
            return True

    def set_last_seen_for_tests(self, sid: str, ts: float) -> None:
        with self._lock:
            self._session_last_seen[sid] = ts

    def reset(self) -> None:
        with self._lock:
            self._hmac_key = secrets.token_bytes(32)
            self._session_last_seen.clear()


_session_store = _RemoteSessionStore()


def rotate_session_hmac_key() -> bytes:
    """Rotate the 256-bit remote session HMAC key, immediately invalidating all remote cookies."""
    return _session_store.rotate_key()


def get_remote_session_hmac_key() -> bytes:
    return _session_store.get_hmac_key()


def _derive_effective_signing_key() -> bytes:
    """Bind the rotatable 256-bit session HMAC key to the active credential fingerprint."""
    base_key = _session_store.get_hmac_key()
    return hmac.new(base_key, _SIGNING_DOMAIN + _active_credential_fingerprint(), hashlib.sha256).digest()


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_session_cookie_value(ttl_hours: int | None = None) -> str:
    """Create a signed remote session token with 7-day max absolute TTL + 24h idle tracking."""
    if not is_remote_auth_configured():
        raise ValueError("Cannot create session cookie when remote auth is not configured.")

    hours = ttl_hours if ttl_hours is not None else int(settings.opensolen_session_ttl_hours)
    ttl_seconds = min(ABSOLUTE_SESSION_TTL_MAX_SECONDS, max(60, hours * 3600))
    now = int(time.time())
    sid = secrets.token_urlsafe(16)
    payload = {
        "sid": sid,
        "iat": now,
        "exp": now + ttl_seconds,
        "nonce": secrets.token_urlsafe(12),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)

    key = _derive_effective_signing_key()
    sig = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = _b64url_encode(sig)
    _session_store.record_session_created(sid, float(now))
    return f"{payload_b64}.{sig_b64}"


def verify_session_cookie_value(cookie_value: str | None) -> bool:
    """Validate an HMAC-SHA256 signed remote session cookie (signature, absolute TTL, idle TTL)."""
    if not is_remote_auth_configured() or not cookie_value or "." not in cookie_value:
        return False

    parts = cookie_value.split(".")
    if len(parts) != 2:
        return False
    payload_b64, sig_b64 = parts
    if not payload_b64 or not sig_b64:
        return False

    key = _derive_effective_signing_key()
    expected_sig = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).digest()
    expected_sig_b64 = _b64url_encode(expected_sig)

    if not hmac.compare_digest(sig_b64.encode("ascii"), expected_sig_b64.encode("ascii")):
        return False

    try:
        payload_bytes = _b64url_decode(payload_b64)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception:
        return False

    if not isinstance(payload, dict):
        return False

    now = time.time()
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp <= now:
        return False

    sid = payload.get("sid")
    iat = payload.get("iat", now)
    if isinstance(sid, str) and sid:
        idle_hours = int(getattr(settings, "opensolen_session_idle_ttl_hours", 24))
        idle_ttl = max(60, idle_hours * 3600)
        if not _session_store.check_and_touch_session(sid, float(iat), now, idle_ttl):
            return False

    return True


# ---------------------------------------------------------------------------
# Active Remote SSE Stream Registry (cancelled immediately on /logout-all)
# ---------------------------------------------------------------------------


class ActiveRemoteStreamRegistry:
    """Tracks active remote SSE streams so /api/auth/logout-all cancels them immediately."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._streams: dict[str, tuple[asyncio.Event | None, Callable[[], None] | None]] = {}

    def register(
        self,
        stream_id: str | None = None,
        *,
        cancel_event: asyncio.Event | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> tuple[str, asyncio.Event]:
        sid = stream_id or secrets.token_hex(8)
        ev = cancel_event if cancel_event is not None else asyncio.Event()
        with self._lock:
            self._streams[sid] = (ev, on_cancel)
        return sid, ev

    def unregister(self, stream_id: str) -> None:
        with self._lock:
            self._streams.pop(stream_id, None)

    def cancel_all(self) -> int:
        with self._lock:
            entries = list(self._streams.values())
            self._streams.clear()
        for ev, cb in entries:
            if ev is not None:
                ev.set()
            if cb is not None:
                try:
                    cb()
                except Exception:
                    pass
        return len(entries)

    def active_count(self) -> int:
        with self._lock:
            return len(self._streams)

    def reset(self) -> None:
        with self._lock:
            self._streams.clear()


active_remote_streams = ActiveRemoteStreamRegistry()


# ---------------------------------------------------------------------------
# Request inspection & hardened localhost bypass
# ---------------------------------------------------------------------------


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    cleaned = host.strip().lower().strip("[]")
    if cleaned == "localhost":
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def has_proxy_headers(headers: Mapping[str, str]) -> bool:
    """Return True if any reverse-proxy forwarding or Tailscale identity header is present."""
    for key, value in headers.items():
        if key.lower() in PROXY_FORWARDING_HEADERS and str(value).strip():
            return True
    return False


def _has_valid_desktop_ipc_proof(headers: Mapping[str, str]) -> bool:
    ipc_header_lower = get_brand().ipc_header.lower()
    for key, value in headers.items():
        if key.lower() == ipc_header_lower and ipc_state.verify_ipc_token(value):
            return True
    desktop_cookie = parse_cookie_header(headers, desktop_cookie_name())
    if desktop_cookie and ipc_state.verify_desktop_cookie(desktop_cookie):
        return True
    return False


def is_localhost_bypass_allowed(client_host: str | None, headers: Mapping[str, str]) -> bool:
    """
    Allow localhost bypass ONLY when ALL conditions hold:
    1. OPENSOLEN_AUTH_LOCALHOST_BYPASS is enabled
    2. Direct client socket IP is loopback (127.0.0.1 / ::1)
    3. ZERO reverse-proxy / Tailscale headers are present
    4. When ephemeral IPC mode is active: MUST ALSO present a valid X-OpenSolen-IPC-Token
       header or exchanged HttpOnly desktop cookie.
    """
    if not settings.opensolen_auth_localhost_bypass:
        return False
    if not _is_loopback_host(client_host):
        return False
    if has_proxy_headers(headers):
        return False
    if ipc_state.is_ipc_mode_active():
        return _has_valid_desktop_ipc_proof(headers)
    return True


def is_https_request(scheme: str | None, headers: Mapping[str, str]) -> bool:
    """Determine if the client connection is HTTPS (directly or via X-Forwarded-Proto)."""
    if (scheme or "").lower() == "https":
        return True
    for key, value in headers.items():
        if key.lower() == "x-forwarded-proto":
            first_proto = str(value).split(",")[0].strip().lower()
            if first_proto == "https":
                return True
    return False


def session_cookie_name_for_request(scheme: str | None, headers: Mapping[str, str]) -> str:
    return HTTPS_SESSION_COOKIE_NAME if is_https_request(scheme, headers) else SESSION_COOKIE_NAME


def extract_bearer_token(headers: Mapping[str, str]) -> str | None:
    """Extract token from Authorization: Bearer <token> header if present."""
    for key, value in headers.items():
        if key.lower() == "authorization":
            raw = str(value).strip()
            if raw.lower().startswith("bearer "):
                token = raw[7:].strip()
                return token or None
    return None


def parse_cookie_header(headers: Mapping[str, str], cookie_name: str) -> str | None:
    """Parse a single cookie value from a Cookie header mapping."""
    for key, value in headers.items():
        if key.lower() == "cookie":
            for part in str(value).split(";"):
                if "=" not in part:
                    continue
                name, val = part.split("=", 1)
                if name.strip() == cookie_name:
                    return val.strip().strip('"')
    return None


def _extract_remote_session_cookie(headers: Mapping[str, str]) -> str | None:
    return (
        parse_cookie_header(headers, HTTPS_SESSION_COOKIE_NAME)
        or parse_cookie_header(headers, SESSION_COOKIE_NAME)
    )


def check_request_auth(
    client_host: str | None,
    headers: Mapping[str, str],
) -> tuple[bool, bool, bool]:
    """
    Evaluate authentication state for a request.
    Returns (auth_enabled, authenticated, localhost_bypass).
    """
    if not is_auth_enabled():
        return (False, True, False)

    # 1. Valid Bearer header (when remote auth is configured)
    if is_remote_auth_configured():
        bearer = extract_bearer_token(headers)
        if bearer and verify_access_token(bearer):
            return (True, True, False)

        # 2. Valid signed remote session cookie (__Host-opensolen_session or opensolen_session)
        cookie_val = _extract_remote_session_cookie(headers)
        if cookie_val and verify_session_cookie_value(cookie_val):
            return (True, True, False)

    # 3. Direct loopback bypass (strictly disabled behind proxies; requires IPC token/cookie in IPC mode)
    if is_localhost_bypass_allowed(client_host, headers):
        return (True, True, True)

    return (True, False, False)


# ---------------------------------------------------------------------------
# Progressive Exponential Backoff Login Rate Limiter (ZERO 127.0.0.1 exemption)
# ---------------------------------------------------------------------------


def get_rate_limit_client_key(client_host: str | None, headers: Mapping[str, str]) -> str:
    """Return peer-IP key for login rate limiting.

    Security rule: NEVER trust X-Forwarded-For on direct LAN or loopback sockets
    (prevents spoofing X-Forwarded-For to bypass brute-force lockout).
    Only consult X-Forwarded-For when OPENSOLEN_TRUST_PROXY_HEADERS=true on a loopback
    proxy socket, or for Starlette TestClient's synthetic 'testclient' host.
    """
    raw_host = (client_host or "").strip()
    trust_xff = False
    if raw_host == "testclient":
        trust_xff = True
    elif getattr(settings, "opensolen_trust_proxy_headers", False) and _is_loopback_host(raw_host):
        trust_xff = True

    if trust_xff:
        for key, value in headers.items():
            if key.lower() == "x-forwarded-for":
                first_ip = str(value).split(",")[0].strip()
                if first_ip:
                    return first_ip

    return raw_host or "unknown"


class LoginRateLimiter:
    """Thread-safe progressive exponential backoff brute-force throttle.

    - Zero loopback (`127.0.0.1` / `::1`) exemption.
    - After `max_failures` (5) failures: locks out for 60s -> 120s -> 300s -> 900s.
    - Enforces a global failure cap across all clients to blunt distributed attacks.
    """

    def __init__(
        self,
        max_failures: int = LOGIN_MAX_FAILURES,
        window_seconds: int = LOGIN_WINDOW_SECONDS,
        lockout_schedule: tuple[int, ...] = LOCKOUT_SCHEDULE_SECONDS,
        global_max_failures: int = GLOBAL_LOGIN_MAX_FAILURES,
        global_window_seconds: int = GLOBAL_LOGIN_WINDOW_SECONDS,
        global_lockout_seconds: int = GLOBAL_LOCKOUT_SECONDS,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.lockout_schedule = lockout_schedule
        self.global_max_failures = global_max_failures
        self.global_window_seconds = global_window_seconds
        self.global_lockout_seconds = global_lockout_seconds
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lockout_until: dict[str, float] = {}
        self._lockout_level: dict[str, int] = defaultdict(int)
        self._global_failures: deque[float] = deque()
        self._global_lockout_until: float = 0.0

    def _prune(self, bucket: deque[float], now: float, window: int) -> None:
        cutoff = now - window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def check_blocked(self, client_key: str) -> tuple[bool, int]:
        """Return (is_blocked, retry_after_seconds)."""
        now = time.monotonic()
        with self._lock:
            if self._global_lockout_until > now:
                return (True, max(1, int(self._global_lockout_until - now) + 1))

            until = self._lockout_until.get(client_key, 0.0)
            if until > now:
                return (True, max(1, int(until - now) + 1))

            bucket = self._failures.get(client_key)
            if bucket:
                self._prune(bucket, now, self.window_seconds)
            return (False, 0)

    def record_failure(self, client_key: str) -> int:
        """Record a failed login attempt and return lockout duration if newly triggered (0 otherwise)."""
        now = time.monotonic()
        with self._lock:
            self._prune(self._global_failures, now, self.global_window_seconds)
            self._global_failures.append(now)
            if len(self._global_failures) >= self.global_max_failures:
                self._global_lockout_until = max(
                    self._global_lockout_until, now + self.global_lockout_seconds
                )

            bucket = self._failures[client_key]
            self._prune(bucket, now, self.window_seconds)
            bucket.append(now)

            if len(bucket) >= self.max_failures:
                level = self._lockout_level[client_key]
                duration = self.lockout_schedule[min(level, len(self.lockout_schedule) - 1)]
                self._lockout_until[client_key] = now + duration
                self._lockout_level[client_key] = level + 1
                bucket.clear()
                return duration
            return 0

    def clear_client(self, client_key: str) -> None:
        with self._lock:
            self._failures.pop(client_key, None)
            self._lockout_until.pop(client_key, None)
            self._lockout_level.pop(client_key, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._lockout_until.clear()
            self._lockout_level.clear()
            self._global_failures.clear()
            self._global_lockout_until = 0.0


login_rate_limiter = LoginRateLimiter()
