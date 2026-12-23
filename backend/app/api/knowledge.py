import asyncio
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from app.services.files.exceptions import (
    FileTooLargeError,
    FileValidationError,
    InvalidExtensionError,
    InvalidMimeTypeError,
    UnsafeFilenameError,
)
from app.services.files.service import save_file
from app.services.knowledge.exceptions import (
    DuplicateDocumentError,
    KnowledgeError,
    UnsupportedDocumentError,
)
from app.services.knowledge.ingestion import delete_source, ingest_document
from app.services.knowledge.repository import list_sources

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


def _upload_and_ingest(
    filename: str | None,
    data: bytes,
    content_type: str | None,
    *,
    notebook_id: Optional[int] = None,
    conversation_id: Optional[str] = None,
    retention_policy: Optional[str] = None,
):
    stored = save_file(filename=filename, data=data, mime_type=content_type)
    return ingest_document(
        stored,
        notebook_id=notebook_id,
        conversation_id=conversation_id,
        retention_policy=retention_policy,
    )


@router.post("/upload")
async def upload_knowledge(
    file: UploadFile = File(...),
    notebook_id: Optional[int] = Form(default=None),
    conversation_id: Optional[str] = Form(default=None),
    retention_policy: Optional[str] = Form(default=None),
):
    """
    One-step upload to File Vault + PDF/text ingestion into ChromaDB.
    Runs CPU-bound extraction and embedding off the event loop via asyncio.to_thread.
    """
    try:
        data = await file.read()
        return await asyncio.to_thread(
            _upload_and_ingest,
            file.filename,
            data,
            file.content_type,
            notebook_id=notebook_id,
            conversation_id=conversation_id,
            retention_policy=retention_policy,
        )
    except DuplicateDocumentError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (InvalidExtensionError, InvalidMimeTypeError, UnsupportedDocumentError) as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except FileTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except (UnsafeFilenameError, FileValidationError, KnowledgeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("")
@router.get("/")
async def list_knowledge(
    notebook_id: Optional[int] = Query(default=None),
    conversation_id: Optional[str] = Query(default=None),
    retention_policy: Optional[str] = Query(default=None),
):
    """List indexed knowledge sources, optionally filtered by Notebook, chat, or retention policy."""
    sources = await asyncio.to_thread(
        list_sources,
        notebook_id=notebook_id,
        conversation_id=conversation_id,
        retention_policy=retention_policy,
    )
    return {"sources": sources}


@router.delete("/{source_id}")
async def delete_knowledge(source_id: str):
    """Delete a knowledge source from ChromaDB and SQLite."""
    deleted = await asyncio.to_thread(delete_source, source_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Knowledge source not found.")
    return {"deleted": True, "id": source_id}
