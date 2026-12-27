"""Task AI backend tests: update preference defaults, About metadata, and secret/path redaction."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.redaction import redact_user_paths_obj, secret_redactor
from app.core.vault import SecretsVault
from app.services.settings_store import (
    SettingsStore,
    build_about_payload,
    default_settings_payload,
)


def test_updates_defaults_are_privacy_honest():
    defaults = default_settings_payload()
    assert "updates" in defaults
    assert defaults["updates"]["auto_check"] is True
    assert defaults["updates"]["auto_download"] is False
    assert defaults["updates"]["last_checked_at"] is None


@pytest.mark.asyncio
async def test_updates_explicit_false_override_is_persisted(tmp_path: Path):
    store = SettingsStore(
        settings_path=tmp_path / "settings.json",
        vault=SecretsVault(vault_path=tmp_path / "secrets.vault"),
    )
    initial = store.get_settings()
    assert initial["updates"]["auto_check"] is True
    assert initial["updates"]["auto_download"] is False

    patched = await store.patch_settings(
        {
            "updates": {
                "auto_check": False,
                "auto_download": False,
                "last_checked_at": "2026-12-26T12:00:00Z",
            }
        }
    )
    assert patched["settings"]["updates"]["auto_check"] is False
    assert patched["settings"]["updates"]["auto_download"] is False
    assert patched["settings"]["updates"]["last_checked_at"] == "2026-12-26T12:00:00Z"

    # Re-read from disk to confirm explicit False override is never overwritten by default True
    reloaded = store.get_settings()
    assert reloaded["updates"]["auto_check"] is False
    assert reloaded["updates"]["auto_download"] is False


def test_about_payload_includes_creator_and_support_links():
    about = build_about_payload()
    assert about["creator"] == "Mo-H101"
    assert about["license"] == "Apache-2.0"
    assert about["telemetry_enabled"] is False
    assert about["repo_url"] == "https://github.com/Mo-H101/opensolen"
    assert about["discussions_url"].startswith("https://github.com/Mo-H101/opensolen/")
    assert about["issues_url"].startswith("https://github.com/Mo-H101/opensolen/")
    assert isinstance(about.get("release_notes"), str) and len(about["release_notes"]) > 10


def test_diagnostics_redaction_strips_secrets_and_windows_usernames():
    sample = {
        "note": "Keys sk-test123 gsk_secret nvapi-secret Bearer tok",
        "path": r"C:\Users\Alice\AppData\Local\OpenSolen\settings.json",
        "posix_path": "C:/Users/Alice/AppData/Roaming/OpenSolen",
    }
    scrubbed = redact_user_paths_obj(secret_redactor.redact_obj(sample))
    serialized = str(scrubbed)
    for forbidden in ("sk-test123", "gsk_secret", "nvapi-secret", "Bearer tok", "Alice"):
        assert forbidden not in serialized
    assert "%USERPROFILE%" in scrubbed["path"]
    assert "%USERPROFILE%" in scrubbed["posix_path"]
