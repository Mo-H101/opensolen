"""
Offline security CI suite for Milestone 2.2 (SPEC_04):
- Windows DPAPI + AES-256-GCM `secrets.vault` round-trip, NTFS DACL, AAD tamper detection,
  key_epoch rotation & cross-blob replay rejection
- Guided `.env` import (strictly using tmp_path fixtures — NEVER real backend/.env)
- Central `SecretRedactor` (raw, URL-encoded, Base64-encoded vault secrets + regex patterns)
  wired into Python logging and SSE error serialization
- Allowlist-only MCP stdio subprocess environment isolation
"""

from __future__ import annotations

import base64
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import quote

from fastapi.testclient import TestClient
import pytest

from app.api.chat import _sse
from app.core.ipc import ipc_state
from app.core.redaction import (
    SecretRedactor,
    SecretRedactingLogFilter,
    install_log_redaction,
    secret_redactor,
)
from app.core.vault import (
    PosixFallbackKeyProtector,
    SecretsVault,
    VaultTamperError,
    WindowsDPAPIKeyProtector,
    ensure_core_vault_secrets,
    import_secrets_from_env,
)
from app.main import app
from app.services.mcp.manager import _build_stdio_env, _build_stdio_server_params


# ---------------------------------------------------------------------------
# 1. Windows DPAPI + AES-256-GCM Vault Round-Trip, DACL & AAD Tamper
# ---------------------------------------------------------------------------


def test_vault_roundtrip_and_windows_dpapi_and_dacl(tmp_path: Path):
    vault_file = tmp_path / "secrets.vault"
    vault = SecretsVault(vault_path=vault_file, auto_register_redactor=False)

    if sys.platform == "win32":
        assert vault.protector_name == "windows_dpapi"
        assert isinstance(vault._protector, WindowsDPAPIKeyProtector)
    else:
        assert vault.protector_name == "posix_ci_fallback"

    epoch = vault.save(
        {
            "GROQ_API_KEY": "gsk_super_secret_test_value_1234567890",
            "CUSTOM_TOKEN": "tok-alpha/beta+gamma=99",
        }
    )
    assert epoch == 1
    assert vault_file.is_file()

    # Raw file on disk MUST NOT contain plaintext secrets
    raw_text = vault_file.read_text(encoding="utf-8")
    assert "gsk_super_secret_test_value_1234567890" not in raw_text
    assert "tok-alpha/beta+gamma=99" not in raw_text

    # Fresh instance decrypts cleanly via Win32 DPAPI CryptUnprotectData (on Windows)
    vault_reader = SecretsVault(vault_path=vault_file, auto_register_redactor=False)
    loaded = vault_reader.load()
    assert loaded["GROQ_API_KEY"] == "gsk_super_secret_test_value_1234567890"
    assert loaded["CUSTOM_TOKEN"] == "tok-alpha/beta+gamma=99"

    # Verify Windows NTFS DACL application (user-only, no Everyone / BUILTIN\Users)
    if sys.platform == "win32":
        from app.core.vault import _get_current_windows_user_sid, apply_user_only_dacl

        sid = _get_current_windows_user_sid()
        assert sid and sid.startswith("S-1-5-")
        assert apply_user_only_dacl(vault_file) is True

        proc = subprocess.run(
            ["icacls", str(vault_file)],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
        assert proc.returncode == 0
        assert "Everyone:" not in proc.stdout
        assert "BUILTIN\\Users:" not in proc.stdout


@pytest.mark.parametrize("tamper_field", ["ciphertext", "nonce", "magic", "version", "key_epoch", "wrapped_dek"])
def test_vault_aad_and_ciphertext_tamper_rejected(tmp_path: Path, tamper_field: str):
    vault_file = tmp_path / "secrets.vault"
    vault = SecretsVault(vault_path=vault_file, auto_register_redactor=False)
    vault.save({"API_KEY": "secret-val-abc12345"})

    envelope = json.loads(vault_file.read_text(encoding="utf-8"))

    if tamper_field == "ciphertext":
        raw = bytearray(base64.b64decode(envelope["ciphertext"]))
        raw[-1] ^= 0xFF
        envelope["ciphertext"] = base64.b64encode(bytes(raw)).decode("ascii")
    elif tamper_field == "nonce":
        raw = bytearray(base64.b64decode(envelope["nonce"]))
        raw[0] ^= 0x01
        envelope["nonce"] = base64.b64encode(bytes(raw)).decode("ascii")
    elif tamper_field == "magic":
        envelope["magic"] = "EVIL_VAULT"
    elif tamper_field == "version":
        envelope["version"] = 2
    elif tamper_field == "key_epoch":
        envelope["key_epoch"] = envelope["key_epoch"] + 1
    elif tamper_field == "wrapped_dek":
        # Swap wrapped_dek from a second legitimate vault (cross-blob swap)
        other_file = tmp_path / "other.vault"
        other_vault = SecretsVault(vault_path=other_file, auto_register_redactor=False)
        other_vault.save({"OTHER": "other-secret"})
        other_env = json.loads(other_file.read_text(encoding="utf-8"))
        envelope["wrapped_dek"] = other_env["wrapped_dek"]

    vault_file.write_text(json.dumps(envelope), encoding="utf-8")

    fresh = SecretsVault(vault_path=vault_file, auto_register_redactor=False)
    with pytest.raises(VaultTamperError):
        fresh.load()


def test_vault_key_rotation_invalidates_cross_blob_replay(tmp_path: Path):
    vault_file = tmp_path / "secrets.vault"
    vault = SecretsVault(vault_path=vault_file, auto_register_redactor=False)
    e1 = vault.save({"PRIMARY_SECRET": "value-epoch-1"})
    assert e1 == 1
    epoch1_blob = vault_file.read_bytes()
    epoch1_env = json.loads(epoch1_blob.decode("utf-8"))

    e2 = vault.rotate_key_epoch()
    assert e2 == 2
    epoch2_env = json.loads(vault_file.read_text(encoding="utf-8"))
    assert epoch2_env["key_epoch"] == 2
    assert epoch2_env["wrapped_dek"] != epoch1_env["wrapped_dek"]
    assert vault.load()["PRIMARY_SECRET"] == "value-epoch-1"

    # Replaying older epoch-1 blob onto the rotated vault MUST raise VaultTamperError
    vault_file.write_bytes(epoch1_blob)
    with pytest.raises(VaultTamperError):
        vault.load()


def test_posix_fallback_protector_roundtrip_and_tamper(tmp_path: Path):
    """Ensure the Linux CI fallback protector also enforces full AES-256-GCM + AAD semantics."""
    protector = PosixFallbackKeyProtector(master_secret=b"unit-test-master-secret-32-bytes!")
    vault_file = tmp_path / "ci.vault"
    vault = SecretsVault(vault_path=vault_file, protector=protector, auto_register_redactor=False)
    vault.save({"TEST_KEY": "ci-secret-value"})
    assert vault.load()["TEST_KEY"] == "ci-secret-value"

    # Flip byte in wrapped_dek -> VaultTamperError
    env = json.loads(vault_file.read_text(encoding="utf-8"))
    raw = bytearray(base64.b64decode(env["wrapped_dek"]))
    raw[-1] ^= 0x55
    env["wrapped_dek"] = base64.b64encode(bytes(raw)).decode("ascii")
    vault_file.write_text(json.dumps(env), encoding="utf-8")
    with pytest.raises(VaultTamperError):
        vault.load()


def test_ensure_core_vault_secrets(tmp_path: Path):
    vault = SecretsVault(vault_path=tmp_path / "secrets.vault", auto_register_redactor=False)
    core = ensure_core_vault_secrets(vault)
    assert len(core["remote_session_hmac_key"]) == 64
    assert len(core["ENCRYPTION_KEY"]) == 64

    # Calling again is idempotent and returns the same persisted keys
    core2 = ensure_core_vault_secrets(vault)
    assert core2 == core


# ---------------------------------------------------------------------------
# 2. Guided `.env` Import (tmp_path ONLY, zero `.env.bak`)
# ---------------------------------------------------------------------------


def test_guided_env_import_verifies_roundtrip_scrubs_env_and_no_bak(tmp_path: Path):
    fake_env = tmp_path / ".env"
    fake_env.write_text(
        "\n".join(
            [
                "OPENSOLEN_HOST=127.0.0.1",
                "OPENSOLEN_PORT=8080",
                "FREELLMAPI_API_KEY=flm_secret_router_key_987654321",
                "GROQ_API_KEY=gsk_imported_groq_key_abcdefghij1234",
                'OPENSOLEN_ACCESS_TOKEN="my-remote-passphrase-token"',
                "EMPTY_API_KEY=",
                "# comment line preserved",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    vault = SecretsVault(vault_path=tmp_path / "secrets.vault", auto_register_redactor=False)

    result = import_secrets_from_env(fake_env, vault=vault)
    assert result["scrubbed_env"] is True
    assert sorted(result["imported_keys"]) == [
        "FREELLMAPI_API_KEY",
        "GROQ_API_KEY",
        "OPENSOLEN_ACCESS_TOKEN",
    ]
    assert "EMPTY_API_KEY" in result["skipped_keys"]

    # Round-trip decryption verified
    loaded = vault.load()
    assert loaded["FREELLMAPI_API_KEY"] == "flm_secret_router_key_987654321"
    assert loaded["GROQ_API_KEY"] == "gsk_imported_groq_key_abcdefghij1234"
    assert loaded["OPENSOLEN_ACCESS_TOKEN"] == "my-remote-passphrase-token"

    # Source `.env` scrubbed of secret values while non-secret settings remain
    scrubbed_text = fake_env.read_text(encoding="utf-8")
    assert "flm_secret_router_key_987654321" not in scrubbed_text
    assert "gsk_imported_groq_key_abcdefghij1234" not in scrubbed_text
    assert "my-remote-passphrase-token" not in scrubbed_text
    assert "OPENSOLEN_HOST=127.0.0.1" in scrubbed_text
    assert "OPENSOLEN_PORT=8080" in scrubbed_text
    assert "# comment line preserved" in scrubbed_text

    # Zero `.env.bak` file left behind
    assert not (tmp_path / ".env.bak").exists()
    assert not any(p.name.endswith(".bak") for p in tmp_path.iterdir())


# ---------------------------------------------------------------------------
# 3. Central SecretRedactor (Raw, URL-encoded, Base64, Regex, Logs, SSE)
# ---------------------------------------------------------------------------


def test_secret_redactor_scrubs_raw_url_base64_and_regex_patterns():
    redactor = SecretRedactor()
    vault_secret = "my/secret+vault?token=xyz987654"
    redactor.register(vault_secret)

    url_variant = quote(vault_secret, safe="")
    b64_variant = base64.b64encode(vault_secret.encode("utf-8")).decode("ascii")

    sample = (
        f"raw={vault_secret} "
        f"url={url_variant} "
        f"b64={b64_variant} "
        "groq=gsk_1234567890abcdef "
        "google=AIzaSyDummyKeyValue1234567890abcdef "
        "openai=sk-proj1234567890abcdef123456 "
        "hdr=Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    )
    scrubbed = redactor.redact(sample)

    assert vault_secret not in scrubbed
    assert url_variant not in scrubbed
    assert b64_variant not in scrubbed
    assert "gsk_1234567890abcdef" not in scrubbed
    assert "AIzaSyDummyKeyValue1234567890abcdef" not in scrubbed
    assert "sk-proj1234567890abcdef123456" not in scrubbed
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in scrubbed


def test_secret_redactor_logging_filter_and_sse_error_scrubbing(caplog):
    secret_val = "opensolen_vault_live_secret_88442211"
    secret_redactor.register(secret_val)
    try:
        test_logger = logging.getLogger("opensolen.test.redaction_check")
        test_logger.setLevel(logging.INFO)
        install_log_redaction(secret_redactor, logger_instance=test_logger)

        captured_records: list[str] = []

        class _MemHandler(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                captured_records.append(self.format(record))

        handler = _MemHandler()
        handler.addFilter(SecretRedactingLogFilter(secret_redactor))
        test_logger.addHandler(handler)
        try:
            url_v = quote(secret_val, safe="")
            b64_v = base64.b64encode(secret_val.encode("utf-8")).decode("ascii")
            test_logger.error("Leaked raw=%s url=%s b64=%s key=gsk_abcdef1234567890", secret_val, url_v, b64_v)
        finally:
            test_logger.removeHandler(handler)

        assert captured_records
        logged = captured_records[0]
        assert secret_val not in logged
        assert url_v not in logged
        assert b64_v not in logged
        assert "gsk_abcdef1234567890" not in logged

        # SSE error payload serialization scrubs registered secret & regexes
        sse_frame = _sse(
            "error",
            {
                "error": f"Upstream failed with {secret_val} and Bearer super_secret_bearer_token_999",
            },
        )
        assert secret_val not in sse_frame
        assert "super_secret_bearer_token_999" not in sse_frame
    finally:
        secret_redactor.unregister(secret_val)


# ---------------------------------------------------------------------------
# 4. Allowlist-Only MCP Subprocess Environment Isolation
# ---------------------------------------------------------------------------


def test_mcp_stdio_env_allowlist_strips_unrelated_secrets_and_ipc_tokens(monkeypatch):
    # Inject unrelated provider keys & internal IPC/router tokens into host env
    monkeypatch.setenv("GROQ_API_KEY", "gsk_must_not_leak_to_mcp_123456")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must_not_leak_to_mcp_1234567890")
    monkeypatch.setenv("FREELLMAPI_API_KEY", "flm_must_not_leak_123456")
    monkeypatch.setenv("IPC_TOKEN", "ephemeral-ipc-secret-999")
    monkeypatch.setenv("ROUTER_TOKEN", "ephemeral-router-secret-999")
    monkeypatch.setenv("OPENSOLEN_IPC_TOKEN", "ephemeral-opensolen-ipc-999")
    monkeypatch.setenv("OPENSOLEN_ROUTER_TOKEN", "ephemeral-opensolen-router-999")
    monkeypatch.setenv("OPENSOLEN_ACCESS_TOKEN", "remote-passphrase-999")
    monkeypatch.setenv("GITHUB_PERSONAL_ACCESS_TOKEN", "ghp_allowed_github_token_123456789012")
    monkeypatch.setenv("NODE_ENV", "production")

    # Even if a misconfigured server lists IPC_TOKEN or ROUTER_TOKEN in env_passthrough, they are blocked
    child_env = _build_stdio_env(
        env_passthrough=["GITHUB_PERSONAL_ACCESS_TOKEN", "IPC_TOKEN", "ROUTER_TOKEN", "OPENSOLEN_IPC_TOKEN"],
        server_env={"CUSTOM_SERVER_FLAG": "1", "FREELLMAPI_API_KEY": "should-be-blocked"},
    )

    # Allowed server-specific entries & base allowlist are present
    assert child_env.get("GITHUB_PERSONAL_ACCESS_TOKEN") == "ghp_allowed_github_token_123456789012"
    assert child_env.get("CUSTOM_SERVER_FLAG") == "1"
    assert child_env.get("PYTHONUTF8") == "1"
    assert child_env.get("NODE_ENV") == "production"

    # Unrelated provider keys & internal tokens are strictly stripped
    for forbidden in (
        "GROQ_API_KEY",
        "OPENAI_API_KEY",
        "FREELLMAPI_API_KEY",
        "IPC_TOKEN",
        "ROUTER_TOKEN",
        "OPENSOLEN_IPC_TOKEN",
        "OPENSOLEN_ROUTER_TOKEN",
        "OPENSOLEN_ACCESS_TOKEN",
    ):
        assert forbidden not in child_env

    # Verify _build_stdio_server_params wires the allowlist cleanly
    params = _build_stdio_server_params(
        {
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-filesystem", "."],
            "env_passthrough": ["GITHUB_PERSONAL_ACCESS_TOKEN"],
        },
        server_id="test_fs",
    )
    assert params.env is not None
    assert "GROQ_API_KEY" not in params.env
    assert "IPC_TOKEN" not in params.env
    assert params.env.get("GITHUB_PERSONAL_ACCESS_TOKEN") == "ghp_allowed_github_token_123456789012"


# ---------------------------------------------------------------------------
# 5. Authenticated Security Vault API Endpoints
# ---------------------------------------------------------------------------


def test_security_vault_api_endpoints(tmp_path: Path, monkeypatch):
    vault_file = tmp_path / "secrets.vault"
    test_vault = SecretsVault(vault_path=vault_file, auto_register_redactor=False)
    monkeypatch.setattr("app.api.security.get_vault", lambda: test_vault)

    fake_env = tmp_path / ".env"
    fake_env.write_text("GROQ_API_KEY=gsk_api_endpoint_test_12345678\nOPENSOLEN_PORT=8080\n", encoding="utf-8")

    # Ensure auth gate is enforced when IPC mode is active
    ipc_state.configure(ipc_token="test-ipc-token-m22-security-123456")
    try:
        client = TestClient(app, client=("127.0.0.1", 50000))
        unauth = client.get("/api/security/vault/status")
        assert unauth.status_code == 401

        headers = {"X-OpenSolen-IPC-Token": "test-ipc-token-m22-security-123456"}
        status_resp = client.get("/api/security/vault/status", headers=headers)
        assert status_resp.status_code == 200
        assert status_resp.json()["exists"] is False

        imp_resp = client.post(
            "/api/security/vault/import-env",
            json={"env_path": str(fake_env)},
            headers=headers,
        )
        assert imp_resp.status_code == 200
        imp_data = imp_resp.json()
        assert imp_data["imported_keys"] == ["GROQ_API_KEY"]
        assert imp_data["scrubbed_env"] is True
        assert "gsk_api_endpoint_test_12345678" not in json.dumps(imp_data)

        rot_resp = client.post("/api/security/vault/rotate", headers=headers)
        assert rot_resp.status_code == 200
        assert rot_resp.json()["key_epoch"] == 2
        assert "gsk_api_endpoint_test_12345678" not in rot_resp.text
    finally:
        ipc_state.reset()
