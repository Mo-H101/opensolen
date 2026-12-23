"""
Authenticated REST API for Tier 2 Optional Pack DownloadManager (Milestone 4.1 / SPEC_04 §5).

Routes:
- GET    /api/packs                 — Manifest + live download/install status + disk space + model cards
- POST   /api/packs/{pack_id}/install — Validate disk space & start download/install
- POST   /api/packs/{pack_id}/pause   — Pause active download (HTTP Range resumable)
- POST   /api/packs/{pack_id}/resume  — Resume paused download from staged byte offset
- POST   /api/packs/{pack_id}/cancel  — Cancel download & clean staging
- DELETE /api/packs/{pack_id}         — Uninstall pack
- POST   /api/packs/{pack_id}/verify  — Verify installed pack & pinned executable SHA-256 hashes
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.services.packs.download_manager import (
    InsufficientDiskSpaceError,
    PackError,
    PackIntegrityError,
    PackSecurityError,
    download_manager,
)

router = APIRouter(prefix="/api/packs", tags=["packs"])


@router.get("")
@router.get("/")
async def list_packs():
    """Return pinned pack manifest merged with live install/download progress, disk space, and model cards."""
    return download_manager.list_packs()


@router.post("/{pack_id}/install")
async def install_pack(pack_id: str):
    """Validate disk space and start background download & verified installation of a pack."""
    try:
        return download_manager.start_install(pack_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InsufficientDiskSpaceError as exc:
        raise HTTPException(
            status_code=507,
            detail={
                "code": exc.code,
                "message": str(exc),
                "required_bytes": exc.required_bytes,
                "free_bytes": exc.free_bytes,
            },
        ) from exc
    except (PackSecurityError, PackIntegrityError, PackError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc


@router.post("/{pack_id}/pause")
async def pause_pack(pack_id: str):
    """Pause an in-progress pack download while preserving staged bytes for HTTP Range resume."""
    try:
        return download_manager.pause(pack_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{pack_id}/resume")
async def resume_pack(pack_id: str):
    """Resume a paused pack download from its staged byte offset."""
    try:
        return download_manager.resume(pack_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InsufficientDiskSpaceError as exc:
        raise HTTPException(
            status_code=507,
            detail={
                "code": exc.code,
                "message": str(exc),
                "required_bytes": exc.required_bytes,
                "free_bytes": exc.free_bytes,
            },
        ) from exc


@router.post("/{pack_id}/cancel")
async def cancel_pack(pack_id: str):
    """Cancel a queued/downloading/paused pack and clean up its staging directory."""
    try:
        return download_manager.cancel(pack_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{pack_id}")
async def uninstall_pack(pack_id: str):
    """Uninstall an optional pack and remove its files from `<app_data_dir>/packs/<pack_id>`."""
    try:
        return download_manager.uninstall(pack_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{pack_id}/verify")
async def verify_pack(pack_id: str):
    """Re-verify SHA-256 hashes of an installed pack's pinned executables."""
    try:
        return download_manager.verify_installed_pack(pack_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (PackIntegrityError, PackSecurityError) as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
