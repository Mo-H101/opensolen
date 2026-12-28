"""
Ephemeral Loopback IPC, Health HMAC Proof, Desktop Media Cookie, and
Windows SO_EXCLUSIVEADDRUSE direct port binding for OpenSolen v2.0 (Milestone 2.1).

Security invariants:
- Ephemeral `ipc_token` and `router_token` are ingested ONLY via stdin JSON
  (`--ipc-stdin` / `OPENSOLEN_IPC_STDIN=1`), NEVER via CLI arguments.
- Tokens live strictly in process-private memory and are NEVER logged or
  returned by `/api/health` or config dumps.
- On Windows, sockets are bound with `SO_EXCLUSIVEADDRUSE = 1` (never
  `SO_REUSEADDR`), eliminating probe-close-bind TOCTOU races.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import sys
import threading
import time
from typing import Any, TextIO

from app.brand import get_brand

DEFAULT_DESKTOP_COOKIE_TTL_SECONDS = 900  # 15 minutes
FALLBACK_PORTS: tuple[int, ...] = (18080, 28080, 0)


def desktop_cookie_name() -> str:
    return f"{get_brand().slug}_desktop_media"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


class EphemeralIPCState:
    """Process-private storage for ephemeral per-launch IPC and router tokens."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ipc_token: str | None = None
        self._router_token: str | None = None
        self._router_admin_email: str | None = None
        self._router_admin_password: str | None = None
        self._router_base_url: str | None = None
        self._bound_port: int | None = None
        self._bound_host: str | None = None
        self._desktop_cookie_key: bytes = secrets.token_bytes(32)

    def configure(
        self,
        *,
        ipc_token: str | None = None,
        router_token: str | None = None,
        router_admin_email: str | None = None,
        router_admin_password: str | None = None,
        router_base_url: str | None = None,
        bound_port: int | None = None,
        bound_host: str | None = None,
    ) -> None:
        from app.core.redaction import secret_redactor

        with self._lock:
            self._ipc_token = ipc_token.strip() if isinstance(ipc_token, str) and ipc_token.strip() else None
            self._router_token = (
                router_token.strip() if isinstance(router_token, str) and router_token.strip() else None
            )
            self._router_admin_email = (
                router_admin_email.strip() if isinstance(router_admin_email, str) and router_admin_email.strip() else None
            )
            self._router_admin_password = (
                router_admin_password.strip() if isinstance(router_admin_password, str) and router_admin_password.strip() else None
            )
            self._router_base_url = (
                router_base_url.strip() if isinstance(router_base_url, str) and router_base_url.strip() else None
            )
            if bound_port is not None:
                self._bound_port = int(bound_port)
            if bound_host is not None:
                self._bound_host = str(bound_host).strip() or None
            # Rotate ephemeral cookie signing key whenever IPC state is (re)configured
            self._desktop_cookie_key = secrets.token_bytes(32)
            if self._ipc_token:
                secret_redactor.register(self._ipc_token)
            if self._router_token:
                secret_redactor.register(self._router_token)
            if self._router_admin_password:
                secret_redactor.register(self._router_admin_password)

    def set_bound_port(self, port: int | None) -> None:
        with self._lock:
            self._bound_port = int(port) if port is not None else None

    @property
    def bound_port(self) -> int | None:
        with self._lock:
            return self._bound_port

    def set_bound_host(self, host: str | None) -> None:
        with self._lock:
            self._bound_host = str(host).strip() if host and str(host).strip() else None

    @property
    def bound_host(self) -> str | None:
        with self._lock:
            return self._bound_host

    def is_ipc_mode_active(self) -> bool:
        with self._lock:
            return bool(self._ipc_token)

    def get_router_token(self) -> str | None:
        with self._lock:
            return self._router_token

    def get_router_admin_credentials(self) -> tuple[str | None, str | None]:
        with self._lock:
            return self._router_admin_email, self._router_admin_password

    def get_router_base_url(self) -> str | None:
        with self._lock:
            return self._router_base_url

    def verify_ipc_token(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        with self._lock:
            active = self._ipc_token
        if not active:
            return False
        return hmac.compare_digest(candidate.strip().encode("utf-8"), active.encode("utf-8"))

    def compute_health_proof(self, challenge: str, port: int | None = None) -> str | None:
        """Compute HMAC-SHA256(ipc_token, f'{challenge}:{effective_port}') as lowercase hex."""
        cleaned_challenge = (challenge or "").strip()
        if not cleaned_challenge:
            return None
        with self._lock:
            active = self._ipc_token
            effective_port = port if port is not None else self._bound_port
        if not active:
            return None
        if effective_port is None:
            from app.core.config import settings

            effective_port = int(settings.opensolen_port)
        msg = f"{cleaned_challenge}:{effective_port}".encode("utf-8")
        return hmac.new(active.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    def verify_health_proof(
        self,
        challenge: str,
        proof: str | None,
        port: int | None = None,
    ) -> bool:
        if not proof:
            return False
        expected = self.compute_health_proof(challenge, port=port)
        if not expected:
            return False
        return hmac.compare_digest(proof.strip().lower().encode("ascii"), expected.encode("ascii"))

    def mint_desktop_cookie(self, ttl_seconds: int = DEFAULT_DESKTOP_COOKIE_TTL_SECONDS) -> str:
        """Mint a short-lived signed desktop cookie for WebView2 media requests."""
        with self._lock:
            if not self._ipc_token:
                raise ValueError("Cannot mint desktop cookie when ephemeral IPC mode is inactive.")
            key = self._desktop_cookie_key

        ttl = max(60, int(ttl_seconds))
        payload = {
            "exp": int(time.time()) + ttl,
            "nonce": secrets.token_urlsafe(12),
            "kind": "desktop-media",
        }
        payload_b64 = _b64url_encode(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        sig = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return f"{payload_b64}.{_b64url_encode(sig)}"

    def verify_desktop_cookie(self, cookie_value: str | None) -> bool:
        if not cookie_value or "." not in cookie_value:
            return False
        with self._lock:
            if not self._ipc_token:
                return False
            key = self._desktop_cookie_key

        parts = cookie_value.split(".")
        if len(parts) != 2:
            return False
        payload_b64, sig_b64 = parts
        if not payload_b64 or not sig_b64:
            return False

        expected_sig = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).digest()
        expected_sig_b64 = _b64url_encode(expected_sig)
        if not hmac.compare_digest(sig_b64.encode("ascii"), expected_sig_b64.encode("ascii")):
            return False

        try:
            payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        except Exception:
            return False

        if not isinstance(payload, dict) or payload.get("kind") != "desktop-media":
            return False
        exp = payload.get("exp")
        return isinstance(exp, (int, float)) and exp > time.time()

    def reset(self) -> None:
        with self._lock:
            self._ipc_token = None
            self._router_token = None
            self._router_admin_email = None
            self._router_admin_password = None
            self._router_base_url = None
            self._bound_port = None
            self._desktop_cookie_key = secrets.token_bytes(32)


ipc_state = EphemeralIPCState()


def ingest_ipc_from_stdin(stream: TextIO | None = None) -> dict[str, Any]:
    """Read a single JSON line from stdin containing `ipc_token` and optional `router_token`.

    Stores tokens in process-private `ipc_state` and returns non-secret metadata only.
    """
    src = stream if stream is not None else sys.stdin
    line = src.readline()
    if not line or not line.strip():
        raise ValueError("Expected JSON IPC payload on stdin, but stdin was empty.")

    try:
        data = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid JSON IPC payload on stdin.") from exc

    if not isinstance(data, dict):
        raise ValueError("IPC stdin payload must be a JSON object.")

    ipc_token = data.get("ipc_token")
    router_token = data.get("router_token")
    router_admin_email = data.get("router_admin_email")
    router_admin_password = data.get("router_admin_password")
    router_base_url = data.get("router_base_url")
    if not isinstance(ipc_token, str) or not ipc_token.strip():
        raise ValueError("IPC stdin payload missing non-empty 'ipc_token'.")
    if router_token is not None and not isinstance(router_token, str):
        raise ValueError("IPC stdin payload 'router_token' must be a string when provided.")
    if router_admin_email is not None and not isinstance(router_admin_email, str):
        raise ValueError("IPC stdin payload 'router_admin_email' must be a string when provided.")
    if router_admin_password is not None and not isinstance(router_admin_password, str):
        raise ValueError("IPC stdin payload 'router_admin_password' must be a string when provided.")
    if router_base_url is not None and not isinstance(router_base_url, str):
        raise ValueError("IPC stdin payload 'router_base_url' must be a string when provided.")

    ipc_state.configure(
        ipc_token=ipc_token,
        router_token=router_token,
        router_admin_email=router_admin_email,
        router_admin_password=router_admin_password,
        router_base_url=router_base_url,
    )
    if router_base_url and router_base_url.strip() and not os.environ.get("FREELLMAPI_BASE_URL"):
        os.environ["FREELLMAPI_BASE_URL"] = router_base_url.strip()
        try:
            from app.core.config import settings

            settings.freellmapi_base_url = router_base_url.strip()
        except Exception:
            pass
    result: dict[str, bool] = {
        "ipc_active": True,
        "router_token_present": bool(router_token and router_token.strip()),
    }
    if router_admin_password is not None:
        result["router_admin_present"] = bool(router_admin_password.strip())
    if router_base_url is not None:
        result["router_base_url_present"] = bool(router_base_url.strip())
    return result


def is_loopback_bind_host(host: str) -> bool:
    cleaned = (host or "").strip().lower().strip("[]")
    if cleaned == "localhost":
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def validate_bind_host_security(host: str) -> None:
    """Refuse non-loopback bind (0.0.0.0 / LAN IP) unless remote authentication is configured."""
    if is_loopback_bind_host(host):
        return
    from app.services.auth import is_remote_auth_configured

    if not is_remote_auth_configured():
        raise RuntimeError(
            f"Refusing to bind non-loopback host '{host}' without remote authentication configured. "
            "Set OPENSOLEN_ACCESS_PASSPHRASE_HASH (Argon2id) or OPENSOLEN_ACCESS_TOKEN first."
        )


def resolve_safe_bind_host(
    host: str,
    *,
    strict: bool = False,
    data_dir=None,
) -> tuple[str, bool]:
    """Resolve the effective bind host, checking env vars AND the DPAPI vault.

    - Loopback hosts are always returned unchanged.
    - Non-loopback hosts (e.g. ``0.0.0.0``) are permitted whenever ``is_remote_auth_configured()``
      finds an Argon2id passphrase hash or access token in env vars OR the Windows DPAPI vault.
    - When no remote auth exists:
      - If ``strict=True`` (CLI ``--strict-remote-auth`` or ``OPENSOLEN_STRICT_BIND=1``), raises
        ``RuntimeError`` via ``validate_bind_host_security(host)``.
      - Otherwise (unbrickable desktop safety fallback), logs a warning, atomically resets
        ``runtime-bind.json`` to ``127.0.0.1``, and returns ``("127.0.0.1", True)``.
    """
    cleaned = str(host or "127.0.0.1").strip() or "127.0.0.1"
    if is_loopback_bind_host(cleaned):
        return cleaned, False

    from app.services.auth import is_remote_auth_configured

    if is_remote_auth_configured():
        return cleaned, False

    if strict:
        validate_bind_host_security(cleaned)

    import logging

    logging.getLogger("opensolen.ipc").warning(
        "Non-loopback bind host '%s' requested without remote authentication configured "
        "in environment or DPAPI vault; safely downgrading bind host to 127.0.0.1 and "
        "resetting runtime-bind.json.",
        cleaned,
    )
    try:
        from app.services.settings_store import write_runtime_bind_host

        write_runtime_bind_host("127.0.0.1", data_dir=data_dir)
    except Exception:
        logging.getLogger("opensolen.ipc").debug(
            "Failed to rewrite runtime-bind.json during safe fallback.",
            exc_info=True,
        )
    return "127.0.0.1", True


def bind_exclusive_socket(
    host: str = "127.0.0.1",
    preferred_port: int = 8080,
    fallback_ports: tuple[int, ...] = FALLBACK_PORTS,
    *,
    backlog: int = 128,
) -> tuple[socket.socket, int]:
    """Bind a TCP listening socket directly without probe-close-bind TOCTOU.

    On Windows, enforces `SO_EXCLUSIVEADDRUSE = 1` and NEVER sets `SO_REUSEADDR`.
    Tries `preferred_port`, then deterministic fallbacks (`18080`, `28080`, `0`).
    """
    validate_bind_host_security(host)

    candidates: list[int] = []
    for port in (int(preferred_port), *fallback_ports):
        if port not in candidates:
            candidates.append(port)

    family = socket.AF_INET6 if ":" in host and not host.startswith("127.") else socket.AF_INET
    last_err: OSError | None = None

    for candidate_port in candidates:
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32" or hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                exclusive_opt = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
                if exclusive_opt is not None:
                    sock.setsockopt(socket.SOL_SOCKET, exclusive_opt, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

            sock.bind((host, candidate_port))
            sock.listen(backlog)
            sock.set_inheritable(False)
            bound_port = int(sock.getsockname()[1])
            ipc_state.set_bound_port(bound_port)
            return sock, bound_port
        except OSError as exc:
            last_err = exc
            try:
                sock.close()
            except OSError:
                pass

    raise OSError(f"Failed to bind socket on {host} across ports {candidates}: {last_err}")


def format_ready_line(port: int, pid: int | None = None) -> str:
    payload = {"port": int(port), "pid": int(pid if pid is not None else os.getpid())}
    return f"READY {json.dumps(payload, separators=(',', ':'))}\n"
