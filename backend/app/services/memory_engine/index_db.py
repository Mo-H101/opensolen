"""
Derived, rebuildable SQLite `memory_index.db` with Persian-normalized FTS5 (SPEC_06).

Strictly separate from `opensolen.db`. Can be deleted and rebuilt from `.md` files at any time.
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any, Optional

from app.database.sqlite_tuning import open_tuned_sqlite_connection
from app.services.memory_engine.frontmatter import ParsedNote
from app.services.memory_engine.normalize import build_fts5_query, normalize_for_fts
from app.services.memory_engine.parser import ExtractedLink


class MemoryIndexDB:
    """SQLite derived index for Markdown memories, tags, wikilinks, and FTS5."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path).resolve()
        self._initialized = False

    @property
    def db_path(self) -> Path:
        return self._db_path

    def connect(self) -> sqlite3.Connection:
        return open_tuned_sqlite_connection(self._db_path, initialize_fresh=False)

    def init_schema(self) -> None:
        conn = open_tuned_sqlite_connection(self._db_path, initialize_fresh=True)
        try:

            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id TEXT PRIMARY KEY,
                    permalink TEXT NOT NULL UNIQUE,
                    rel_path TEXT NOT NULL UNIQUE,
                    notebook TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    note_type TEXT NOT NULL DEFAULT 'note',
                    custom_meta_json TEXT NOT NULL DEFAULT '{}',
                    body_md TEXT NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_notes_notebook_updated
                    ON notes(notebook, updated_at DESC);

                CREATE TABLE IF NOT EXISTS note_tags (
                    note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    tag TEXT NOT NULL,
                    PRIMARY KEY(note_id, tag)
                );

                CREATE INDEX IF NOT EXISTS idx_note_tags_tag
                    ON note_tags(tag);

                CREATE TABLE IF NOT EXISTS note_links (
                    source_note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    target_raw TEXT NOT NULL,
                    target_heading TEXT NOT NULL DEFAULT '',
                    target_alias TEXT NOT NULL DEFAULT '',
                    relation_type TEXT NOT NULL DEFAULT 'links_to',
                    is_embed INTEGER NOT NULL DEFAULT 0,
                    target_note_id TEXT REFERENCES notes(id) ON DELETE SET NULL,
                    PRIMARY KEY(source_note_id, target_raw, target_heading, relation_type)
                );

                CREATE INDEX IF NOT EXISTS idx_note_links_target
                    ON note_links(target_note_id);

                CREATE INDEX IF NOT EXISTS idx_note_links_raw
                    ON note_links(target_raw);

                CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
                    note_id UNINDEXED,
                    notebook UNINDEXED,
                    title,
                    aliases,
                    tags,
                    body,
                    tokenize = "unicode61 remove_diacritics 2"
                );
                """
            )
            conn.commit()
            self._initialized = True
        finally:
            conn.close()

    def ensure_initialized(self) -> None:
        if not self._initialized or not self._db_path.exists():
            self.init_schema()

    def _build_lookup_map(self, conn: sqlite3.Connection) -> dict[str, str]:
        """Map lowercased permalink, rel_path (with/without .md), title, and aliases -> note_id."""
        lookup: dict[str, str] = {}
        rows = conn.execute("SELECT id, permalink, rel_path, title, aliases_json FROM notes").fetchall()
        for row in rows:
            nid = str(row["id"])
            permalink = str(row["permalink"] or "").strip()
            rel_path = str(row["rel_path"] or "").strip()
            title = str(row["title"] or "").strip()

            for candidate in (
                permalink,
                rel_path,
                rel_path[:-3] if rel_path.lower().endswith(".md") else rel_path,
                title,
            ):
                key = candidate.strip().lower()
                if key:
                    lookup.setdefault(key, nid)
                norm_key = normalize_for_fts(candidate).lower()
                if norm_key:
                    lookup.setdefault(norm_key, nid)

            try:
                aliases = json.loads(row["aliases_json"] or "[]")
            except json.JSONDecodeError:
                aliases = []
            if isinstance(aliases, list):
                for alias in aliases:
                    akey = str(alias or "").strip().lower()
                    if akey:
                        lookup.setdefault(akey, nid)
                    norm_a = normalize_for_fts(str(alias or "")).lower()
                    if norm_a:
                        lookup.setdefault(norm_a, nid)
        return lookup

    def _resolve_target_id(self, target_raw: str, lookup: dict[str, str]) -> Optional[str]:
        raw = (target_raw or "").strip().replace("\\", "/").lstrip("/")
        if not raw:
            return None
        candidates = [
            raw.lower(),
            raw[:-3].lower() if raw.lower().endswith(".md") else raw.lower(),
            normalize_for_fts(raw).lower(),
        ]
        for c in candidates:
            if c in lookup:
                return lookup[c]
        return None

    def upsert_note(
        self,
        *,
        parsed: ParsedNote,
        rel_path: str,
        mtime_ns: int,
        size_bytes: int,
        sha256: str,
        inline_tags: list[str],
        links: list[ExtractedLink],
    ) -> str:
        """
        Insert or update a note in `notes`, `note_tags`, `note_links`, and `notes_fts`,
        and resolve any pending forward references pointing to this note.
        """
        self.ensure_initialized()
        rel_norm = rel_path.replace("\\", "/").lstrip("/")

        # Merge frontmatter tags + inline body tags (preserving order, case-insensitive dedupe)
        merged_tags: list[str] = []
        seen_tags: set[str] = set()
        for t in list(parsed.tags) + list(inline_tags):
            clean = str(t or "").strip().lstrip("#")
            if clean and clean.lower() not in seen_tags:
                seen_tags.add(clean.lower())
                merged_tags.append(clean)

        aliases_json = json.dumps(parsed.aliases, ensure_ascii=False)
        custom_meta_json = json.dumps(parsed.custom_meta, ensure_ascii=False)

        conn = self.connect()
        try:
            # Reuse existing id if rel_path already indexed and frontmatter didn't pin another id
            existing_by_path = conn.execute(
                "SELECT id FROM notes WHERE rel_path = ?",
                (rel_norm,),
            ).fetchone()
            note_id = parsed.id
            if existing_by_path is not None and str(existing_by_path["id"]) != note_id:
                old_id = str(existing_by_path["id"])
                conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (old_id,))
                conn.execute("DELETE FROM notes WHERE id = ?", (old_id,))

            # Ensure permalink uniqueness if another note owns the same permalink
            permalink = parsed.permalink
            conflict = conn.execute(
                "SELECT id FROM notes WHERE permalink = ? AND id != ?",
                (permalink, note_id),
            ).fetchone()
            if conflict is not None:
                permalink = f"{permalink}-{note_id[:8]}"

            conn.execute(
                """
                INSERT INTO notes (
                    id, permalink, rel_path, notebook, title, aliases_json,
                    note_type, custom_meta_json, body_md, mtime_ns, size_bytes,
                    sha256, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    permalink = excluded.permalink,
                    rel_path = excluded.rel_path,
                    notebook = excluded.notebook,
                    title = excluded.title,
                    aliases_json = excluded.aliases_json,
                    note_type = excluded.note_type,
                    custom_meta_json = excluded.custom_meta_json,
                    body_md = excluded.body_md,
                    mtime_ns = excluded.mtime_ns,
                    size_bytes = excluded.size_bytes,
                    sha256 = excluded.sha256,
                    created_at = excluded.created_at,
                    updated_at = excluded.updated_at
                """,
                (
                    note_id,
                    permalink,
                    rel_norm,
                    parsed.notebook,
                    parsed.title,
                    aliases_json,
                    parsed.note_type,
                    custom_meta_json,
                    parsed.body_md,
                    int(mtime_ns),
                    int(size_bytes),
                    sha256,
                    parsed.created_at,
                    parsed.updated_at,
                ),
            )

            # Replace tags
            conn.execute("DELETE FROM note_tags WHERE note_id = ?", (note_id,))
            if merged_tags:
                conn.executemany(
                    "INSERT OR IGNORE INTO note_tags (note_id, tag) VALUES (?, ?)",
                    [(note_id, tag) for tag in merged_tags],
                )

            # Replace outgoing links (honor bm_parse_semantics: false -> graph-silent)
            conn.execute("DELETE FROM note_links WHERE source_note_id = ?", (note_id,))
            lookup = self._build_lookup_map(conn)
            if parsed.parse_semantics and links:
                link_rows = []
                for link in links:
                    target_id = self._resolve_target_id(link.target_raw, lookup)
                    link_rows.append(
                        (
                            note_id,
                            link.target_raw,
                            link.target_heading,
                            link.target_alias,
                            link.relation_type,
                            1 if link.is_embed else 0,
                            target_id,
                        )
                    )
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO note_links (
                        source_note_id, target_raw, target_heading, target_alias,
                        relation_type, is_embed, target_note_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    link_rows,
                )

            # Update FTS5 with Persian/Arabic-normalized text (raw ZWNJ untouched in notes.body_md)
            conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
            conn.execute(
                """
                INSERT INTO notes_fts (note_id, notebook, title, aliases, tags, body)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    note_id,
                    parsed.notebook,
                    normalize_for_fts(parsed.title),
                    normalize_for_fts(" ".join(parsed.aliases)),
                    normalize_for_fts(" ".join(merged_tags)),
                    normalize_for_fts(parsed.body_md),
                ),
            )

            # Resolve any forward references across existing notes that now match
            self._resolve_forward_links_in_tx(conn, lookup)
            conn.commit()
            return note_id
        finally:
            conn.close()

    def _resolve_forward_links_in_tx(
        self,
        conn: sqlite3.Connection,
        lookup: Optional[dict[str, str]] = None,
    ) -> int:
        if lookup is None:
            lookup = self._build_lookup_map(conn)
        unresolved = conn.execute(
            """
            SELECT source_note_id, target_raw, target_heading, relation_type
            FROM note_links
            WHERE target_note_id IS NULL
            """
        ).fetchall()
        updated = 0
        for row in unresolved:
            target_id = self._resolve_target_id(str(row["target_raw"]), lookup)
            if target_id is not None:
                conn.execute(
                    """
                    UPDATE note_links
                    SET target_note_id = ?
                    WHERE source_note_id = ?
                      AND target_raw = ?
                      AND target_heading = ?
                      AND relation_type = ?
                    """,
                    (
                        target_id,
                        row["source_note_id"],
                        row["target_raw"],
                        row["target_heading"],
                        row["relation_type"],
                    ),
                )
                updated += 1
        return updated

    def resolve_all_links(self) -> int:
        self.ensure_initialized()
        conn = self.connect()
        try:
            updated = self._resolve_forward_links_in_tx(conn)
            conn.commit()
            return updated
        finally:
            conn.close()

    def delete_note_by_rel_path(self, rel_path: str) -> Optional[str]:
        self.ensure_initialized()
        rel_norm = rel_path.replace("\\", "/").lstrip("/")
        conn = self.connect()
        try:
            row = conn.execute("SELECT id FROM notes WHERE rel_path = ?", (rel_norm,)).fetchone()
            if row is None:
                return None
            note_id = str(row["id"])
            conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
            conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            conn.commit()
            return note_id
        finally:
            conn.close()

    def get_sync_manifest(self) -> dict[str, tuple[str, int, int, str]]:
        """Return `{rel_path: (id, mtime_ns, size_bytes, sha256)}` for incremental sync."""
        self.ensure_initialized()
        conn = self.connect()
        try:
            rows = conn.execute(
                "SELECT id, rel_path, mtime_ns, size_bytes, sha256 FROM notes"
            ).fetchall()
            return {
                str(r["rel_path"]): (
                    str(r["id"]),
                    int(r["mtime_ns"]),
                    int(r["size_bytes"]),
                    str(r["sha256"]),
                )
                for r in rows
            }
        finally:
            conn.close()

    def _hydrate_note(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        note_id = str(row["id"])
        tag_rows = conn.execute(
            "SELECT tag FROM note_tags WHERE note_id = ? ORDER BY tag ASC",
            (note_id,),
        ).fetchall()
        try:
            aliases = json.loads(row["aliases_json"] or "[]")
        except json.JSONDecodeError:
            aliases = []
        try:
            custom_meta = json.loads(row["custom_meta_json"] or "{}")
        except json.JSONDecodeError:
            custom_meta = {}
        return {
            "id": note_id,
            "permalink": str(row["permalink"]),
            "rel_path": str(row["rel_path"]),
            "notebook": str(row["notebook"] or ""),
            "title": str(row["title"]),
            "aliases": aliases if isinstance(aliases, list) else [],
            "note_type": str(row["note_type"] or "note"),
            "custom_meta": custom_meta if isinstance(custom_meta, dict) else {},
            "body_md": str(row["body_md"] or ""),
            "tags": [str(t["tag"]) for t in tag_rows],
            "mtime_ns": int(row["mtime_ns"]),
            "size_bytes": int(row["size_bytes"]),
            "sha256": str(row["sha256"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def list_all_notes(self, *, notebook: Optional[str] = None) -> list[dict[str, Any]]:
        self.ensure_initialized()
        conn = self.connect()
        try:
            if notebook is not None:
                rows = conn.execute(
                    "SELECT * FROM notes WHERE notebook = ? ORDER BY updated_at DESC",
                    (notebook.strip(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM notes ORDER BY updated_at DESC"
                ).fetchall()
            return [self._hydrate_note(conn, r) for r in rows]
        finally:
            conn.close()

    def count_notes(self) -> int:
        self.ensure_initialized()
        conn = self.connect()
        try:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM notes").fetchone()
            return int(row["cnt"]) if row else 0
        finally:
            conn.close()

    def get_note_by_id(self, note_id: str) -> Optional[dict[str, Any]]:
        self.ensure_initialized()
        conn = self.connect()
        try:
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
            return self._hydrate_note(conn, row) if row is not None else None
        finally:
            conn.close()

    def get_note_by_identifier(self, identifier: str) -> Optional[dict[str, Any]]:
        """Look up a note by id, permalink, rel_path, title (case-insensitive), or alias."""
        self.ensure_initialized()
        raw = (identifier or "").strip()
        if not raw:
            return None
        cleaned = raw.replace("\\", "/").lstrip("/")
        no_ext = cleaned[:-3] if cleaned.lower().endswith(".md") else cleaned

        conn = self.connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM notes
                WHERE id = ?
                   OR lower(permalink) = lower(?)
                   OR lower(permalink) = lower(?)
                   OR lower(rel_path) = lower(?)
                   OR lower(rel_path) = lower(?)
                   OR lower(title) = lower(?)
                LIMIT 1
                """,
                (raw, cleaned, no_ext, cleaned, f"{no_ext}.md", raw),
            ).fetchone()
            if row is not None:
                return self._hydrate_note(conn, row)

            # Fallback: alias or normalized title match
            norm_target = normalize_for_fts(raw).lower()
            all_rows = conn.execute("SELECT * FROM notes").fetchall()
            for r in all_rows:
                if normalize_for_fts(str(r["title"])).lower() == norm_target:
                    return self._hydrate_note(conn, r)
                try:
                    aliases = json.loads(r["aliases_json"] or "[]")
                except json.JSONDecodeError:
                    aliases = []
                for alias in aliases:
                    a_str = str(alias or "").strip()
                    if a_str.lower() == raw.lower() or normalize_for_fts(a_str).lower() == norm_target:
                        return self._hydrate_note(conn, r)
            return None
        finally:
            conn.close()

    def search_fts(
        self,
        query: str,
        *,
        notebook: Optional[str] = None,
        tags: Optional[list[str]] = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        """
        Full-text search using weighted BM25:
        `bm25(notes_fts, 0.0, 0.0, 6.0, 4.0, 3.0, 1.0)`.
        """
        self.ensure_initialized()
        fts_expr = build_fts5_query(query)
        if not fts_expr:
            return []

        params: list[Any] = [fts_expr]
        where_clauses = ["notes_fts MATCH ?"]

        if notebook is not None and notebook.strip() != "":
            where_clauses.append("n.notebook = ?")
            params.append(notebook.strip())

        clean_tags = [t.strip().lstrip("#").lower() for t in (tags or []) if str(t or "").strip()]
        for tag in clean_tags:
            where_clauses.append(
                "EXISTS (SELECT 1 FROM note_tags nt WHERE nt.note_id = n.id AND lower(nt.tag) = ?)"
            )
            params.append(tag)

        params.append(max(1, int(limit)))
        sql = f"""
            SELECT
                n.*,
                bm25(notes_fts, 0.0, 0.0, 6.0, 4.0, 3.0, 1.0) AS bm25_score
            FROM notes_fts
            JOIN notes n ON n.id = notes_fts.note_id
            WHERE {' AND '.join(where_clauses)}
            ORDER BY bm25_score ASC
            LIMIT ?
        """

        conn = self.connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            results: list[dict[str, Any]] = []
            for r in rows:
                note = self._hydrate_note(conn, r)
                note["bm25_score"] = float(r["bm25_score"])
                results.append(note)
            return results
        finally:
            conn.close()

    def get_1hop_neighbors(self, note_ids: list[str]) -> dict[str, set[str]]:
        """Return `{seed_id: set_of_1hop_neighbor_note_ids}` (both outgoing and incoming)."""
        self.ensure_initialized()
        clean_ids = [str(nid) for nid in note_ids if str(nid).strip()]
        if not clean_ids:
            return {}

        placeholders = ",".join("?" for _ in clean_ids)
        conn = self.connect()
        try:
            neighbors: dict[str, set[str]] = {nid: set() for nid in clean_ids}
            out_rows = conn.execute(
                f"""
                SELECT source_note_id, target_note_id
                FROM note_links
                WHERE source_note_id IN ({placeholders})
                  AND target_note_id IS NOT NULL
                """,
                clean_ids,
            ).fetchall()
            for r in out_rows:
                src = str(r["source_note_id"])
                tgt = str(r["target_note_id"])
                if tgt != src:
                    neighbors[src].add(tgt)

            in_rows = conn.execute(
                f"""
                SELECT source_note_id, target_note_id
                FROM note_links
                WHERE target_note_id IN ({placeholders})
                """,
                clean_ids,
            ).fetchall()
            for r in in_rows:
                src = str(r["source_note_id"])
                tgt = str(r["target_note_id"])
                if src != tgt:
                    neighbors[tgt].add(src)
            return neighbors
        finally:
            conn.close()

    def get_note_links(self, note_id: str, *, depth: int = 1) -> dict[str, Any]:
        """Return outgoing and incoming links for `note_id`, optionally expanding to 2 hops."""
        self.ensure_initialized()
        hop_depth = 2 if int(depth) >= 2 else 1
        conn = self.connect()
        try:
            def _fetch_direct(nid: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
                out_rows = conn.execute(
                    """
                    SELECT
                        l.target_raw, l.target_heading, l.target_alias,
                        l.relation_type, l.is_embed, l.target_note_id,
                        n.title AS target_title, n.permalink AS target_permalink, n.rel_path AS target_rel_path
                    FROM note_links l
                    LEFT JOIN notes n ON n.id = l.target_note_id
                    WHERE l.source_note_id = ?
                    ORDER BY l.target_raw ASC
                    """,
                    (nid,),
                ).fetchall()
                outgoing = [
                    {
                        "target_raw": str(r["target_raw"]),
                        "target_heading": str(r["target_heading"] or ""),
                        "target_alias": str(r["target_alias"] or ""),
                        "relation_type": str(r["relation_type"] or "links_to"),
                        "is_embed": bool(r["is_embed"]),
                        "target_note_id": r["target_note_id"],
                        "resolved": r["target_note_id"] is not None,
                        "target_title": r["target_title"],
                        "target_permalink": r["target_permalink"],
                        "target_rel_path": r["target_rel_path"],
                    }
                    for r in out_rows
                ]

                in_rows = conn.execute(
                    """
                    SELECT
                        l.source_note_id, l.target_raw, l.target_heading,
                        l.relation_type, l.is_embed,
                        n.title AS source_title, n.permalink AS source_permalink, n.rel_path AS source_rel_path
                    FROM note_links l
                    JOIN notes n ON n.id = l.source_note_id
                    WHERE l.target_note_id = ?
                    ORDER BY n.title ASC
                    """,
                    (nid,),
                ).fetchall()
                incoming = [
                    {
                        "source_note_id": str(r["source_note_id"]),
                        "source_title": str(r["source_title"]),
                        "source_permalink": str(r["source_permalink"]),
                        "source_rel_path": str(r["source_rel_path"]),
                        "relation_type": str(r["relation_type"] or "links_to"),
                        "target_heading": str(r["target_heading"] or ""),
                        "is_embed": bool(r["is_embed"]),
                    }
                    for r in in_rows
                ]
                return outgoing, incoming

            outgoing_1, incoming_1 = _fetch_direct(note_id)
            result: dict[str, Any] = {
                "note_id": note_id,
                "depth": hop_depth,
                "outgoing": outgoing_1,
                "incoming": incoming_1,
            }

            if hop_depth == 2:
                first_hop_ids: set[str] = set()
                for item in outgoing_1:
                    if item["target_note_id"] and item["target_note_id"] != note_id:
                        first_hop_ids.add(str(item["target_note_id"]))
                for item in incoming_1:
                    if item["source_note_id"] != note_id:
                        first_hop_ids.add(str(item["source_note_id"]))

                second_hop: list[dict[str, Any]] = []
                seen_second: set[str] = {note_id} | first_hop_ids
                for hop_id in sorted(first_hop_ids):
                    hop_out, hop_in = _fetch_direct(hop_id)
                    for item in hop_out:
                        tid = item["target_note_id"]
                        if tid and tid not in seen_second:
                            seen_second.add(tid)
                            second_hop.append(
                                {
                                    "via_note_id": hop_id,
                                    "direction": "outgoing",
                                    "note_id": tid,
                                    "title": item["target_title"],
                                    "permalink": item["target_permalink"],
                                    "rel_path": item["target_rel_path"],
                                    "relation_type": item["relation_type"],
                                }
                            )
                    for item in hop_in:
                        sid = item["source_note_id"]
                        if sid and sid not in seen_second:
                            seen_second.add(sid)
                            second_hop.append(
                                {
                                    "via_note_id": hop_id,
                                    "direction": "incoming",
                                    "note_id": sid,
                                    "title": item["source_title"],
                                    "permalink": item["source_permalink"],
                                    "rel_path": item["source_rel_path"],
                                    "relation_type": item["relation_type"],
                                }
                            )
                result["second_hop"] = second_hop

            return result
        finally:
            conn.close()
