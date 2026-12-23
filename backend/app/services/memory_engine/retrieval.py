"""
Hybrid Reciprocal Rank Fusion (RRF) + 1-hop wikilink graph retrieval (SPEC_06).

- Pulls up to 30 candidates from `notes_fts` (weighted BM25) and up to 30
  candidates from ChromaDB cosine similarity when embeddings are available.
- Combines with RRF (`k=60`, `w_fts=1.0`, `w_vec=1.0`) + 1-hop wikilink graph
  boost (`w_graph=0.008`).
- Graceful Day-1 Fallback: when embeddings are unavailable or disabled, sets
  `w_vec=0.0` and seamlessly returns FTS5 BM25 ranked notes expanded with
  1-hop incoming/outgoing `note_links` neighbors.
"""

from __future__ import annotations

from typing import Any, Optional

from app.services.memory_engine.index_db import MemoryIndexDB
from app.services.memory_engine.vector_store import MemoryVectorStore

RRF_K = 60.0
W_FTS = 1.0
W_VEC = 1.0
W_GRAPH = 0.008
CANDIDATE_POOL_SIZE = 30


def hybrid_search_notes(
    *,
    index_db: MemoryIndexDB,
    vector_store: Optional[MemoryVectorStore],
    query: str,
    notebook: Optional[str] = None,
    tags: Optional[list[str]] = None,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Run hybrid RRF + 1-hop graph retrieval with graceful FTS5-only fallback."""
    clean_query = (query or "").strip()
    if not clean_query:
        return []

    max_results = max(1, min(int(limit), 50))
    clean_tags = {t.strip().lstrip("#").lower() for t in (tags or []) if str(t or "").strip()}

    # 1. FTS5 BM25 candidates (up to 30)
    fts_hits = index_db.search_fts(
        clean_query,
        notebook=notebook,
        tags=list(clean_tags) if clean_tags else None,
        limit=CANDIDATE_POOL_SIZE,
    )

    # 2. Optional ChromaDB vector candidates (up to 30)
    vec_hits: list[tuple[str, float]] = []
    if vector_store is not None:
        vec_hits = vector_store.query_similar_sync(
            clean_query,
            notebook=notebook,
            limit=CANDIDATE_POOL_SIZE,
        )

    w_vec = W_VEC if vec_hits else 0.0
    scores: dict[str, float] = {}
    notes_by_id: dict[str, dict[str, Any]] = {}

    for rank, note in enumerate(fts_hits, start=1):
        nid = note["id"]
        notes_by_id[nid] = note
        scores[nid] = scores.get(nid, 0.0) + (W_FTS / (RRF_K + rank))

    if w_vec > 0.0:
        for rank, (nid, _dist) in enumerate(vec_hits, start=1):
            note = notes_by_id.get(nid)
            if note is None:
                fetched = index_db.get_note_by_id(nid)
                if fetched is None:
                    continue
                if notebook is not None and notebook.strip() != "" and fetched["notebook"] != notebook.strip():
                    continue
                if clean_tags:
                    note_tags_lower = {t.lower() for t in fetched.get("tags") or []}
                    if not clean_tags.issubset(note_tags_lower):
                        continue
                notes_by_id[nid] = fetched
            scores[nid] = scores.get(nid, 0.0) + (w_vec / (RRF_K + rank))

    if not scores:
        return []

    # 3. 1-hop wikilink graph boost & neighbor expansion
    seed_ids = sorted(scores.keys(), key=lambda nid: scores[nid], reverse=True)[:10]
    neighbors_map = index_db.get_1hop_neighbors(seed_ids)

    for seed_id in seed_ids:
        for neighbor_id in neighbors_map.get(seed_id, set()):
            neighbor_note = notes_by_id.get(neighbor_id)
            if neighbor_note is None:
                fetched = index_db.get_note_by_id(neighbor_id)
                if fetched is None:
                    continue
                if notebook is not None and notebook.strip() != "" and fetched["notebook"] != notebook.strip():
                    continue
                if clean_tags:
                    note_tags_lower = {t.lower() for t in fetched.get("tags") or []}
                    if not clean_tags.issubset(note_tags_lower):
                        continue
                notes_by_id[neighbor_id] = fetched
            scores[neighbor_id] = scores.get(neighbor_id, 0.0) + W_GRAPH

    ranked_ids = sorted(
        scores.keys(),
        key=lambda nid: (-scores[nid], notes_by_id[nid].get("updated_at", "")),
    )[:max_results]

    output: list[dict[str, Any]] = []
    for nid in ranked_ids:
        item = dict(notes_by_id[nid])
        item["rrf_score"] = round(scores[nid], 6)
        item["retrieval_mode"] = "hybrid" if w_vec > 0.0 else "fts5_graph"
        output.append(item)
    return output
