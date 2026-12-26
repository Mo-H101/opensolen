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

import threading

SUPPORTED_TYPES = {".pdf", ".txt", ".md", ".csv", ".json", ".py", ".ts", ".tsx", ".js", ".jsx", ".html", ".css", ".yaml", ".yml", ".toml", ".xml", ".sql", ".sh", ".rs", ".go", ".java", ".c", ".cpp", ".h", ".docx"}
PDF_DIRECT_READ_MAX_TOKENS = 12_000
CHARS_PER_ESTIMATED_TOKEN = 4

# Fast in-memory cache of recently staged document chunks so the LLM can read
# uploaded files immediately while ChromaDB ONNX embeddings run in the background.
_STAGED_CHUNKS_LOCK = threading.Lock()
_STAGED_CHUNKS_CACHE: dict[str, list[dict[str, Any]]] = {}
_STAGED_CHUNKS_MAX_ENTRIES = 64


def _cache_staged_chunks(source_id: str, source_name: str, chunks: list[dict[str, Any]]) -> None:
    formatted = [
        {
            "text": str(chunk.get("text") or ""),
            "metadata": {
                "source_id": str(source_id),
                "source_name": str(source_name),
                "page": int(chunk.get("page") or 1),
                "chunk_index": int(chunk.get("index") or idx),
            },
            "distance": 0.0,
        }
        for idx, chunk in enumerate(chunks)
        if str(chunk.get("text") or "").strip()
    ]
    with _STAGED_CHUNKS_LOCK:
        _STAGED_CHUNKS_CACHE[str(source_id)] = formatted
        if len(_STAGED_CHUNKS_CACHE) > _STAGED_CHUNKS_MAX_ENTRIES:
            oldest_key = next(iter(_STAGED_CHUNKS_CACHE))
            _STAGED_CHUNKS_CACHE.pop(oldest_key, None)


def get_staged_chunks_for_source(source_id: str) -> list[dict[str, Any]]:
    """
    Return extracted chunks for `source_id` immediately without waiting for ChromaDB:
    checks in-memory staged cache first, then fast-extracts from the File Vault blob on disk.
    """
    sid = str(source_id or "").strip()
    if not sid:
        return []
    with _STAGED_CHUNKS_LOCK:
        cached = _STAGED_CHUNKS_CACHE.get(sid)
        if cached:
            return list(cached)

    src = repository.get_source(sid)
    if not src or src.get("expired_at") is not None:
        return []

    from app.services.files.service import get_file_by_id

    file_rec = get_file_by_id(str(src.get("file_id") or ""))
    if not file_rec or not file_rec.get("stored_path"):
        return []
    stored_path = str(file_rec["stored_path"])
    if not Path(stored_path).is_file():
        return []

    try:
        document = _extract_document(stored_path)
        chunks = chunk_text(document["pages"])
        if not chunks:
            return []
        source_name = str(src.get("display_name") or file_rec.get("filename") or "Document")
        _cache_staged_chunks(sid, source_name, chunks)
        with _STAGED_CHUNKS_LOCK:
            return list(_STAGED_CHUNKS_CACHE.get(sid) or [])
    except Exception:
        logger.debug("Fallback staged extraction failed for source %s", sid, exc_info=True)
        return []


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
        "filename": stored_file.filename,
        "display_name": stored_file.filename,
        "mime_type": stored_file.mime_type,
        "size_bytes": stored_file.size,
        "char_count": len(raw_text),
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
    with _STAGED_CHUNKS_LOCK:
        _STAGED_CHUNKS_CACHE.pop(str(source_id), None)
    try:
        delete_chunks(source_id)
    except Exception:
        logger.exception("Failed to remove partial knowledge vectors for %s", source_id)

    try:
        repository.remove_source(source_id)
    except Exception:
        logger.exception("Failed to remove partial knowledge metadata for %s", source_id)


def _extract_docx_file(file_path: str) -> dict[str, Any]:
    """Lightweight stdlib DOCX text extractor (reads word/document.xml without extra deps)."""
    import xml.etree.ElementTree as ET
    import zipfile

    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        paragraphs: list[str] = []
        for elem in root.iter():
            if elem.tag.endswith("}p"):
                texts = [t.text for t in elem.iter() if t.tag.endswith("}t") and t.text]
                line = "".join(texts).strip()
                if line:
                    paragraphs.append(line)
        full_text = "\n\n".join(paragraphs).strip()
    except Exception as exc:
        raise DocumentProcessingError(f"Could not extract text from DOCX: {exc}") from exc
    if not full_text:
        raise DocumentProcessingError("No extractable text was found in this DOCX document.")
    return {
        "pages": [{"page": 1, "text": full_text}],
        "page_count": 1,
        "full_text": full_text,
    }


def _extract_document(file_path: str) -> dict[str, Any]:
    ext = Path(file_path).suffix.lower()
    if ext not in SUPPORTED_TYPES:
        raise UnsupportedDocumentError(f"Unsupported document type: {ext}")
    if ext == ".pdf":
        return read_pdf(file_path)
    if ext == ".docx":
        return _extract_docx_file(file_path)
    return read_text_file(file_path)


def fast_stage_document(
    stored_file: StoredFile,
    *,
    notebook_id: Optional[int] = None,
    conversation_id: Optional[str] = None,
    retention_policy: Optional[str] = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    Fast, non-blocking document staging (< 2s):
    - Extracts text immediately via `pypdfium2` / UTF-8 read / DOCX XML.
    - Persists the `knowledge_sources` row with `status="ready"` and caches chunks
      so the LLM can read the file on the very next send without waiting for ONNX
      vector embeddings.
    Returns `(response_payload, raw_chunks_for_background_indexing)`.
    """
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
        staged = get_staged_chunks_for_source(existing["id"])
        char_count = sum(len(c.get("text") or "") for c in staged)
        return (
            {
                "file_id": stored_file.id,
                "source_id": existing["id"],
                "filename": existing["display_name"],
                "display_name": existing["display_name"],
                "mime_type": stored_file.mime_type,
                "size_bytes": stored_file.size,
                "char_count": char_count,
                "page_count": existing["page_count"],
                "chunk_count": len(staged),
                "status": "ready",
                "created_at": existing["created_at"],
                "notebook_id": existing.get("notebook_id"),
                "conversation_id": existing.get("conversation_id"),
                "retention_policy": existing.get("retention_policy", resolved_policy),
                "deduplicated": True,
            },
            [],
        )

    try:
        document = _extract_document(stored_file.stored_path)
        chunks = chunk_text(document["pages"])
        if not chunks:
            raise DocumentProcessingError(
                "No extractable text was found in this document."
            )
    except KnowledgeError:
        raise
    except Exception as exc:
        logger.exception("Fast document extraction failed for %s", stored_file.filename)
        raise DocumentProcessingError(
            f"Could not process document '{stored_file.filename}': {exc}"
        ) from exc

    char_count = sum(len(str(c.get("text") or "")) for c in chunks)
    source_id = str(uuid4())
    created_at = datetime.now(timezone.utc).isoformat()

    repository.add_source(
        source_id=source_id,
        file_id=stored_file.id,
        display_name=stored_file.filename,
        page_count=int(document.get("page_count") or 1),
        status="ready",
        created_at=created_at,
        notebook_id=notebook_id,
        conversation_id=conversation_id,
        retention_policy=resolved_policy,
    )
    _cache_staged_chunks(source_id, stored_file.filename, chunks)

    payload = {
        "file_id": stored_file.id,
        "source_id": source_id,
        "filename": stored_file.filename,
        "display_name": stored_file.filename,
        "mime_type": stored_file.mime_type,
        "size_bytes": stored_file.size,
        "char_count": char_count,
        "page_count": int(document.get("page_count") or 1),
        "chunk_count": len(chunks),
        "status": "ready",
        "created_at": created_at,
        "notebook_id": notebook_id,
        "conversation_id": conversation_id,
        "retention_policy": resolved_policy,
        "deduplicated": False,
    }
    return payload, chunks


def index_staged_document_vectors(
    source_id: str,
    filename: str,
    chunks: list[dict[str, Any]],
) -> None:
    """
    Background ONNX embedding + ChromaDB upsert for a fast-staged document.
    Failures are logged and never break the already-ready fast document context.
    """
    if not chunks or not repository.source_exists(source_id):
        return
    try:
        chunk_texts = [str(chunk.get("text") or "") for chunk in chunks if str(chunk.get("text") or "").strip()]
        if not chunk_texts:
            return
        embeddings = embed_texts(chunk_texts)
        if not repository.source_exists(source_id):
            return
        add_chunks(
            source_id=source_id,
            source_name=filename,
            chunks=chunks,
            embeddings=embeddings,
        )
        logger.info("Background vector indexing completed for '%s' (%d chunks).", filename, len(chunks))
    except Exception as exc:
        logger.info(
            "Background vector indexing skipped/deferred for '%s' (%s); direct extracted text remains active.",
            filename,
            exc,
        )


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
    with _STAGED_CHUNKS_LOCK:
        _STAGED_CHUNKS_CACHE.pop(str(source_id), None)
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
