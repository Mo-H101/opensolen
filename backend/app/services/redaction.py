"""
Compatibility facade for the central SecretRedactor (`app.core.redaction`).

Preserves all existing `redact_text`, `redact_provider_error`, `redact_dict`,
and `SENSITIVE_KEYS` imports while delegating to the dynamic vault- and
IPC-aware `secret_redactor`.
"""

from __future__ import annotations

from app.core.redaction import (
    REDACTED_PLACEHOLDER as _REDACTED,
    SENSITIVE_KEYS,
    SecretRedactor,
    SecretRedactingLogFilter,
    install_log_redaction,
    secret_redactor,
)


def redact_text(text: str) -> str:
    """Mask every registered dynamic secret variant and known secret shape in *text*."""
    return secret_redactor.redact(text)


def redact_provider_error(
    api_key: str | None,
    status_code: int,
    body: str,
) -> str:
    """Build a bounded, redacted message from an untrusted upstream body."""
    return secret_redactor.redact_provider_error(api_key, status_code, body)


def redact_dict(value):
    """Deep-scrub a value: mask sensitive key names and scrub all strings."""
    return secret_redactor.redact_obj(value)


__all__ = [
    "SENSITIVE_KEYS",
    "SecretRedactor",
    "SecretRedactingLogFilter",
    "install_log_redaction",
    "redact_dict",
    "redact_provider_error",
    "redact_text",
    "secret_redactor",
    "_REDACTED",
]
