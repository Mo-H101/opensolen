"""
ChromaDB 1.5.x hardened in-process vector store for Native Markdown Memory Engine (SPEC_06).

Hardening rules:
- Enforce `ANONYMIZED_TELEMETRY=false` before importing `chromadb`.
- Strict in-process lazy `PersistentClient` only (never Chroma HTTP server).
- Hardcoded bounded HNSW metadata:
    hnsw:M=16, hnsw:construction_ef=100, hnsw:search_ef=50,
    hnsw:num_threads=1, hnsw:space="cosine".
- Serialize ALL upsert/delete calls behind a single `asyncio.Lock` (mitigating
  ChromaDB 1.5.x Rust `updatePoint` concurrent-write corruption).
- Startup/load integrity guard: do NOT check for `index_metadata.pickle`;
  validate `header.bin` element count as little-endian `int64`
  (`0 <= count <= 10_000_000`) when present, and auto-quarantine
  (`.chroma.corrupt.<ts>`) + rebuild on any validation/load failure.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
import struct
import threading
import time
from typing import Any, Callable, Optional

logger = logging.getLogger("opensolen.memory_engine.vector_store")

MEMORY_COLLECTION_NAME = "memory_notes"
MAX_VALID_HNSW_ELEMENTS = 10_000_000

BOUNDED_HNSW_METADATA: dict[str, Any] = {
    "hnsw:M": 16,
    "hnsw:construction_ef": 100,
    "hnsw:search_ef": 50,
    "hnsw:num_threads": 1,
    "hnsw:space": "cosine",
}


def validate_header_bin(header_path: Path) -> bool:
    """
    Validate a ChromaDB/hnswlib `header.bin` file without checking for legacy
    `index_metadata.pickle`.

    ChromaDB 1.5.x writes a 100-byte `header.bin` where:
      - bytes 0..4:  uint32 version
      - bytes 12..20: int64 max_elements_
      - bytes 20..28: int64 cur_element_count
    For minimal synthetic 8..27 byte headers, bytes 0..8 hold an int64 count.
    Returns True iff all inspected element counts satisfy `0 <= count <= 10_000_000`.
    """
    try:
        raw = header_path.read_bytes()
    except OSError:
        return False

    if len(raw) < 8:
        return False

    if len(raw) >= 28:
        max_elements = struct.unpack_from("<q", raw, 12)[0]
        cur_elements = struct.unpack_from("<q", raw, 20)[0]
        if not (0 <= max_elements <= MAX_VALID_HNSW_ELEMENTS):
            return False
        if not (0 <= cur_elements <= MAX_VALID_HNSW_ELEMENTS):
            return False
        return True

    count = struct.unpack_from("<q", raw, 0)[0]
    return 0 <= count <= MAX_VALID_HNSW_ELEMENTS


def check_chroma_dir_integrity(chroma_dir: Path) -> tuple[bool, str]:
    """Scan `chroma_dir` for any `header.bin` and verify its int64 element count."""
    if not chroma_dir.exists():
        return True, "empty"
    for header_file in chroma_dir.rglob("header.bin"):
        if not validate_header_bin(header_file):
            return False, f"Corrupt HNSW header detected at {header_file.name}"
    return True, "ok"


def quarantine_chroma_dir(chroma_dir: Path) -> Optional[Path]:
    """Rename a corrupt Chroma directory to `<name>.chroma.corrupt.<ts>`."""
    if not chroma_dir.exists():
        return None
    ts = int(time.time())
    target = chroma_dir.parent / f"{chroma_dir.name}.chroma.corrupt.{ts}"
    suffix = 1
    while target.exists():
        target = chroma_dir.parent / f"{chroma_dir.name}.chroma.corrupt.{ts}.{suffix}"
        suffix += 1
    chroma_dir.rename(target)
    logger.warning("Quarantined corrupt ChromaDB directory %s -> %s", chroma_dir, target)
    return target


def _import_chromadb_safely(fallback_cwd: str):
    """
    Enforce `ANONYMIZED_TELEMETRY=false` and import ChromaDB safely even if
    a `.env` file in CWD is unreadable.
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


class MemoryVectorStore:
    """
    Hardened in-process ChromaDB 1.5.x store for memory note embeddings.
    All mutating operations are serialized behind a single `asyncio.Lock`.
    """

    def __init__(
        self,
        chroma_dir: Path,
        *,
        embed_fn: Optional[Callable[[list[str]], Any]] = None,
        enabled: bool = True,
    ) -> None:
        self._chroma_dir = Path(chroma_dir).resolve()
        self._embed_fn = embed_fn
        self._enabled = enabled
        self._client: Any = None
        self._collection: Any = None
        self._init_lock = threading.Lock()
        self._write_lock = asyncio.Lock()
        self._quarantined_paths: list[Path] = []
        self._needs_rebuild = False

    @property
    def chroma_dir(self) -> Path:
        return self._chroma_dir

    @property
    def write_lock(self) -> asyncio.Lock:
        return self._write_lock

    @property
    def needs_rebuild(self) -> bool:
        return self._needs_rebuild

    @property
    def quarantined_paths(self) -> list[Path]:
        return list(self._quarantined_paths)

    def reset(self) -> None:
        with self._init_lock:
            self._client = None
            self._collection = None

    def get_loaded_chunk_count(self) -> int | None:
        """Return chunk count if the ChromaDB collection is already loaded in memory, else None."""
        col = self._collection
        if col is None:
            return None
        try:
            return int(col.count())
        except Exception:
            return None

    def close(self) -> bool:
        """Cleanly flush/close the in-process ChromaDB client if loaded (never imports chromadb)."""
        with self._init_lock:
            client = self._client
            if client is None and self._collection is None:
                return False
            try:
                system = getattr(client, "_system", None)
                if system is not None and hasattr(system, "stop"):
                    system.stop()
            except Exception:
                logger.debug("Ignoring memory ChromaDB client stop error during shutdown.", exc_info=True)
            self._client = None
            self._collection = None
            return True

    def _compute_embeddings(
        self,
        texts: list[str],
        *,
        non_blocking: bool = False,
    ) -> Optional[list[list[float]]]:
        if not self._enabled or not texts:
            return None
        try:
            if self._embed_fn is not None:
                raw = self._embed_fn(texts)
            elif non_blocking:
                from app.services.knowledge.sentence_transformer import embed_texts_if_warm

                raw = embed_texts_if_warm(texts, trigger_warmup=True)
            else:
                from app.services.knowledge.sentence_transformer import embed_texts

                raw = embed_texts(texts)
            if raw is None:
                return None
            arr = raw.tolist() if hasattr(raw, "tolist") else list(raw)
            if not arr:
                return None
            return [[float(x) for x in vec] for vec in arr]
        except Exception as exc:
            logger.debug("Memory embeddings unavailable (falling back to FTS5): %s", exc)
            return None

    def _ensure_collection_sync(self) -> Any:
        if self._collection is not None:
            return self._collection

        with self._init_lock:
            if self._collection is not None:
                return self._collection

            ok, reason = check_chroma_dir_integrity(self._chroma_dir)
            if not ok:
                logger.warning("Chroma integrity guard failed (%s); quarantining.", reason)
                q_path = quarantine_chroma_dir(self._chroma_dir)
                if q_path is not None:
                    self._quarantined_paths.append(q_path)
                self._needs_rebuild = True

            self._chroma_dir.mkdir(parents=True, exist_ok=True)
            PersistentClient, ChromaSettings = _import_chromadb_safely(str(self._chroma_dir))

            try:
                self._client = PersistentClient(
                    path=str(self._chroma_dir),
                    settings=ChromaSettings(
                        anonymized_telemetry=False,
                        _env_file=None,
                    ),
                )
                self._collection = self._client.get_or_create_collection(
                    name=MEMORY_COLLECTION_NAME,
                    metadata=dict(BOUNDED_HNSW_METADATA),
                )
            except Exception as exc:
                logger.warning(
                    "ChromaDB PersistentClient load failed (%s); quarantining and recreating.",
                    exc,
                )
                self._client = None
                self._collection = None
                q_path = quarantine_chroma_dir(self._chroma_dir)
                if q_path is not None:
                    self._quarantined_paths.append(q_path)
                self._needs_rebuild = True
                self._chroma_dir.mkdir(parents=True, exist_ok=True)
                self._client = PersistentClient(
                    path=str(self._chroma_dir),
                    settings=ChromaSettings(
                        anonymized_telemetry=False,
                        _env_file=None,
                    ),
                )
                self._collection = self._client.get_or_create_collection(
                    name=MEMORY_COLLECTION_NAME,
                    metadata=dict(BOUNDED_HNSW_METADATA),
                )

            return self._collection

    def ensure_ready_sync(self) -> bool:
        """Initialize ChromaDB and run integrity checks. Returns True if ready."""
        if not self._enabled:
            return False
        try:
            self._ensure_collection_sync()
            return True
        except Exception as exc:
            logger.warning("MemoryVectorStore unavailable: %s", exc)
            return False

    async def upsert_note(
        self,
        *,
        note_id: str,
        title: str,
        body_md: str,
        notebook: str = "",
        tags: list[str] | None = None,
    ) -> bool:
        """Serialize note vector upsert behind the single asyncio.Lock."""
        if not self._enabled:
            return False
        doc_text = f"{title}\n\n{body_md}".strip()
        if not doc_text:
            return False

        async with self._write_lock:
            def _do_upsert() -> bool:
                embs = self._compute_embeddings([doc_text])
                if not embs:
                    return False
                col = self._ensure_collection_sync()
                col.upsert(
                    ids=[str(note_id)],
                    embeddings=embs,
                    documents=[doc_text[:8000]],
                    metadatas=[
                        {
                            "note_id": str(note_id),
                            "notebook": str(notebook or ""),
                            "tags": ",".join(tags or []),
                        }
                    ],
                )
                return True

            try:
                return await asyncio.to_thread(_do_upsert)
            except Exception as exc:
                logger.debug("Vector upsert skipped for note %s: %s", note_id, exc)
                return False

    async def delete_note(self, note_id: str) -> bool:
        """Serialize note vector deletion behind the single asyncio.Lock."""
        if not self._enabled:
            return False
        async with self._write_lock:
            def _do_delete() -> bool:
                col = self._ensure_collection_sync()
                col.delete(ids=[str(note_id)])
                return True

            try:
                return await asyncio.to_thread(_do_delete)
            except Exception as exc:
                logger.debug("Vector delete skipped for note %s: %s", note_id, exc)
                return False

    async def rebuild_from_notes(self, notes: list[dict[str, Any]]) -> int:
        """Rebuild all vectors from indexed notes under the write lock."""
        if not self._enabled or not notes:
            self._needs_rebuild = False
            return 0
        async with self._write_lock:
            def _do_rebuild() -> int:
                col = self._ensure_collection_sync()
                docs = [f"{n['title']}\n\n{n['body_md']}".strip() for n in notes]
                embs = self._compute_embeddings(docs)
                if not embs:
                    return 0
                ids = [str(n["id"]) for n in notes]
                metadatas = [
                    {
                        "note_id": str(n["id"]),
                        "notebook": str(n.get("notebook") or ""),
                        "tags": ",".join(n.get("tags") or []),
                    }
                    for n in notes
                ]
                col.upsert(
                    ids=ids,
                    embeddings=embs,
                    documents=[d[:8000] for d in docs],
                    metadatas=metadatas,
                )
                self._needs_rebuild = False
                return len(ids)

            try:
                return await asyncio.to_thread(_do_rebuild)
            except Exception as exc:
                logger.debug("Vector rebuild skipped: %s", exc)
                return 0

    def query_similar_sync(
        self,
        query: str,
        *,
        notebook: Optional[str] = None,
        limit: int = 30,
    ) -> list[tuple[str, float]]:
        """
        Return `[(note_id, cosine_distance), ...]` ordered by closest cosine distance,
        or `[]` when embeddings or ChromaDB are unavailable.
        """
        if not self._enabled or not (query or "").strip():
            return []
        try:
            embs = self._compute_embeddings([query.strip()])
            if not embs:
                return []
            col = self._ensure_collection_sync()
            total = col.count()
            if total == 0:
                return []
            n_results = max(1, min(int(limit), total))
            kwargs: dict[str, Any] = {
                "query_embeddings": embs,
                "n_results": n_results,
                "include": ["distances"],
            }
            if notebook is not None and notebook.strip() != "":
                kwargs["where"] = {"notebook": notebook.strip()}
            raw = col.query(**kwargs)
            ids = (raw.get("ids") or [[]])[0]
            distances = (raw.get("distances") or [[]])[0]
            return [(str(nid), float(dist)) for nid, dist in zip(ids, distances)]
        except Exception as exc:
            logger.debug("Vector query failed (falling back to FTS5): %s", exc)
            return []
