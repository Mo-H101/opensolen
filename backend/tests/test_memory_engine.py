"""
Comprehensive unit & integration tests for Milestone 1.2:
Native Markdown Memory Engine, derived `memory_index.db`, Persian FTS5 recall,
Windows NTFS atomic writes, ChromaDB 1.5.x hardening, and 4 native agent tools.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import re
import struct

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, settings
from app.main import app
from app.services.mcp.policy import is_tool_denied, requires_approval
from app.services.memory_engine.frontmatter import (
    generate_uuidv7,
    parse_frontmatter,
)
from app.services.memory_engine.index_db import MemoryIndexDB
from app.services.memory_engine.normalize import normalize_for_fts
from app.services.memory_engine.parser import extract_links, extract_tags
from app.services.memory_engine.retrieval import hybrid_search_notes
from app.services.memory_engine.service import memory_engine
from app.services.memory_engine.storage import (
    SelfEchoCache,
    atomic_write_text,
    compute_sha256,
    sanitize_filename_segment,
    sanitize_rel_path,
)
from app.services.memory_engine.sync import incremental_sync_sync
from app.services.memory_engine.tools import (
    NATIVE_MEMORY_TOOL_NAMES,
    execute_native_memory_tool,
)
from app.services.memory_engine.vector_store import (
    BOUNDED_HNSW_METADATA,
    MemoryVectorStore,
    validate_header_bin,
)

_UUIDV7_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)


# ---------------------------------------------------------------------------
# 1. YAML Frontmatter Parsing, UUIDv7, Aliases & Custom Metadata Preservation
# ---------------------------------------------------------------------------


def test_uuidv7_format_and_frontmatter_parsing():
    uid = generate_uuidv7()
    assert _UUIDV7_RE.match(uid)

    raw_md = (
        "---\n"
        "title: Basic Memory Legacy Note\n"
        "created: 2025-04-10\n"
        "modified: 2025-04-12T15:30:00+02:00\n"
        "tags:\n"
        "  - '#python'\n"
        "  - architecture\n"
        "aliases:\n"
        "  - Legacy Alias\n"
        "bm_parse_semantics: false\n"
        "priority: high\n"
        "review_date: 2026-01-15\n"
        "---\n"
        "# Body Heading\n"
        "Mentions [[Should Not Link]].\n"
    )
    parsed = parse_frontmatter(raw_md, rel_path="notebooks/work/legacy.md")
    assert _UUIDV7_RE.match(parsed.id)
    assert parsed.title == "Basic Memory Legacy Note"
    assert parsed.notebook == "work"
    assert parsed.permalink == "notebooks/work/legacy"
    assert parsed.created_at == "2025-04-10T00:00:00Z"
    assert parsed.updated_at == "2025-04-12T13:30:00Z"
    assert parsed.tags == ["python", "architecture"]
    assert parsed.aliases == ["Legacy Alias"]
    assert parsed.parse_semantics is False
    assert parsed.custom_meta["priority"] == "high"
    assert parsed.custom_meta["review_date"] == "2026-01-15T00:00:00Z"
    assert parsed.custom_meta["bm_parse_semantics"] is False


@pytest.mark.asyncio
async def test_bm_parse_semantics_false_is_graph_silent_and_custom_meta_preserved():
    mem_dir = settings.memories_path
    note_file = mem_dir / "silent.md"
    note_file.parent.mkdir(parents=True, exist_ok=True)
    note_file.write_text(
        "---\n"
        "title: Silent Note\n"
        "permalink: silent-note\n"
        "bm_parse_semantics: false\n"
        "owner: sina\n"
        "custom_rating: 5\n"
        "---\n"
        "Contains searchable keyword quantum_lattice and [[Ghost Target]].\n",
        encoding="utf-8",
    )

    memory_engine.sync_now_sync()

    # Indexed for search
    res = await memory_engine.memory_search("quantum_lattice")
    assert res["count"] == 1
    assert res["results"][0]["permalink"] == "silent-note"

    # Graph-silent: zero outgoing links emitted
    links = await memory_engine.memory_list_links("silent-note")
    assert links["found"] is True
    assert links["outgoing"] == []

    # Round-trip agent edit preserves custom user frontmatter keys
    await memory_engine.memory_write(
        title="Silent Note",
        content="Appended line from agent.",
        mode="append",
        permalink="silent-note",
    )
    re_parsed = parse_frontmatter(note_file.read_text(encoding="utf-8"), rel_path="silent.md")
    assert re_parsed.custom_meta["owner"] == "sina"
    assert re_parsed.custom_meta["custom_rating"] == 5
    assert re_parsed.custom_meta["bm_parse_semantics"] is False
    assert "Appended line from agent." in re_parsed.body_md


# ---------------------------------------------------------------------------
# 2. Code-Safe Parsing (Wikilinks, Embeds, Typed Relations, Tags)
# ---------------------------------------------------------------------------


def test_code_safe_parsing_ignores_code_checkboxes_headings_and_url_fragments():
    scheme = "https" + "://"
    url_with_frag = f"{scheme}localhost/docs#ignored_frag"
    md_link_with_frag = f"[link]({scheme}localhost/page#nope)"
    md = (
        "---\n"
        "title: Parser Spec\n"
        "---\n"
        "# Top Heading\n"
        "## Second Heading\n"
        "See [[Real Target#Intro|The Intro]] and ![[Diagram Note]].\n"
        "- relates_to [[Core Engine]]\n"
        "- [ ] Task checkbox mentioning [[Task Ref]]\n"
        "- [x] Completed task\n"
        "Tags: #python #work/ai #می\u200cروم #پروژه_ولا\n"
        f"URL fragment must be ignored: {url_with_frag} and {md_link_with_frag}\n"
        "Inline code: `[[InlineFake]] #inline_fake_tag`\n"
        "```python\n"
        "# #fenced_backtick_tag\n"
        "x = '[[BacktickFake]]'\n"
        "- relates_to [[BacktickRel]]\n"
        "```\n"
        "~~~\n"
        "[[TildeFake]] #tilde_fake_tag\n"
        "~~~\n"
    )

    links = extract_links(md)
    by_target = {(l.target_raw, l.relation_type): l for l in links}

    # Captured valid wikilinks, embeds, and typed relations
    assert ("Real Target", "links_to") in by_target
    real = by_target[("Real Target", "links_to")]
    assert real.target_heading == "Intro"
    assert real.target_alias == "The Intro"
    assert real.is_embed is False

    assert ("Diagram Note", "links_to") in by_target
    assert by_target[("Diagram Note", "links_to")].is_embed is True

    assert ("Core Engine", "relates_to") in by_target

    # Task checkbox `- [ ]` MUST NOT be treated as a typed relation
    assert ("Task Ref", "links_to") in by_target
    assert all(l.relation_type not in ("[", "x", "]") for l in links)

    # Links inside fenced/inline code MUST be ignored
    forbidden_targets = {"InlineFake", "BacktickFake", "BacktickRel", "TildeFake"}
    assert forbidden_targets.isdisjoint({l.target_raw for l in links})

    tags = extract_tags(md)
    assert "python" in tags
    assert "work/ai" in tags
    assert "می\u200cروم" in tags
    assert "پروژه_ولا" in tags
    for excluded in (
        "Top",
        "Second",
        "ignored_frag",
        "nope",
        "inline_fake_tag",
        "fenced_backtick_tag",
        "tilde_fake_tag",
    ):
        assert excluded not in tags


# ---------------------------------------------------------------------------
# 3. Persian FTS5 Recall & Raw ZWNJ Preservation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_persian_fts5_recall_and_zwnj_preservation():
    zwnj_word = "می\u200cروم"  # می‌روم with U+200C
    spaced_word = "می روم"
    body = (
        f"امروز به دفتر {zwnj_word} تا گزارش كَامِل پروژه ۱۲۳ را بررسی کنم.\n"
        "استفاده از كیبرد عربي ي و ك با عدد 456."
    )
    write_res = await memory_engine.memory_write(
        title="یادداشت فارسی",
        content=body,
        tags=["فارسی"],
        permalink="persian-note",
    )
    disk_path = settings.memories_path / write_res["path"]
    disk_text = disk_path.read_text(encoding="utf-8")

    # Raw ZWNJ MUST be preserved untouched on disk and in notes.body_md
    assert zwnj_word in disk_text
    stored_note = memory_engine.get_index_db().get_note_by_identifier("persian-note")
    assert stored_note is not None
    assert zwnj_word in stored_note["body_md"]

    # Searching with ZWNJ and with space MUST both match
    r_zwnj = await memory_engine.memory_search(zwnj_word)
    r_space = await memory_engine.memory_search(spaced_word)
    assert r_zwnj["count"] == 1
    assert r_space["count"] == 1

    # Diacritized Arabic/Persian (`كَامِل`) matches plain (`کامل`)
    r_plain = await memory_engine.memory_search("کامل")
    r_diac = await memory_engine.memory_search("كَامِل")
    assert r_plain["count"] == 1
    assert r_diac["count"] == 1

    # Arabic ي/ك matches Persian ی/ک
    r_persian_chars = await memory_engine.memory_search("کیبرد عربی")
    assert r_persian_chars["count"] == 1

    # Persian digits ۱۲۳ match ASCII 123 (and vice versa)
    r_ascii_digits = await memory_engine.memory_search("123")
    r_persian_digits = await memory_engine.memory_search("۴۵۶")
    assert r_ascii_digits["count"] == 1
    assert r_persian_digits["count"] == 1

    assert normalize_for_fts("كَامِل ۱۲۳ می‌روم") == "کامل 123 می روم"


# ---------------------------------------------------------------------------
# 4. Forward References & 1-Hop / 2-Hop Link Graph
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_forward_reference_resolution_and_two_hop_links():
    # Create Note A referencing Note B before Note B exists
    await memory_engine.memory_write(
        title="Note A",
        content="Points forward to [[Note B]].",
        permalink="note-a",
    )
    links_before = await memory_engine.memory_list_links("note-a", depth=1)
    assert len(links_before["outgoing"]) == 1
    assert links_before["outgoing"][0]["target_raw"] == "Note B"
    assert links_before["outgoing"][0]["target_note_id"] is None
    assert links_before["outgoing"][0]["resolved"] is False

    # Create Note B linking to Note C, then create Note C
    await memory_engine.memory_write(
        title="Note B",
        content="- depends_on [[Note C]]",
        permalink="note-b",
    )
    await memory_engine.memory_write(
        title="Note C",
        content="Leaf destination note.",
        permalink="note-c",
    )

    # Note A -> Note B forward reference must now be resolved automatically
    links_after = await memory_engine.memory_list_links("note-a", depth=2)
    assert links_after["outgoing"][0]["resolved"] is True
    assert links_after["outgoing"][0]["target_permalink"] == "note-b"

    # 2-hop traversal from Note A reaches Note C via Note B
    second_hop_permalinks = {item["permalink"] for item in links_after.get("second_hop", [])}
    assert "note-c" in second_hop_permalinks


# ---------------------------------------------------------------------------
# 5. Windows NTFS Crash-Safe Atomic Writes, Sanitization & Echo Suppression
# ---------------------------------------------------------------------------


def test_windows_filename_sanitization_and_length_clamp():
    assert sanitize_filename_segment("CON") == "_CON"
    assert sanitize_filename_segment("nul.md") == "_nul.md"
    assert sanitize_filename_segment("com1") == "_com1"
    assert sanitize_filename_segment("lpt9.txt") == "_lpt9.txt"
    assert sanitize_filename_segment('bad<>:"/\\|?*\x01name...  ') == "badname"

    deep = "/".join(["very_long_folder_segment_name"] * 8) + "/" + ("x" * 120) + ".md"
    clamped = sanitize_rel_path(deep)
    assert len(clamped) < 180
    assert clamped.endswith(".md")


def test_atomic_write_retries_winerror_5_and_32_and_echo_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    target = tmp_path / "memories" / "resilient.md"
    real_replace = os.replace
    attempts = {"count": 0}
    sleeps: list[float] = []

    def flaky_replace(src, dst):
        attempts["count"] += 1
        if attempts["count"] == 1:
            err = PermissionError("Access denied")
            err.winerror = 5
            raise err
        if attempts["count"] == 2:
            err = PermissionError("Sharing violation")
            err.winerror = 32
            raise err
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky_replace)

    echo_cache = SelfEchoCache(ttl_seconds=2.0)
    sha = atomic_write_text(
        target,
        "# Safe Content\n",
        memories_root=tmp_path / "memories",
        echo_cache=echo_cache,
        sleep_fn=sleeps.append,
    )
    assert attempts["count"] == 3
    assert sleeps == [0.02, 0.04]
    assert target.read_text(encoding="utf-8") == "# Safe Content\n"
    # No leftover .tmp.* files
    assert list(target.parent.glob(".tmp.*")) == []

    # Same content hash within 2s TTL -> suppressed as self-echo
    assert echo_cache.is_self_echo("resilient.md", sha) is True
    # Different content hash (rapid external edit) -> NOT swallowed
    assert echo_cache.is_self_echo("resilient.md", compute_sha256("# External Edit\n")) is False


# ---------------------------------------------------------------------------
# 6. ChromaDB 1.5.x Hardening: Lock, header.bin Quarantine & FTS5 Fallback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chromadb_single_lock_header_quarantine_and_fts5_fallback(tmp_path: Path):
    # 6a. header.bin validation (does not require index_metadata.pickle)
    valid_hdr = tmp_path / "valid_header.bin"
    buf = bytearray(100)
    struct.pack_into("<I", buf, 0, 1)
    struct.pack_into("<q", buf, 12, 100)
    struct.pack_into("<q", buf, 20, 2)
    valid_hdr.write_bytes(bytes(buf))
    assert validate_header_bin(valid_hdr) is True

    corrupt_hdr = tmp_path / "corrupt_header.bin"
    bad_buf = bytearray(100)
    struct.pack_into("<q", bad_buf, 20, 999_999_999)  # exceeds 10_000_000
    corrupt_hdr.write_bytes(bytes(bad_buf))
    assert validate_header_bin(corrupt_hdr) is False

    neg_hdr = tmp_path / "neg_header.bin"
    neg_hdr.write_bytes(struct.pack("<q", -42))
    assert validate_header_bin(neg_hdr) is False

    # 6b. Auto-quarantine corrupt Chroma dir & rebuild cleanly
    chroma_dir = tmp_path / "mem_chroma"
    seg_dir = chroma_dir / "fake-segment"
    seg_dir.mkdir(parents=True, exist_ok=True)
    (seg_dir / "header.bin").write_bytes(struct.pack("<q", 50_000_000))

    active_writers = {"current": 0, "max": 0}

    def fake_embed(texts: list[str]) -> list[list[float]]:
        active_writers["current"] += 1
        active_writers["max"] = max(active_writers["max"], active_writers["current"])
        try:
            out: list[list[float]] = []
            for t in texts:
                low = t.lower()
                out.append(
                    [
                        1.0 if "alpha" in low else 0.1,
                        1.0 if "beta" in low else 0.1,
                        0.5,
                    ]
                )
            return out
        finally:
            active_writers["current"] -= 1

    vs = MemoryVectorStore(chroma_dir, embed_fn=fake_embed, enabled=True)
    assert vs.ensure_ready_sync() is True
    assert vs.needs_rebuild is True
    assert len(vs.quarantined_paths) == 1
    assert ".chroma.corrupt." in vs.quarantined_paths[0].name
    assert os.environ.get("ANONYMIZED_TELEMETRY") == "false"
    assert BOUNDED_HNSW_METADATA == {
        "hnsw:M": 16,
        "hnsw:construction_ef": 100,
        "hnsw:search_ef": 50,
        "hnsw:num_threads": 1,
        "hnsw:space": "cosine",
    }

    # Concurrent upserts MUST be serialized behind the single asyncio.Lock
    await asyncio.gather(
        vs.upsert_note(note_id="n1", title="Alpha", body_md="Alpha topic"),
        vs.upsert_note(note_id="n2", title="Beta", body_md="Beta topic"),
        vs.upsert_note(note_id="n3", title="Alpha Two", body_md="More alpha"),
    )
    assert active_writers["max"] == 1

    sim = vs.query_similar_sync("alpha", limit=2)
    assert len(sim) == 2

    # 6c. Graceful Day-1 FTS5-only + 1-hop graph fallback when embeddings fail
    def broken_embed(_texts: list[str]):
        raise RuntimeError("bge-small-en-v1.5 not downloaded")

    idx_db = MemoryIndexDB(tmp_path / "fallback_index.db")
    idx_db.init_schema()
    mem_dir = tmp_path / "fallback_memories"
    mem_dir.mkdir(parents=True, exist_ok=True)
    (mem_dir / "seed.md").write_text(
        "---\ntitle: Seed Note\npermalink: seed\n---\nDiscusses graphene batteries and links [[Neighbor Note]].\n",
        encoding="utf-8",
    )
    (mem_dir / "neighbor.md").write_text(
        "---\ntitle: Neighbor Note\npermalink: neighbor\n---\nRelated hardware roadmap.\n",
        encoding="utf-8",
    )
    incremental_sync_sync(memories_root=mem_dir, index_db=idx_db)

    broken_vs = MemoryVectorStore(tmp_path / "broken_chroma", embed_fn=broken_embed, enabled=True)
    hits = hybrid_search_notes(
        index_db=idx_db,
        vector_store=broken_vs,
        query="graphene",
        limit=6,
    )
    assert len(hits) == 2
    assert hits[0]["permalink"] == "seed"
    assert hits[0]["retrieval_mode"] == "fts5_graph"
    assert hits[1]["permalink"] == "neighbor"


# ---------------------------------------------------------------------------
# 7. All 4 Native Agent Tools, Policy Gate, REST API & Legacy Import Helper
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_all_four_native_agent_tools_and_modes():
    assert NATIVE_MEMORY_TOOL_NAMES == {
        "memory_search",
        "memory_read",
        "memory_write",
        "memory_list_links",
    }

    # 1. memory_write (overwrite)
    w1 = await execute_native_memory_tool(
        "memory_write",
        {
            "title": "Project Plan",
            "content": "# Project Plan\n\n## Goals\nBuild native memory.\n\n## Links\nSee [[Architecture]].",
            "mode": "overwrite",
            "notebook": "opensolen",
            "tags": ["roadmap", "v2"],
            "permalink": "notebooks/opensolen/project-plan",
        },
    )
    assert w1["ok"] is True
    assert w1["notebook"] == "opensolen"

    # 2. memory_write (append)
    w2 = await execute_native_memory_tool(
        "memory_write",
        {
            "title": "Project Plan",
            "content": "## Notes\nAdded via append.",
            "mode": "append",
            "permalink": "notebooks/opensolen/project-plan",
        },
    )
    assert w2["ok"] is True

    # 3. memory_write (replace_section)
    w3 = await execute_native_memory_tool(
        "memory_write",
        {
            "title": "Project Plan",
            "content": "Ship Apache-2.0 Markdown Memory Engine cleanly.",
            "mode": "replace_section",
            "section": "Goals",
            "permalink": "notebooks/opensolen/project-plan",
        },
    )
    assert w3["ok"] is True

    # 4. memory_read (section & full)
    r_sec = await execute_native_memory_tool(
        "memory_read",
        {"identifier": "notebooks/opensolen/project-plan", "section": "Goals"},
    )
    assert r_sec["found"] is True
    assert r_sec["section_found"] is True
    assert "Ship Apache-2.0 Markdown Memory Engine cleanly." in r_sec["content"]
    assert "Added via append." not in r_sec["content"]

    r_full = await execute_native_memory_tool(
        "memory_read",
        {"identifier": "Project Plan"},
    )
    assert r_full["found"] is True
    assert "Added via append." in r_full["content"]

    # 5. memory_search (with notebook + tags filter)
    s_res = await execute_native_memory_tool(
        "memory_search",
        {"query": "Apache Markdown Engine", "notebook": "opensolen", "tags": ["roadmap"], "limit": 6},
    )
    assert s_res["count"] == 1
    assert s_res["results"][0]["permalink"] == "notebooks/opensolen/project-plan"

    # 6. memory_list_links
    await execute_native_memory_tool(
        "memory_write",
        {"title": "Architecture", "content": "Core design.", "permalink": "architecture"},
    )
    l_res = await execute_native_memory_tool(
        "memory_list_links",
        {"identifier": "notebooks/opensolen/project-plan", "depth": 1},
    )
    assert l_res["found"] is True
    assert l_res["outgoing"][0]["resolved"] is True
    assert l_res["outgoing"][0]["target_permalink"] == "architecture"


def test_native_memory_policy_and_rest_endpoints_and_legacy_import(tmp_path: Path):
    # Policy rules preserved cleanly
    assert is_tool_denied("memory", "memory_write", {})[0] is False
    assert requires_approval("memory", "memory_search", {"auto_approve_writes": False})[0] is False
    assert requires_approval("memory", "memory_read", {"auto_approve_writes": False})[0] is False
    assert requires_approval("memory", "memory_list_links", {"auto_approve_writes": False})[0] is False
    assert requires_approval("memory", "memory_write", {"auto_approve_writes": False})[0] is True
    assert requires_approval("memory", "memory_write", {"auto_approve_writes": True})[0] is False

    # REST status & reconnect work with zero external :8000 server
    client = TestClient(app)
    r_status = client.get("/api/memories/status")
    assert r_status.status_code == 200
    status_body = r_status.json()
    assert status_body["connected"] is True
    assert status_body["engine"] == "native"
    assert status_body["tool_count"] == 4

    r_reconnect = client.post("/api/memories/reconnect")
    assert r_reconnect.status_code == 200
    assert r_reconnect.json()["connected"] is True

    # Read-only legacy import helper copies notes without touching source folder
    legacy_dir = tmp_path / "legacy-basic-memory"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_note = legacy_dir / "old-note.md"
    legacy_note.write_text("# Old Note\n\nStill intact in legacy folder.", encoding="utf-8")

    import_stats = memory_engine.import_legacy_basic_memory_sync(source_dir=legacy_dir)
    assert import_stats["imported"] == 1
    assert legacy_note.is_file()
    assert (settings.memories_path / "old-note.md").is_file()


def test_settings_derives_memories_and_index_db_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    custom_data = tmp_path / "opensolen_data"
    monkeypatch.setenv("OPENSOLEN_DATA_DIR", str(custom_data))
    for key in ("OPENSOLEN_MEMORIES_DIR", "MEMORIES_DIR", "MEMORY_INDEX_DB_PATH"):
        monkeypatch.delenv(key, raising=False)
    cfg = Settings(_env_file=None)
    assert cfg.memories_path == (custom_data / "memories").resolve()
    assert cfg.memory_index_path == (custom_data / "memory_index.db").resolve()
