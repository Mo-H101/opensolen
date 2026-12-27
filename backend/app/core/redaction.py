"""
Central SecretRedactor for OpenSolen v2.0 (Milestone 2.2 / SPEC_04).

Dynamically tracks active secret values loaded from `secrets.vault` and
ephemeral runtime tokens (`ipc_token`, `router_token`) and scrubs:
- Raw secret strings
- URL-encoded variants (`urllib.parse.quote` and `quote_plus`)
- Base64-encoded variants (standard and URL-safe, padded and unpadded)
- Common provider/auth token patterns (`gsk_*`, `AIza*`, `sk-*`, `Bearer ...`,
  `nvapi-*`, `rl_*`, `ghp_*`/`github_pat_*`, `hf_*`, and Authorization headers)

Wires cleanly into Python `logging.Filter`, SSE error payload serialization,
and diagnostic/status summaries so secrets never leak to logs, SSE streams,
or diagnostic dumps.
"""

from __future__ import annotations

import base64
import logging
import re
import threading
from typing import Any, Iterable
from urllib.parse import quote, quote_plus

SENSITIVE_KEYS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "api-key",
    "secret",
    "token",
    "password",
    "passwd",
    "authorization",
    "x-relay-api-key",
    "x-api-key",
    "x-opensolen-ipc-token",
    "proxy",
    "credential",
    "encryption_key",
    "hmac_key",
    "passphrase",
)

_SK_KEY = re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}\b")
_NVAPI_KEY = re.compile(r"\bnvapi-[A-Za-z0-9_\-]{6,}\b")
_RL_KEY = re.compile(r"\brl_[A-Za-z0-9]{43}\b")
_GH_PAT = re.compile(
    r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"
)
_GOOGLE_KEY = re.compile(r"\bAIza[0-9A-Za-z_\-]{6,}\b")
_GROQ_KEY = re.compile(r"\bgsk_[A-Za-z0-9_\-]{6,}\b")
_HF_KEY = re.compile(r"\bhf_[A-Za-z0-9]{16,}\b")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=+\-]{3,}\b")
_AUTH_HEADER = re.compile(
    r"(?i)(['\"]?\b(?:authorization|x-relay-api-key|x-api-key|x-opensolen-ipc-token)\b['\"]?\s*[:=]\s*)"
    r"(?:\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\r\n,}\]\[]+)"
)
_WIN_USER_PROFILE_BACKSLASH = re.compile(r"(?i)[A-Za-z]:\\Users\\[^\\\s\"'<>|]+")
_WIN_USER_PROFILE_SLASH = re.compile(r"(?i)[A-Za-z]:/Users/[^/\s\"'<>|]+")

REDACTED_PLACEHOLDER = "<redacted>"
_MAX_PROVIDER_ERROR_BODY = 200
_MIN_DYNAMIC_SECRET_LEN = 6


def redact_user_paths(text: str) -> str:
    """Replace Windows user profile prefixes (`C:\\Users\\<name>`) with `%USERPROFILE%`."""
    if not isinstance(text, str) or not text:
        return text
    out = _WIN_USER_PROFILE_BACKSLASH.sub("%USERPROFILE%", text)
    out = _WIN_USER_PROFILE_SLASH.sub("%USERPROFILE%", out)
    return out


def redact_user_paths_obj(value: Any) -> Any:
    """Recursively scrub Windows user profile prefixes from strings in nested structures."""
    if isinstance(value, dict):
        return {k: redact_user_paths_obj(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_user_paths_obj(v) for v in value]
    if isinstance(value, tuple):
        return tuple(redact_user_paths_obj(v) for v in value)
    if isinstance(value, str):
        return redact_user_paths(value)
    return value


def _mask_auth_header(match: re.Match[str]) -> str:
    prefix = match.group(1)
    value = match.group(0)[len(prefix) :]
    if value[:1] in ("'", '"'):
        return prefix + f'"{REDACTED_PLACEHOLDER}"'
    return prefix + REDACTED_PLACEHOLDER


def _expand_secret_variants(secret: str) -> set[str]:
    """Expand a secret into raw, URL-encoded, and Base64-encoded variants."""
    variants: set[str] = {secret}

    url_enc = quote(secret, safe="")
    if url_enc and len(url_enc) >= _MIN_DYNAMIC_SECRET_LEN:
        variants.add(url_enc)

    url_plus = quote_plus(secret)
    if url_plus and len(url_plus) >= _MIN_DYNAMIC_SECRET_LEN:
        variants.add(url_plus)

    raw_bytes = secret.encode("utf-8")
    b64_std = base64.b64encode(raw_bytes).decode("ascii")
    if len(b64_std) >= _MIN_DYNAMIC_SECRET_LEN:
        variants.add(b64_std)
        b64_std_nopad = b64_std.rstrip("=")
        if len(b64_std_nopad) >= _MIN_DYNAMIC_SECRET_LEN:
            variants.add(b64_std_nopad)

    b64_url = base64.urlsafe_b64encode(raw_bytes).decode("ascii")
    if len(b64_url) >= _MIN_DYNAMIC_SECRET_LEN:
        variants.add(b64_url)
        b64_url_nopad = b64_url.rstrip("=")
        if len(b64_url_nopad) >= _MIN_DYNAMIC_SECRET_LEN:
            variants.add(b64_url_nopad)

    return variants


class SecretRedactor:
    """Thread-safe central redactor for vault secrets, IPC tokens, and known key patterns."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._secrets: set[str] = set()
        self._variants_sorted: tuple[str, ...] = ()

    def _rebuild_variants_locked(self) -> None:
        all_variants: set[str] = set()
        for secret in self._secrets:
            all_variants.update(_expand_secret_variants(secret))
        # Longest-first ordering ensures longer encodings/tokens are scrubbed before substrings
        self._variants_sorted = tuple(sorted(all_variants, key=len, reverse=True))

    def register(self, secret: str | None) -> None:
        if not isinstance(secret, str):
            return
        cleaned = secret.strip()
        if len(cleaned) < _MIN_DYNAMIC_SECRET_LEN:
            return
        with self._lock:
            if cleaned not in self._secrets:
                self._secrets.add(cleaned)
                self._rebuild_variants_locked()

    def register_many(self, values: Iterable[str | None]) -> None:
        changed = False
        with self._lock:
            for item in values:
                if not isinstance(item, str):
                    continue
                cleaned = item.strip()
                if len(cleaned) >= _MIN_DYNAMIC_SECRET_LEN and cleaned not in self._secrets:
                    self._secrets.add(cleaned)
                    changed = True
            if changed:
                self._rebuild_variants_locked()

    def unregister(self, secret: str | None) -> None:
        if not isinstance(secret, str):
            return
        cleaned = secret.strip()
        with self._lock:
            if cleaned in self._secrets:
                self._secrets.discard(cleaned)
                self._rebuild_variants_locked()

    def clear(self) -> None:
        with self._lock:
            self._secrets.clear()
            self._variants_sorted = ()

    def registered_count(self) -> int:
        with self._lock:
            return len(self._secrets)

    def redact(self, text: str) -> str:
        """Scrub all registered dynamic secret variants and known secret regexes from *text*."""
        if not isinstance(text, str) or not text:
            return text

        with self._lock:
            variants = self._variants_sorted

        result = text
        for variant in variants:
            if variant in result:
                result = result.replace(variant, REDACTED_PLACEHOLDER)

        result = _BEARER.sub(REDACTED_PLACEHOLDER, result)
        result = _SK_KEY.sub(REDACTED_PLACEHOLDER, result)
        result = _NVAPI_KEY.sub(REDACTED_PLACEHOLDER, result)
        result = _RL_KEY.sub(REDACTED_PLACEHOLDER, result)
        result = _GH_PAT.sub(REDACTED_PLACEHOLDER, result)
        result = _GOOGLE_KEY.sub(REDACTED_PLACEHOLDER, result)
        result = _GROQ_KEY.sub(REDACTED_PLACEHOLDER, result)
        result = _HF_KEY.sub(REDACTED_PLACEHOLDER, result)
        result = _AUTH_HEADER.sub(_mask_auth_header, result)
        return result

    @staticmethod
    def _is_sensitive_key(key: str) -> bool:
        normalized = key.lower()
        return any(marker in normalized for marker in SENSITIVE_KEYS)

    def redact_obj(self, value: Any) -> Any:
        """Deep-scrub dicts/lists/tuples/strings, masking sensitive key names and scrubbing text."""
        if isinstance(value, dict):
            return {
                key: (
                    REDACTED_PLACEHOLDER
                    if self._is_sensitive_key(str(key)) and isinstance(item, str) and item.strip()
                    else (
                        REDACTED_PLACEHOLDER
                        if self._is_sensitive_key(str(key)) and not isinstance(item, (dict, list, tuple, bool, int, float, type(None)))
                        else (
                            REDACTED_PLACEHOLDER
                            if self._is_sensitive_key(str(key)) and item is not None and not isinstance(item, (dict, list, tuple, bool))
                            else self.redact_obj(item)
                        )
                    )
                )
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self.redact_obj(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.redact_obj(item) for item in value)
        if isinstance(value, str):
            return self.redact(value)
        return value

    def redact_provider_error(
        self,
        api_key: str | None,
        status_code: int,
        body: str,
    ) -> str:
        """Build a bounded, redacted message from an untrusted upstream body."""
        if not body:
            return f"status {status_code}"

        text = body
        if api_key:
            for variant in sorted(_expand_secret_variants(api_key), key=len, reverse=True):
                if variant in text:
                    text = text.replace(variant, "[REDACTED]")

        text = self.redact(text)
        text = "".join(
            ch for ch in text if ch == "\n" or ch == "\t" or ch.isprintable()
        )
        if len(text) > _MAX_PROVIDER_ERROR_BODY:
            text = text[:_MAX_PROVIDER_ERROR_BODY].rstrip() + "..."
        return text

    def redact_sse_payload(self, event: str, data: dict[str, Any]) -> dict[str, Any]:
        """Scrub SSE payloads (especially error/status frames) before serialization."""
        if not isinstance(data, dict):
            return data
        if event == "error":
            return self.redact_obj(data)
        scrubbed: dict[str, Any] = {}
        for key, val in data.items():
            if isinstance(val, str):
                scrubbed[key] = self.redact(val)
            elif isinstance(val, (dict, list, tuple)):
                scrubbed[key] = self.redact_obj(val)
            else:
                scrubbed[key] = val
        return scrubbed


class SecretRedactingLogFilter(logging.Filter):
    """Logging filter that scrubs registered secrets and key patterns from log records."""

    def __init__(self, redactor: SecretRedactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor or secret_redactor

    def _scrub_arg(self, arg: Any) -> Any:
        if isinstance(arg, str):
            return self._redactor.redact(arg)
        if isinstance(arg, BaseException):
            return self._redactor.redact(str(arg))
        if isinstance(arg, dict):
            return self._redactor.redact_obj(arg)
        return arg

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str):
                record.msg = self._redactor.redact(record.msg)
            elif record.msg is not None:
                record.msg = self._redactor.redact(str(record.msg))

            if record.args:
                if isinstance(record.args, dict):
                    record.args = {k: self._scrub_arg(v) for k, v in record.args.items()}
                elif isinstance(record.args, tuple):
                    record.args = tuple(self._scrub_arg(a) for a in record.args)
                else:
                    record.args = self._scrub_arg(record.args)

            if record.exc_text:
                record.exc_text = self._redactor.redact(record.exc_text)
        except Exception:
            # Never break logging if a custom record object behaves unexpectedly
            pass
        return True


secret_redactor = SecretRedactor()
_installed_log_filter: SecretRedactingLogFilter | None = None
_install_lock = threading.Lock()


def install_log_redaction(
    redactor: SecretRedactor | None = None,
    *,
    logger_instance: logging.Logger | None = None,
) -> SecretRedactingLogFilter:
    """Install SecretRedactingLogFilter idempotently on the root (or specified) logger and handlers."""
    global _installed_log_filter
    target_logger = logger_instance if logger_instance is not None else logging.getLogger()

    with _install_lock:
        if redactor is None and logger_instance is None and _installed_log_filter is not None:
            log_filter = _installed_log_filter
        else:
            log_filter = SecretRedactingLogFilter(redactor or secret_redactor)
            if redactor is None and logger_instance is None:
                _installed_log_filter = log_filter

        if not any(isinstance(f, SecretRedactingLogFilter) and f._redactor is log_filter._redactor for f in target_logger.filters):
            target_logger.addFilter(log_filter)
        for handler in target_logger.handlers:
            if not any(isinstance(f, SecretRedactingLogFilter) and f._redactor is log_filter._redactor for f in handler.filters):
                handler.addFilter(log_filter)
        return log_filter
