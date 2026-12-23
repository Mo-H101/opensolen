import logging
import os
import threading
from typing import Any

from app.core.config import settings
from app.services.memory_engine.vector_store import (
    BOUNDED_HNSW_METADATA,
    check_chroma_dir_integrity,
    quarantine_chroma_dir,
)

logger = logging.getLogger("opensolen.knowledge.vector_store")

COLLECTION_NAME = "knowledge"

_client: Any = None
_collection: Any = None
_client_path: Any = None
_store_lock = threading.Lock()
_write_lock = threading.Lock()


def reset_vector_store() -> None:
    """Reset the lazy ChromaDB singleton (primarily for isolated tests)."""
    global _client, _collection, _client_path
    with _store_lock:
        _client = None
        _collection = None
        _client_path = None


def get_loaded_chunk_count() -> int | None:
    """Return chunk count if the ChromaDB collection is already loaded in memory, else None."""
    col = _collection
    if col is None:
        return None
    try:
        return int(col.count())
    except Exception:
        return None


def close_vector_store() -> bool:
    """Cleanly flush/close the in-process ChromaDB client if loaded (never imports chromadb)."""
    global _client, _collection, _client_path
    with _store_lock:
        client = _client
        if client is None and _collection is None:
            return False
        try:
            system = getattr(client, "_system", None)
            if system is not None and hasattr(system, "stop"):
                system.stop()
        except Exception:
            logger.debug("Ignoring ChromaDB client stop error during shutdown.", exc_info=True)
        _client = None
        _collection = None
        _client_path = None
        return True


def _import_chromadb_safely(fallback_cwd: str):
    """
    Enforce ANONYMIZED_TELEMETRY=false and import chromadb without failing if a
    `.env` file in CWD is unreadable (chromadb's internal pydantic-settings tries
    to open `.env` at import time).
    """
    os.environ["ANONYMIZED_TELEMETRY"] = "false"
    prev_cwd = os.getcwd()
    env_candidate = os.path.join(prev_cwd, ".env")
    env_unreadable = False
    if os.path.exists(env_candidate):
        try:
            with open(env_candidate, "r", encoding="utf-8"):
                pass
        except OSError:
            env_unreadable = True

    if env_unreadable:
        os.chdir(fallback_cwd)
    try:
        from chromadb import PersistentClient
        from chromadb.config import Settings as ChromaSettings

        return PersistentClient, ChromaSettings
    finally:
        if env_unreadable:
            os.chdir(prev_cwd)


def get_collection():
    """
    Lazily initialize persistent ChromaDB client and return the knowledge
    collection with bounded HNSW parameters, header.bin integrity guard,
    and anonymized telemetry disabled.
    """
    global _client, _collection, _client_path
    target_path = settings.vector_db_path.resolve()
    if _collection is None or _client_path != target_path:
        with _store_lock:
            if _collection is None or _client_path != target_path:
                os.environ["ANONYMIZED_TELEMETRY"] = "false"
                ok, reason = check_chroma_dir_integrity(target_path)
                if not ok:
                    logger.warning(
                        "Knowledge ChromaDB integrity guard failed (%s); quarantining %s",
                        reason,
                        target_path,
                    )
                    quarantine_chroma_dir(target_path)

                target_path.mkdir(parents=True, exist_ok=True)
                PersistentClient, ChromaSettings = _import_chromadb_safely(str(target_path))
                try:
                    _client = PersistentClient(
                        path=str(target_path),
                        settings=ChromaSettings(
                            anonymized_telemetry=False,
                            _env_file=None,
                        ),
                    )
                    _collection = _client.get_or_create_collection(
                        name=COLLECTION_NAME,
                        metadata=dict(BOUNDED_HNSW_METADATA),
                    )
                except Exception as exc:
                    logger.warning(
                        "Knowledge ChromaDB load failed (%s); quarantining and recreating.",
                        exc,
                    )
                    quarantine_chroma_dir(target_path)
                    target_path.mkdir(parents=True, exist_ok=True)
                    _client = PersistentClient(
                        path=str(target_path),
                        settings=ChromaSettings(
                            anonymized_telemetry=False,
                            _env_file=None,
                        ),
                    )
                    _collection = _client.get_or_create_collection(
                        name=COLLECTION_NAME,
                        metadata=dict(BOUNDED_HNSW_METADATA),
                    )
                _client_path = target_path
    return _collection


def _prepare_vectors(
    source_id: str,
    source_name: str,
    chunks: list[dict[str, Any]],
) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict[str, Any]] = []

    for i, chunk in enumerate(chunks):
        ids.append(f"{source_id}_{i}")
        documents.append(chunk["text"])
        metadatas.append(
            {
                "source_id": str(source_id),
                "source_name": str(source_name),
                "page": int(chunk["page"]),
                "chunk_index": int(chunk["index"]),
            }
        )

    return ids, documents, metadatas


def add_chunks(
    source_id: str,
    source_name: str,
    chunks: list[dict[str, Any]],
    embeddings: Any,
) -> None:
    """Persist chunk texts, metadata, and embeddings into ChromaDB under a write lock."""
    if not chunks:
        return
    ids, documents, metadatas = _prepare_vectors(source_id, source_name, chunks)
    emb_list = embeddings.tolist() if hasattr(embeddings, "tolist") else list(embeddings)
    with _write_lock:
        collection = get_collection()
        collection.add(
            ids=ids,
            documents=documents,
            embeddings=emb_list,
            metadatas=metadatas,
        )


def delete_chunks(source_id: str) -> None:
    """Remove every vector belonging to a single knowledge source under a write lock."""
    with _write_lock:
        collection = get_collection()
        collection.delete(where={"source_id": str(source_id)})


def get_chunks_for_sources(source_ids: list[str]) -> list[dict[str, Any]]:
    """
    Fetch all stored chunks for the given `source_ids` in deterministic
    (source_id, page, chunk_index) order for full-context Gemini-style grounding.
    """
    normalized_ids = [str(sid).strip() for sid in source_ids if str(sid).strip()]
    if not normalized_ids:
        return []

    collection = get_collection()
    if collection.count() == 0:
        return []

    where: dict[str, Any] = (
        {"source_id": normalized_ids[0]}
        if len(normalized_ids) == 1
        else {"source_id": {"$in": normalized_ids}}
    )
    raw = collection.get(where=where, include=["documents", "metadatas"])
    documents = raw.get("documents") or []
    metadatas = raw.get("metadatas") or []

    chunks: list[dict[str, Any]] = []
    for doc, meta in zip(documents, metadatas):
        if not doc:
            continue
        m = meta or {}
        chunks.append(
            {
                "text": doc,
                "metadata": m,
                "distance": 0.0,
            }
        )

    order_map = {sid: idx for idx, sid in enumerate(normalized_ids)}
    chunks.sort(
        key=lambda c: (
            order_map.get(str((c.get("metadata") or {}).get("source_id") or ""), 9999),
            int((c.get("metadata") or {}).get("page") or 0),
            int((c.get("metadata") or {}).get("chunk_index") or 0),
        )
    )
    return chunks


def search_chunks(
    embedding: Any,
    limit: int = 5,
    source_ids: list[str] | None = None,
) -> dict[str, Any]:
    """
    Query ChromaDB for the closest chunks using cosine distance, optionally
    scoped to a specific list of `source_ids`.
    """
    collection = get_collection()
    total = collection.count()
    if total == 0:
        return {"documents": [[]], "metadatas": [[]], "distances": [[]]}

    where: dict[str, Any] | None = None
    if source_ids is not None:
        normalized_ids = [str(sid) for sid in source_ids if str(sid).strip()]
        if not normalized_ids:
            return {"documents": [[]], "metadatas": [[]], "distances": [[]]}
        if len(normalized_ids) == 1:
            where = {"source_id": normalized_ids[0]}
        else:
            where = {"source_id": {"$in": normalized_ids}}

    n_results = max(1, min(int(limit), total))
    query_vec = embedding.tolist() if hasattr(embedding, "tolist") else list(embedding)

    query_kwargs: dict[str, Any] = {
        "query_embeddings": [query_vec],
        "n_results": n_results,
        "include": ["documents", "metadatas", "distances"],
    }
    if where is not None:
        query_kwargs["where"] = where

    try:
        return collection.query(**query_kwargs)
    except Exception:
        if where is not None:
            matched = collection.get(where=where, include=[])
            matched_count = len(matched.get("ids") or [])
            if matched_count == 0:
                return {"documents": [[]], "metadatas": [[]], "distances": [[]]}
            query_kwargs["n_results"] = min(n_results, matched_count)
            return collection.query(**query_kwargs)
        raise
