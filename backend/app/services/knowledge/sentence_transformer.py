import logging
import os
import threading
from typing import Any

from app.core.config import settings
from app.services.onnx_runtime import (
    DEFAULT_IDLE_TTL_SECONDS,
    IdleSessionEvictor,
    register_idle_evictor,
)

logger = logging.getLogger("opensolen.embeddings")

_embedding_evictor: IdleSessionEvictor[Any] = register_idle_evictor(
    IdleSessionEvictor(
        name="sentence-transformer-embeddings",
        ttl_seconds=DEFAULT_IDLE_TTL_SECONDS,
    )
)

_warm_lock = threading.Lock()
_warm_in_progress = False


def _enforce_offline_hf_env() -> None:
    """Guarantee local embedding loads never phone home to HuggingFace Hub."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")


def _load_sentence_transformer() -> Any:
    _enforce_offline_hf_env()
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(settings.embedding_model, local_files_only=True)


def is_model_loaded() -> bool:
    """Return True if the embedding model is currently warm in memory."""
    return _embedding_evictor.is_loaded


def get_model() -> Any:
    """
    Lazily load the SentenceTransformer embedding model on first use
    (thread-safe with 5-minute idle TTL eviction so idle RAM drops cleanly).
    """
    return _embedding_evictor.get_or_load(
        _load_sentence_transformer,
        key=settings.embedding_model,
    )


def warm_model_in_background() -> bool:
    """
    Start a single daemon thread to warm the local embedding model asynchronously
    so cold weight loading never freezes POST /api/chat/stream.
    Returns True if a new background warmup thread was started, False if already
    warm or already warming.
    """
    global _warm_in_progress
    if _embedding_evictor.is_loaded:
        return False
    with _warm_lock:
        if _embedding_evictor.is_loaded or _warm_in_progress:
            return False
        _warm_in_progress = True

    def _worker() -> None:
        global _warm_in_progress
        try:
            get_model()
        except Exception as exc:
            logger.debug("Background embedding warmup skipped/failed: %s", exc)
        finally:
            with _warm_lock:
                _warm_in_progress = False

    thread = threading.Thread(
        target=_worker,
        name="opensolen-embedding-warmup",
        daemon=True,
    )
    thread.start()
    return True


def evict_idle_model(now: float | None = None) -> bool:
    """Evict the embedding model if idle past the 5-minute TTL."""
    return _embedding_evictor.evict_if_idle(now=now)


def unload_model() -> bool:
    """Immediately release the cached embedding model."""
    return _embedding_evictor.evict_now()


def embed_texts(texts: list[str]):
    """Generate L2-normalized embeddings for a list of strings."""
    if not texts:
        return []
    model = get_model()
    return model.encode(
        texts,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )


def embed_texts_if_warm(texts: list[str], *, trigger_warmup: bool = True):
    """
    Non-blocking embedding helper for hot chat turns:
    - If the embedding model is already warm in memory, compute embeddings immediately.
    - If cold, return None immediately (zero blocking wait!) and optionally kick off
      a background daemon thread to warm the weights for subsequent turns.
    """
    if not texts:
        return []
    if not is_model_loaded():
        if trigger_warmup:
            warm_model_in_background()
        return None
    return embed_texts(texts)
