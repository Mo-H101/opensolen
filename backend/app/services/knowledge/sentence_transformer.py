import os
from typing import Any

from app.core.config import settings
from app.services.onnx_runtime import (
    DEFAULT_IDLE_TTL_SECONDS,
    IdleSessionEvictor,
    register_idle_evictor,
)

_embedding_evictor: IdleSessionEvictor[Any] = register_idle_evictor(
    IdleSessionEvictor(
        name="sentence-transformer-embeddings",
        ttl_seconds=DEFAULT_IDLE_TTL_SECONDS,
    )
)


def _load_sentence_transformer() -> Any:
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(settings.embedding_model)


def get_model() -> Any:
    """
    Lazily load the SentenceTransformer embedding model on first use
    (thread-safe with 5-minute idle TTL eviction so idle RAM drops cleanly).
    """
    return _embedding_evictor.get_or_load(
        _load_sentence_transformer,
        key=settings.embedding_model,
    )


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
