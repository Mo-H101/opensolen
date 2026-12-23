import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from app.services.files.service import StoredFile
from app.services.knowledge import repository
from app.services.knowledge.chunker import chunk_text
from app.services.knowledge.exceptions import (
    DocumentProcessingError,
    KnowledgeError,
    UnsupportedDocumentError,
)
from app.services.knowledge.pdf_reader import read_pdf, read_text_file
from app.services.knowledge.sentence_transformer import embed_texts
from app.services.knowledge.vector_store import add_chunks, delete_chunks

logger = logging.getLogger(__name__)

SUPPORTED_TYPES = {".pdf", ".txt", ".md"}
PDF_DIRECT_READ_MAX_TOKENS = 12_000
CHARS_PER_ESTIMATED_TOKEN = 4


def extract_pdf_direct_read(
    stored_file: StoredFile,
    *,
    max_tokens: int = PDF_DIRECT_READ_MAX_TOKENS,
) -> dict[str, Any]:
    """
    Graceful Degradation (`SPEC_02` §5): When `rag-bge-small` is not installed,
    extract PDF text directly via `pypdfium2` (up to `<= 12,000` estimated tokens)
    so the user can still read and discuss uploaded PDFs cleanly without failing.
    """
    safe_max_tokens = max(500, min(PDF_DIRECT_READ_MAX_TOKENS, int(max_tokens)))
    max_chars = safe_max_tokens * CHARS_PER_ESTIMATED_TOKEN
    document = _extract_document(stored_file.stored_path)
    raw_text = str(document.get("full_text") or "").strip()
    if not raw_text:
        pages = document.get("pages") or []
        raw_text = "\n\n".join(str(p.get("text") or "").strip() for p in pages if p.get("text")).strip()
    if not raw_text:
        raise DocumentProcessingError("No extractable text was found in this document.")

    truncated = len(raw_text) > max_chars or bool(document.get("truncated"))
    injected_text = raw_text[:max_chars].rstrip() if len(raw_text) > max_chars else raw_text
    estimated_tokens = max(1, (len(injected_text) + CHARS_PER_ESTIMATED_TOKEN - 1) // CHARS_PER_ESTIMATED_TOKEN)

    return {
        "file_id": stored_file.id,
        "source_id": None,
        "display_name": stored_file.filename,
        "page_count": int(document.get("page_count") or 0),
        "chunk_count": 0,
        "status": "direct_read",
        "mode": "direct_read_fallback",
        "upgrade_pack": "rag-bge-small",
        "estimated_tokens": estimated_tokens,
        "max_tokens": safe_max_tokens,
        "truncated": truncated,
        "text": injected_text,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "deduplicated": False,
    }


def _rollback_source(source_id: str) -> None:
    """Clean up partial ChromaDB vectors and SQLite metadata on failure."""
    try:
        delete_chunks(source_id)
    except Exception:
        logger.exception("Failed to remove partial knowledge vectors for %s", source_id)

    try:
        repository.remove_source(source_id)
    except Exception:
        logger.exception("Failed to remove partial knowledge metadata for %s", source_id)


def _extract_document(file_path: str) -> dict[str, Any]:
    ext = Path(file_path).suffix.lower()
    if ext not in SUPPORTED_TYPES:
        raise UnsupportedDocumentError(f"Unsupported document type: {ext}")
    if ext == ".pdf":
        return read_pdf(file_path)
    return read_text_file(file_path)


def ingest_document(
    stored_file: StoredFile,
    *,
    notebook_id: Optional[int] = None,
    conversation_id: Optional[str] = None,
    retention_policy: Optional[str] = None,
    require_rag_pack: bool = False,
) -> dict[str, Any]:
    """
    Extract, chunk, embed, and index a StoredFile into ChromaDB and SQLite.

    Graceful Degradation (`SPEC_02` §5):
    - When `require_rag_pack=True` and `rag-bge-small` is not installed (or if
      local embeddings fail to load for a `.pdf` when the RAG pack is not installed),
      cleanly returns `extract_pdf_direct_read(...)` with `mode="direct_read_fallback"`
      and `upgrade_pack="rag-bge-small"` instead of failing.

    Retention policy rules:
    - Notebook uploads (`notebook_id` is set) are always `'permanent'`.
    - Standalone chat uploads (`conversation_id` is set, `notebook_id` is None)
      default to `'ephemeral'`.
    - Direct Library uploads (no `conversation_id`, no `notebook_id`) default
      to `'permanent'`.
    """
    from app.services.packs.download_manager import is_pack_installed

    is_pdf = Path(stored_file.stored_path).suffix.lower() == ".pdf"
    if require_rag_pack and is_pdf and not is_pack_installed("rag-bge-small"):
        return extract_pdf_direct_read(stored_file)

    if notebook_id is not None:
        resolved_policy = "permanent"
    elif retention_policy in ("permanent", "ephemeral"):
        resolved_policy = retention_policy
    elif conversation_id is not None:
        resolved_policy = "ephemeral"
    else:
        resolved_policy = "permanent"

    existing = repository.get_source_for_scope(
        file_id=stored_file.id,
        notebook_id=notebook_id,
        conversation_id=conversation_id,
        retention_policy=resolved_policy,
    )
    if existing is not None:
        return {
            "file_id": stored_file.id,
            "source_id": existing["id"],
            "display_name": existing["display_name"],
            "page_count": existing["page_count"],
            "chunk_count": 0,
            "status": existing["status"],
            "created_at": existing["created_at"],
            "notebook_id": existing.get("notebook_id"),
            "conversation_id": existing.get("conversation_id"),
            "retention_policy": existing.get("retention_policy", resolved_policy),
            "deduplicated": True,
        }

    try:
        document = _extract_document(stored_file.stored_path)
        chunks = chunk_text(document["pages"])
        if not chunks:
            raise DocumentProcessingError(
                "No extractable text was found in this document."
            )
        chunk_texts = [chunk["text"] for chunk in chunks]
        try:
            embeddings = embed_texts(chunk_texts)
        except (ImportError, ModuleNotFoundError, OSError, RuntimeError) as embed_exc:
            if is_pdf and not is_pack_installed("rag-bge-small"):
                logger.info(
                    "RAG embedding pack unavailable for '%s' (%s); using direct-read PDF fallback.",
                    stored_file.filename,
                    embed_exc,
                )
                return extract_pdf_direct_read(stored_file)
            raise
    except KnowledgeError:
        raise
    except Exception as exc:
        logger.exception("Document processing failed for %s", stored_file.filename)
        raise DocumentProcessingError(
            f"Could not process document '{stored_file.filename}': {exc}"
        ) from exc

    source_id = str(uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    source_added = False

    try:
        repository.add_source(
            source_id=source_id,
            file_id=stored_file.id,
            display_name=stored_file.filename,
            page_count=int(document["page_count"]),
            status="ready",
            created_at=created_at,
            notebook_id=notebook_id,
            conversation_id=conversation_id,
            retention_policy=resolved_policy,
        )
        source_added = True

        add_chunks(
            source_id=source_id,
            source_name=stored_file.filename,
            chunks=chunks,
            embeddings=embeddings,
        )
    except Exception as exc:
        if source_added:
            _rollback_source(source_id)
        if isinstance(exc, KnowledgeError):
            raise
        logger.exception("Vector persistence failed for %s", stored_file.filename)
        raise DocumentProcessingError(
            "Failed to index document into the vector store."
        ) from exc

    return {
        "file_id": stored_file.id,
        "source_id": source_id,
        "display_name": stored_file.filename,
        "page_count": int(document["page_count"]),
        "chunk_count": len(chunks),
        "status": "ready",
        "created_at": created_at,
        "notebook_id": notebook_id,
        "conversation_id": conversation_id,
        "retention_policy": resolved_policy,
        "deduplicated": False,
    }


def delete_source(source_id: str) -> bool:
    """Delete vectors from ChromaDB and remove the knowledge_sources row."""
    existing = repository.get_source(source_id)
    if existing is None:
        return False

    try:
        delete_chunks(source_id)
    except Exception:
        logger.exception("Failed to delete ChromaDB vectors for source %s", source_id)

    repository.remove_source(source_id)
    return True


def delete_sources_for_file(file_id: str) -> int:
    """Remove all knowledge sources and ChromaDB vectors linked to `file_id`."""
    sources = repository.list_sources_by_file_id(file_id)
    removed = 0
    for src in sources:
        if delete_source(src["id"]):
            removed += 1
    return removed
