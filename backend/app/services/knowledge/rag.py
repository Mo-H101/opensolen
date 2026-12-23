import asyncio
from typing import Any

from app.services.knowledge.context_builder import build_context
from app.services.knowledge.retrieval import retrieve


def build_rag_context(
    query: str,
    *,
    source_ids: list[str] | None = None,
    top_k: int | None = None,
    max_distance: float | None = None,
) -> dict[str, Any]:
    """
    Retrieve relevant document chunks and return both the formatted context
    string and aggregated source citations (`source_id`, `display_name`,
    `pages`, `chunks`).
    """
    chunks = retrieve(
        query=query,
        limit=top_k,
        max_distance=max_distance,
        source_ids=source_ids,
    )
    context = build_context(chunks)

    grouped: dict[str, dict[str, Any]] = {}
    for chunk in chunks:
        metadata = chunk.get("metadata") or {}
        sid = str(metadata.get("source_id") or "")
        if not sid:
            continue
        entry = grouped.get(sid)
        if entry is None:
            entry = {
                "source_id": sid,
                "display_name": str(metadata.get("source_name") or "Unknown"),
                "pages": set(),
                "chunks": 0,
            }
            grouped[sid] = entry
        page = metadata.get("page")
        if page is not None:
            try:
                entry["pages"].add(int(page))
            except (TypeError, ValueError):
                pass
        entry["chunks"] += 1

    sources = [
        {
            "source_id": item["source_id"],
            "display_name": item["display_name"],
            "pages": sorted(item["pages"]),
            "chunks": item["chunks"],
        }
        for item in grouped.values()
    ]

    return {
        "context": context,
        "sources": sources,
    }


async def abuild_rag_context(
    query: str,
    *,
    source_ids: list[str] | None = None,
    top_k: int | None = None,
    max_distance: float | None = None,
) -> dict[str, Any]:
    """Non-blocking wrapper around `build_rag_context` via `asyncio.to_thread`."""
    return await asyncio.to_thread(
        build_rag_context,
        query,
        source_ids=source_ids,
        top_k=top_k,
        max_distance=max_distance,
    )
