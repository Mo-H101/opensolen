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
from app.services.knowledge.ingestion import (
    delete_source,
    fast_stage_document,
    index_staged_document_vectors,
    ingest_document,
)
from app.services.knowledge.repository import list_sources

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

# Track background ONNX embedding tasks so they are never garbage-collected mid-run.
_BACKGROUND_INDEX_TASKS: set[asyncio.Task] = set()


def _upload_and_stage(
    filename: str | None,
    data: bytes,
    content_type: str | None,
    *,
    notebook_id: Optional[int] = None,
    conversation_id: Optional[str] = None,
    retention_policy: Optional[str] = None,
):
    stored = save_file(filename=filename, data=data, mime_type=content_type)
    return fast_stage_document(
        stored,
        notebook_id=notebook_id,
        conversation_id=conversation_id,
        retention_policy=retention_policy,
    )


def _schedule_background_vector_indexing(
    source_id: str,
    filename: str,
    chunks: list[dict],
) -> None:
    if not chunks:
        return
    try:
        task = asyncio.create_task(
            asyncio.to_thread(index_staged_document_vectors, source_id, filename, chunks)
        )
        _BACKGROUND_INDEX_TASKS.add(task)
        task.add_done_callback(_BACKGROUND_INDEX_TASKS.discard)
    except RuntimeError:
        pass


@router.post("/upload")
async def upload_knowledge(
    file: UploadFile = File(...),
    notebook_id: Optional[int] = Form(default=None),
    conversation_id: Optional[str] = Form(default=None),
    retention_policy: Optional[str] = Form(default=None),
):
    """
    Fast non-blocking upload to File Vault + immediate text extraction (< 2s).
    Returns HTTP 200 right away with `status="ready"` so the user can chat with
    the document immediately while optional ChromaDB ONNX vector indexing runs
    asynchronously in the background.
    """
    try:
        data = await file.read()
        result, chunks = await asyncio.to_thread(
            _upload_and_stage,
            file.filename,
            data,
            file.content_type,
            notebook_id=notebook_id,
            conversation_id=conversation_id,
            retention_policy=retention_policy,
        )
        if chunks and result.get("source_id"):
            _schedule_background_vector_indexing(
                str(result["source_id"]),
                str(result.get("filename") or result.get("display_name") or "document"),
                chunks,
            )
        return result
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
