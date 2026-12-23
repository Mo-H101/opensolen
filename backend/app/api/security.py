"""
Authenticated Security & Vault API endpoints for OpenSolen v2.0 (Milestone 2.2 / SPEC_04).

Exposed for M4 First-Run Wizard and 8-tab Settings UI:
- `GET  /api/security/vault/status`     — Non-secret vault metadata (never returns secret values)
- `POST /api/security/vault/import-env` — Guided `.env` secret importer (round-trip verified, zero `.env.bak`)
- `POST /api/security/vault/rotate`     — Rotate vault DEK & increment `key_epoch`
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.config import BACKEND_ROOT
from app.core.vault import VaultError, get_vault, import_secrets_from_env

router = APIRouter(prefix="/api/security", tags=["security"])


class ImportEnvRequest(BaseModel):
    env_path: Optional[str] = None


def _default_env_path() -> Path:
    return (BACKEND_ROOT / ".env").resolve()


@router.get("/vault/status")
async def vault_status():
    """Return non-secret vault metadata (exists, protector, key_epoch, key_count, key names)."""
    return get_vault().status()


@router.post("/vault/import-env")
async def vault_import_env(body: ImportEnvRequest | None = None):
    """Import known secrets from `.env` into `secrets.vault`, verify round-trip, and scrub `.env`."""
    target = Path(body.env_path).resolve() if (body and body.env_path) else _default_env_path()
    try:
        result = import_secrets_from_env(target, vault=get_vault())
        return result
    except VaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/vault/rotate")
async def vault_rotate():
    """Rotate the vault DEK and increment `key_epoch`, invalidating cross-blob replay."""
    vault = get_vault()
    try:
        new_epoch = vault.rotate_key_epoch()
        return {
            "rotated": True,
            "key_epoch": new_epoch,
            "status": vault.status(),
        }
    except VaultError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
