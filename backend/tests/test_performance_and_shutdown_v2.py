"""
Milestone 5.1 verification tests:
- Strict lazy Python imports gate on `import app.main` (subprocess)
- ChromaDB 50,000-chunk 8 GB RAM warning (`SPEC_06` §4)
- Authenticated WAL-safe `POST /internal/shutdown` orchestration
- Script-free PDF-mode print HTML CSP, `@font-face` unicode-range, `@page`, RTL/LTR CSS
"""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from fastapi.testclient import TestClient

from app.brand import get_brand
from app.core.ipc import ipc_state
from app.database.init_db import init_db
from app.database.sqlite_tuning import open_tuned_sqlite_connection
from app.main import app
from app.services.export import (
    render_conversation_print_html,
    render_notebook_print_html,
    sanitize_export_html_for_pdf,
)
from app.services.system_resources import evaluate_chroma_ram_warning

HEAVY_LAZY_MODULES = (
    "chromadb",
    "onnxruntime",
    "sherpa_onnx",
    "pypdfium2",
    "pdfplumber",
    "mcp",
)


def test_import_app_main_keeps_heavy_modules_unloaded_in_clean_subprocess():
    """Subprocess lazy-import gate: none of the 6 heavy modules may load on `import app.main`."""
    backend_dir = Path(__file__).resolve().parents[1]
    script = (
        "import json, sys, app.main; "
        f"mods = {list(HEAVY_LAZY_MODULES)!r}; "
        "loaded = [m for m in mods if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
        "print(json.dumps(loaded))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    output_lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    assert output_lines, f"Expected JSON stdout, got stderr={proc.stderr!r}"
    assert output_lines[-1] == "[]", (
        f"Heavy modules eagerly imported on `import app.main`: {output_lines[-1]}"
    )


def test_chroma_50k_chunk_warning_triggers_on_8gb_and_stays_inactive_on_16gb_or_under_50k(caplog):
    """SPEC_06 §4: warn at >= 50,000 chunks on <= 8.5 GB RAM; stay inactive otherwise."""
    with caplog.at_level("WARNING", logger="opensolen.system_resources"):
        triggered = evaluate_chroma_ram_warning(total_chunks=50_000, host_ram_gb=8.0)
    assert triggered["active"] is True
    assert triggered["total_chunks"] == 50_000
    assert triggered["host_ram_gb"] == 8.0
    assert triggered["message"] and "50,000" in triggered["message"]
    assert any("ChromaDB RAM guard triggered" in rec.message for rec in caplog.records)

    # Inactive on 16 GB host even with >= 50k chunks
    high_ram = evaluate_chroma_ram_warning(total_chunks=75_000, host_ram_gb=16.0)
    assert high_ram["active"] is False
    assert high_ram["message"] is None

    # Inactive on 8 GB host when under 50k chunks
    low_chunks = evaluate_chroma_ram_warning(total_chunks=49_999, host_ram_gb=8.0)
    assert low_chunks["active"] is False
    assert low_chunks["message"] is None


def test_health_endpoint_exposes_chroma_ram_warning(monkeypatch):
    """GET /api/health returns the structured `chroma_ram_warning` payload."""
    monkeypatch.setattr(
        "app.services.system_resources.get_host_ram_gb",
        lambda: 8.0,
    )
    monkeypatch.setattr(
        "app.services.system_resources.get_total_chroma_chunks",
        lambda: 55_000,
    )
    with TestClient(app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        body = res.json()
        warning = body.get("chroma_ram_warning")
        assert isinstance(warning, dict)
        assert warning["active"] is True
        assert warning["total_chunks"] == 55_000
        assert warning["host_ram_gb"] == 8.0


def test_internal_shutdown_enforces_ipc_token_and_checkpoints_wal(tmp_path, monkeypatch):
    """POST /internal/shutdown rejects missing/wrong token in IPC mode and truncates WAL on valid token."""
    from app.core.config import settings
    import app.main as main_mod

    db_path = tmp_path / "opensolen.db"
    mem_db_path = tmp_path / "memory_index.db"
    monkeypatch.setattr(settings, "opensolen_db_path", str(db_path))
    monkeypatch.setattr(settings, "memory_index_db_path", str(mem_db_path))

    init_db()
    # Write uncheckpointed WAL pages into both SQLite databases
    for target in (db_path, mem_db_path):
        conn = open_tuned_sqlite_connection(target)
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS _m51_probe (id INTEGER PRIMARY KEY, val TEXT)")
            conn.execute("INSERT INTO _m51_probe (val) VALUES (?)", ("x" * 4096,))
            conn.commit()
        finally:
            conn.close()

    ipc_header = get_brand().ipc_header
    token = "m51-ephemeral-shutdown-token-1234567890"
    ipc_state.configure(ipc_token=token, bound_port=8080)
    monkeypatch.setattr(main_mod, "_shutdown_completed", False)

    try:
        with TestClient(app) as client:
            # Missing IPC token -> 401
            r_missing = client.post("/internal/shutdown")
            assert r_missing.status_code == 401

            # Wrong IPC token -> 401
            r_wrong = client.post("/internal/shutdown", headers={ipc_header: "wrong-token"})
            assert r_wrong.status_code == 401

            # Valid IPC token -> 200 with wal_checkpointed=True
            r_ok = client.post("/internal/shutdown", headers={ipc_header: token})
            assert r_ok.status_code == 200
            data = r_ok.json()
            assert data["status"] == "shutting_down"
            assert data["wal_checkpointed"] is True

        # Verify WAL files are absent or 0 bytes after TRUNCATE checkpoint
        for wal_file in (tmp_path / "opensolen.db-wal", tmp_path / "memory_index.db-wal"):
            if wal_file.exists():
                assert wal_file.stat().st_size == 0
    finally:
        ipc_state.reset()


def test_export_pdf_html_is_script_free_and_has_csp_fonts_page_and_bidi_rules():
    """PDF-mode HTML must have zero <script> tags, strict CSP, @font-face unicode-range, @page, and RTL/LTR CSS."""
    conv = {
        "id": "conv-m51",
        "title": "Mixed EN & فارسی Export",
        "created_at": "2026-12-22T10:00:00Z",
        "assistant": "auto",
    }
    messages = [
        {"role": "user", "content": "سلام دنیا! <script>alert(1)</script>"},
        {
            "role": "assistant",
            "content": "Here is code:\n```python\nprint('hello')\n```\nو یک جمله فارسی.",
            "routed_via": "auto",
        },
    ]

    html_doc = render_conversation_print_html(conv, messages, pdf_mode=True)
    lower = html_doc.lower()

    assert "<script" not in lower
    assert "onclick=" not in lower
    assert "default-src 'none'" in html_doc
    assert "style-src 'self' 'unsafe-inline'" in html_doc
    assert "font-src 'self'" in html_doc
    assert "img-src 'self' data: blob:;" in html_doc

    assert "./fonts/Inter-Variable.woff2" in html_doc
    assert "./fonts/Vazirmatn-Arabic-Variable.woff2" in html_doc
    assert "./fonts/JetBrainsMono-Variable.woff2" in html_doc
    assert "U+0600-06FF" in html_doc
    assert "@page" in html_doc
    assert "string(doc-title)" in html_doc
    assert 'counter(page) " / " counter(pages)' in html_doc
    assert "unicode-bidi: plaintext;" in html_doc
    assert "direction: ltr;" in html_doc
    assert "unicode-bidi: isolate;" in html_doc
    assert "break-inside: avoid;" in html_doc

    # Notebook PDF-mode HTML also stays strictly script-free
    nb_html = render_notebook_print_html(
        {"name": "Notebook M5.1", "description": "توضیحات فارسی", "instructions": "", "sources": []},
        [(conv, messages)],
        pdf_mode=True,
    )
    assert "<script" not in nb_html.lower()
    assert "default-src 'none'" in nb_html

    # Sanitizer strips any raw <script> or external img src
    sanitized = sanitize_export_html_for_pdf(
        '<p>ok</p><script>evil()</script><img src="https://evil.example/tracker.png">'
    )
    assert "<script" not in sanitized.lower()
    assert "evil.example" not in sanitized
