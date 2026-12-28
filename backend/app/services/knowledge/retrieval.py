from typing import Any

from app.core.config import settings
from app.services.knowledge.sentence_transformer import embed_texts
from app.services.knowledge.vector_store import get_chunks_for_sources, search_chunks

# When Notebook or explicitly attached documents fit within this budget,
# inject all chunks in reading order (Gemini/NotebookLM-style) so multilingual
# queries (e.g. Persian/Arabic) and exact section lookups never miss.
DIRECT_CONTEXT_CHAR_BUDGET = 24000


def retrieve(
    query: str,
    limit: int | None = None,
    max_distance: float | None = None,
    source_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Retrieve relevant knowledge chunks for a query.

    - For explicitly scoped `source_ids` (Notebook permanent files or attached
      chat documents):
      1. If the total text fits within `DIRECT_CONTEXT_CHAR_BUDGET`, return all
         ordered chunks directly (100% recall across all languages).
      2. Otherwise run semantic vector search, falling back to top-K closest
         chunks if the distance cutoff filters out all matches (e.g., non-English
         queries against an English embedding model).
    - For unscoped global searches (`source_ids is None`), apply the standard
      `max_distance` cutoff.
    """
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        return []

    normalized_source_ids = (
        [str(sid).strip() for sid in source_ids if str(sid).strip()]
        if source_ids
        else None
    )

    if normalized_source_ids:
        all_chunks = get_chunks_for_sources(normalized_source_ids)
        present_sids = {
            str((c.get("metadata") or {}).get("source_id") or "")
            for c in all_chunks
        }
        missing_sids = [sid for sid in normalized_source_ids if sid not in present_sids]
        if missing_sids:
            from app.services.knowledge.ingestion import get_staged_chunks_for_source

            for sid in missing_sids:
                all_chunks.extend(get_staged_chunks_for_source(sid))
        if not all_chunks:
            return []
        total_chars = sum(len(c.get("text") or "") for c in all_chunks)
        if total_chars <= DIRECT_CONTEXT_CHAR_BUDGET:
            return all_chunks
        # If any requested sources are still indexing in ChromaDB in the background,
        # return leading chunks up to the direct context budget so the LLM can read immediately.
        if missing_sids:
            budgeted: list[dict[str, Any]] = []
            used_chars = 0
            for c in all_chunks:
                txt_len = len(c.get("text") or "")
                if budgeted and used_chars + txt_len > DIRECT_CONTEXT_CHAR_BUDGET:
                    break
                budgeted.append(c)
                used_chars += txt_len
            return budgeted

    if not normalized_source_ids:
        from app.services.personal_intelligence import is_trivial_smalltalk

        if is_trivial_smalltalk(cleaned_query):
            return []

    effective_limit = int(limit if limit is not None else settings.rag_top_k)
    effective_max_dist = float(
        max_distance if max_distance is not None else settings.rag_max_distance
    )

    try:
        from app.services.knowledge import sentence_transformer as _st_mod

        if embed_texts is _st_mod.embed_texts and not _st_mod.is_model_loaded():
            _st_mod.warm_model_in_background()
            if normalized_source_ids:
                from app.services.knowledge.ingestion import get_staged_chunks_for_source

                fallback_chunks: list[dict[str, Any]] = []
                used_chars = 0
                for sid in normalized_source_ids:
                    for c in get_staged_chunks_for_source(sid):
                        txt_len = len(c.get("text") or "")
                        if fallback_chunks and used_chars + txt_len > DIRECT_CONTEXT_CHAR_BUDGET:
                            break
                        fallback_chunks.append(c)
                        used_chars += txt_len
                if fallback_chunks:
                    return fallback_chunks
            return []
        embeddings = embed_texts([cleaned_query])
    except Exception:
        if normalized_source_ids:
            from app.services.knowledge.ingestion import get_staged_chunks_for_source

            fallback_chunks: list[dict[str, Any]] = []
            used_chars = 0
            for sid in normalized_source_ids:
                for c in get_staged_chunks_for_source(sid):
                    txt_len = len(c.get("text") or "")
                    if fallback_chunks and used_chars + txt_len > DIRECT_CONTEXT_CHAR_BUDGET:
                        break
                    fallback_chunks.append(c)
                    used_chars += txt_len
            return fallback_chunks
        return []

    if len(embeddings) == 0:
        return []

    results = search_chunks(
        embedding=embeddings[0],
        limit=effective_limit,
        source_ids=normalized_source_ids,
    )

    documents = (results.get("documents") or [[]])[0]
    metadatas = (results.get("metadatas") or [[]])[0]
    distances = (results.get("distances") or [[]])[0]

    filtered: list[dict[str, Any]] = []
    unfiltered: list[dict[str, Any]] = []
    for document, metadata, distance in zip(documents, metadatas, distances):
        entry = {
            "text": document,
            "metadata": metadata or {},
            "distance": float(distance) if distance is not None else 0.0,
        }
        unfiltered.append(entry)
        if distance is None or float(distance) <= effective_max_dist:
            filtered.append(entry)

    if filtered:
        return filtered

    # For explicitly scoped Notebook/attached sources, never drop to empty
    # when the embedding model gives high distance (e.g., Persian/Arabic queries)
    if normalized_source_ids and unfiltered:
        return unfiltered

    return []
