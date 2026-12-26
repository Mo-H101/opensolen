"""
Tests for deterministic OpenSolen Vault -> Model Router (`freeapi.db`) key sync,
clean Model Router error formatting, and clean MCP missing-command formatting.
"""

from __future__ import annotations

import logging
from pathlib import Path
import secrets
import sqlite3

import pytest

from app.core.vault import PosixFallbackKeyProtector, SecretsVault
from app.services.llm.freellmapi_client import FreeLLMAPIClient
from app.services.llm.router_key_sync import (
    SYNC_LABEL_PREFIX,
    decrypt_router_api_key,
    get_router_active_platforms,
    sync_vault_keys_to_router,
)
from app.services.mcp.manager import _format_connection_error
from app.services.settings_store import SettingsStore


def _init_mock_freeapi_db(db_path: Path, enc_key_hex: str) -> None:
    """Create a real SQLite freeapi.db matching Model Router's api_keys schema + .router-encryption-key."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    (db_path.parent / ".router-encryption-key").write_text(enc_key_hex, encoding="utf-8")

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                label TEXT DEFAULT '',
                encrypted_key TEXT NOT NULL,
                iv TEXT NOT NULL,
                auth_tag TEXT NOT NULL,
                status TEXT DEFAULT 'unknown',
                enabled INTEGER DEFAULT 1
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def _make_test_vault(tmp_path: Path) -> SecretsVault:
    return SecretsVault(
        vault_path=tmp_path / "secrets.vault",
        protector=PosixFallbackKeyProtector(master_secret=b"router-sync-unit-test-master-key"),
    )


def test_sync_vault_keys_encrypts_and_writes_groq_google_openrouter_to_freeapi_db(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
):
    enc_key_hex = secrets.token_hex(32)
    enc_key_bytes = bytes.fromhex(enc_key_hex)
    db_path = tmp_path / "data" / "freeapi.db"
    _init_mock_freeapi_db(db_path, enc_key_hex)

    vault = _make_test_vault(tmp_path)
    groq_raw = "gsk_test_groq_sync_secret_11112222"
    google_raw = "AIzaSyTestGoogleStudioKey33334444"
    openrouter_raw = "sk-or-v1-testopenrouterkey55556666"

    vault.update_many(
        {
            "GROQ_API_KEY": groq_raw,
            "GOOGLE_API_KEY": google_raw,
            "OPENROUTER_API_KEY": openrouter_raw,
        }
    )

    with caplog.at_level(logging.DEBUG):
        res = sync_vault_keys_to_router(vault=vault, db_path=db_path)

    assert res["synced"] is True
    assert set(res["synced_platforms"]) == {"groq", "google", "openrouter"}
    assert res["removed_platforms"] == []

    # Verify raw key material and encryption key NEVER appear in logs
    log_blob = "\n".join(rec.getMessage() for rec in caplog.records)
    for secret in (groq_raw, google_raw, openrouter_raw, enc_key_hex):
        assert secret not in log_blob

    # Verify exact SQLite rows & Model Router AES-256-GCM format (16-byte IV, 16-byte auth_tag)
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT platform, label, encrypted_key, iv, auth_tag, status, enabled FROM api_keys ORDER BY platform"
        ).fetchall()
    finally:
        conn.close()

    assert len(rows) == 3
    by_platform = {r[0]: r for r in rows}

    expected = {
        "groq": groq_raw,
        "google": google_raw,
        "openrouter": openrouter_raw,
    }
    for platform, raw_secret in expected.items():
        plat, label, enc_hex, iv_hex, tag_hex, status, enabled = by_platform[platform]
        assert plat == platform
        assert label == f"{SYNC_LABEL_PREFIX}{platform}"
        assert status == "healthy"
        assert enabled == 1
        assert len(bytes.fromhex(iv_hex)) == 16
        assert len(bytes.fromhex(tag_hex)) == 16
        assert raw_secret not in enc_hex
        assert decrypt_router_api_key(enc_hex, iv_hex, tag_hex, enc_key_bytes) == raw_secret

    active = get_router_active_platforms(db_path=db_path)
    assert active == {"available": True, "platforms": ["google", "groq", "openrouter"]}


def test_sync_updates_and_removes_only_opensolen_managed_rows(tmp_path: Path):
    enc_key_hex = secrets.token_hex(32)
    enc_key_bytes = bytes.fromhex(enc_key_hex)
    db_path = tmp_path / "data" / "freeapi.db"
    _init_mock_freeapi_db(db_path, enc_key_hex)

    # Seed a manual operator key in freeapi.db that OpenSolen must NEVER delete
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            INSERT INTO api_keys (platform, label, encrypted_key, iv, auth_tag, status, enabled)
            VALUES ('groq', 'manual-operator-key', 'deadbeef', ?, ?, 'healthy', 1)
            """,
            ("00" * 16, "11" * 16),
        )
        conn.commit()
    finally:
        conn.close()

    vault = _make_test_vault(tmp_path)
    vault.set("GROQ_API_KEY", "gsk_first_version_12345678")
    sync_vault_keys_to_router(vault=vault, db_path=db_path)

    # Update Groq key in-place (no duplicate opensolen-vault:groq row)
    vault.set("GROQ_API_KEY", "gsk_second_version_87654321")
    res_update = sync_vault_keys_to_router(vault=vault, db_path=db_path)
    assert res_update["synced"] is True
    assert res_update["synced_platforms"] == ["groq"]

    conn = sqlite3.connect(str(db_path))
    try:
        managed = conn.execute(
            "SELECT encrypted_key, iv, auth_tag FROM api_keys WHERE platform = 'groq' AND label = 'opensolen-vault:groq'"
        ).fetchall()
        manual = conn.execute(
            "SELECT label FROM api_keys WHERE platform = 'groq' AND label = 'manual-operator-key'"
        ).fetchall()
    finally:
        conn.close()

    assert len(managed) == 1
    assert len(manual) == 1
    assert decrypt_router_api_key(*managed[0], enc_key_bytes) == "gsk_second_version_87654321"

    # Remove Groq key from vault -> deletes ONLY opensolen-vault:groq row
    vault.delete("GROQ_API_KEY")
    res_remove = sync_vault_keys_to_router(vault=vault, db_path=db_path)
    assert res_remove["synced"] is True
    assert res_remove["removed_platforms"] == ["groq"]

    conn = sqlite3.connect(str(db_path))
    try:
        remaining_labels = [
            r[0] for r in conn.execute("SELECT label FROM api_keys WHERE platform = 'groq'").fetchall()
        ]
    finally:
        conn.close()

    assert remaining_labels == ["manual-operator-key"]


@pytest.mark.asyncio
async def test_settings_store_patch_live_syncs_keys_to_router_without_restart(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    enc_key_hex = secrets.token_hex(32)
    enc_key_bytes = bytes.fromhex(enc_key_hex)
    db_path = tmp_path / "data" / "freeapi.db"
    _init_mock_freeapi_db(db_path, enc_key_hex)
    monkeypatch.setenv("FREEAPI_DB_PATH", str(db_path))

    vault = _make_test_vault(tmp_path)
    store = SettingsStore(settings_path=tmp_path / "settings.json", vault=vault)

    res = await store.patch_settings(
        {"secrets": {"groq_api_key": "gsk_settings_live_sync_99887766"}}
    )
    assert res["saved"] is True
    assert res["router_sync"]["synced"] is True
    assert "groq" in res["router_sync"]["synced_platforms"]
    # Live-synced free-router key does not require a service restart
    assert res["restart_required"] is False
    assert "groq" in res["settings"]["router_sync"]["platforms"]

    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(
            "SELECT encrypted_key, iv, auth_tag FROM api_keys WHERE platform = 'groq' AND label = 'opensolen-vault:groq'"
        ).fetchone()
    finally:
        conn.close()

    assert row is not None
    assert decrypt_router_api_key(*row, enc_key_bytes) == "gsk_settings_live_sync_99887766"


def test_freellmapi_client_formats_no_providers_configured_cleanly():
    client = FreeLLMAPIClient()
    raw_json = (
        '{"error":{"message":"No provider key is set up for any provider that has this model. '
        'Add keys from more providers in Keys.","type":"service_unavailable",'
        '"code":"no_providers_configured"},"execution_id":"exec_123"}'
    )
    formatted = client._safe_error(503, raw_json)
    assert "execution_id" not in formatted
    assert "no_providers_configured" not in formatted
    assert "Settings -> AI Models & Providers" in formatted


def test_mcp_format_connection_error_hides_raw_winerror2():
    win_err = FileNotFoundError(2, "The system cannot find the file specified")

    fs_msg = _format_connection_error(
        win_err, server_id="filesystem", transport_type="stdio", target="npx"
    )
    assert "[WinError 2]" not in fs_msg
    assert "Requires Node.js / npx" in fs_msg

    pw_msg = _format_connection_error(
        win_err, server_id="playwright", transport_type="stdio", target="npx"
    )
    assert "[WinError 2]" not in pw_msg
    assert "Web Browser Pack" in pw_msg

    uv_msg = _format_connection_error(
        win_err, server_id="email", transport_type="stdio", target="uvx"
    )
    assert "[WinError 2]" not in uv_msg
    assert "Requires uv / uvx" in uv_msg
