import asyncio
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response

from app.services.files.exceptions import (
    FileTooLargeError,
    FileValidationError,
    InvalidExtensionError,
    InvalidMimeTypeError,
    UnsafeFilenameError,
)
from app.services.files.service import (
    delete_file_by_id,
    get_file_by_id,
    get_files,
    save_file,
    save_image_file,
)
from app.services.files.storage import storage
from app.services.files.validation import ALLOWED_IMAGE_MIMES
from app.services.retention import (
    get_retention_status,
    sweep_expired_chat_attachments,
)

router = APIRouter(prefix="/api/files", tags=["files"])


@router.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    """Upload, validate, and SHA-256 deduplicate a file into OpenSolen's File Vault."""
    try:
        data = await file.read()
        stored = await asyncio.to_thread(
            save_file,
            file.filename,
            data,
            file.content_type,
        )
        return stored.model_dump()
    except (InvalidExtensionError, InvalidMimeTypeError) as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except FileTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except (UnsafeFilenameError, FileValidationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/upload-image")
async def upload_image(file: UploadFile = File(...)):
    """Upload, magic-byte validate, and SHA-256 deduplicate an image into OpenSolen's File Vault."""
    try:
        data = await file.read()
        stored = await asyncio.to_thread(
            save_image_file,
            file.filename,
            data,
            file.content_type,
        )
        return {
            "file_id": stored.id,
            "id": stored.id,
            "filename": stored.filename,
            "mime_type": stored.mime_type,
            "size": stored.size,
            "file_hash": stored.file_hash,
            "url": f"/api/files/{stored.id}/content",
            "created_at": stored.created_at,
        }
    except (InvalidExtensionError, InvalidMimeTypeError) as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except FileTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except (UnsafeFilenameError, FileValidationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/retention")
async def retention_status_endpoint():
    """Return sliding-window retention TTL configuration and ephemeral vs. permanent counts."""
    return await asyncio.to_thread(get_retention_status)


@router.post("/retention/sweep")
async def retention_sweep_endpoint(
    ttl_days: Optional[int] = Query(default=None, ge=1, le=365),
):
    """Trigger an immediate sweep of expired ephemeral standalone-chat attachments."""
    return await asyncio.to_thread(sweep_expired_chat_attachments, ttl_days)


@router.get("")
@router.get("/")
async def list_files():
    """List all files stored in OpenSolen's File Vault."""
    files = await asyncio.to_thread(get_files)
    return {"files": files}


@router.get("/{file_id}/content")
async def get_file_content_endpoint(file_id: str):
    """Stream stored image bytes safely from OpenSolen's File Vault."""
    stored = await asyncio.to_thread(get_file_by_id, file_id)
    if stored is None:
        raise HTTPException(status_code=404, detail="File not found.")
    mime = str(stored.get("mime_type") or "").lower()
    if mime not in ALLOWED_IMAGE_MIMES:
        raise HTTPException(
            status_code=415,
            detail="Direct content serving is only enabled for image attachments.",
        )

    stored_path = Path(str(stored.get("stored_path") or ""))
    try:
        resolved = storage._assert_within_root(stored_path)
    except UnsafeFilenameError:
        raise HTTPException(status_code=400, detail="Invalid storage path.")
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Image content no longer exists.")

    data = await asyncio.to_thread(resolved.read_bytes)
    return Response(
        content=data,
        media_type=mime,
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{file_id}")
async def get_file_endpoint(file_id: str):
    """Fetch metadata for a single stored file."""
    stored = await asyncio.to_thread(get_file_by_id, file_id)
    if stored is None:
        raise HTTPException(status_code=404, detail="File not found.")
    return stored


@router.delete("/{file_id}")
async def delete_file_endpoint(file_id: str):
    """Delete a stored file, its physical blob (if unreferenced), and linked RAG vectors."""
    deleted = await asyncio.to_thread(delete_file_by_id, file_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="File not found.")
    return {"deleted": True, "id": file_id}
