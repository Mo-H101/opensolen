"""
Authenticated One-Click Backup & Restore API endpoints for OpenSolen v2.0 (Milestone 2.2 / SPEC_04).

- `POST /api/backup/export`  — Export secret-scrubbed `.zip` backup (`VACUUM INTO` DB + memories + sanitized MCP config)
- `POST /api/backup/restore` — Defensively validate and restore an uploaded `.zip` backup
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.services.backup import (
    BackupError,
    BackupSecurityError,
    export_backup_zip,
    restore_backup_zip,
)

router = APIRouter(prefix="/api/backup", tags=["backup"])


def _safe_unlink(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


@router.post("/export")
async def backup_export():
    """Create and download a secret-scrubbed `.zip` backup archive."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="opensolen_api_export_"))
    out_zip = tmp_dir / "opensolen-backup.zip"
    try:
        result_path = await asyncio.to_thread(export_backup_zip, out_zip)
    except BackupError as exc:
        _safe_unlink(out_zip)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    def _cleanup() -> None:
        _safe_unlink(result_path)
        try:
            tmp_dir.rmdir()
        except OSError:
            pass

    return FileResponse(
        path=result_path,
        media_type="application/zip",
        filename=result_path.name,
        background=BackgroundTask(_cleanup),
    )


@router.post("/restore")
async def backup_restore(file: UploadFile = File(...)):
    """Upload, defensively validate, and restore a `.zip` backup archive."""
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Backup file must be a .zip archive.")

    with tempfile.TemporaryDirectory(prefix="opensolen_api_restore_") as tmp_dir_str:
        uploaded_path = Path(tmp_dir_str) / "upload.zip"
        with uploaded_path.open("wb") as out:
            while True:
                chunk = await file.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)

        try:
            result = await asyncio.to_thread(restore_backup_zip, uploaded_path)
        except BackupSecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BackupError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        # Avoid exposing raw absolute host paths in API responses
        sqlite_info = result.get("sqlite")
        if isinstance(sqlite_info, dict) and sqlite_info.get("pre_restore_snapshot"):
            sqlite_info["pre_restore_snapshot"] = Path(sqlite_info["pre_restore_snapshot"]).name
        return result
