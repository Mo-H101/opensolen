from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest

from app.database.database import get_connection
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    get_conversation,
    get_messages,
)
from app.services.files.repository import get_file
from app.services.files.service import save_file
from app.services.knowledge import ingestion, repository as ks_repo
from app.services.notebooks import (
    create_notebook,
    delete_notebook,
    get_notebook_detail,
    move_conversation_to_notebook,
    update_notebook,
)
from app.services.retention import sweep_expired_chat_attachments


@pytest.fixture
def mock_embeddings(monkeypatch: pytest.MonkeyPatch):
    """Avoid loading SentenceTransformer or ChromaDB in fast retention unit tests."""
    monkeypatch.setattr(
        ingestion,
        "embed_texts",
        lambda texts: [[0.1, 0.2, 0.3] for _ in texts],
    )
    monkeypatch.setattr(ingestion, "add_chunks", lambda **kwargs: None)
    monkeypatch.setattr(ingestion, "delete_chunks", lambda source_id: None)


def _backdate_conversation(conv_id: str, days_ago: int) -> None:
    ts = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE conversations SET last_activity_at = ?, created_at = ? WHERE id = ?",
            (ts, ts, conv_id),
        )
        conn.commit()
    finally:
        conn.close()


def test_notebook_crud_and_detach_on_delete():
    nb = create_notebook(
        name="Alpha Research",
        description="Core project notes",
        instructions="Be concise.",
    )
    assert nb["slug"] == "alpha-research"

    updated = update_notebook(nb["id"], name="Alpha Research v2")
    assert updated is not None
    assert updated["name"] == "Alpha Research v2"

    conv = create_conversation(title="Chat inside Alpha", notebook_id=nb["id"])
    detail = get_notebook_detail(nb["id"])
    assert detail is not None
    assert detail["conversation_count"] == 1

    assert delete_notebook(nb["id"], delete_conversations=False) is True
    detached = get_conversation(conv["id"])
    assert detached is not None
    assert detached["notebook_id"] is None


def test_move_conversation_promotes_ephemeral_attachments_to_permanent(mock_embeddings):
    nb = create_notebook(name="Physics Lab")
    conv = create_conversation(title="Standalone Chat")
    stored = save_file("notes.txt", b"Important lab notes for physics.", "text/plain")
    ingested = ingestion.ingest_document(stored, conversation_id=conv["id"])
    assert ingested["retention_policy"] == "ephemeral"
    assert ingested["notebook_id"] is None

    move_conversation_to_notebook(conv["id"], nb["id"])

    src = ks_repo.get_source(ingested["source_id"])
    assert src is not None
    assert src["retention_policy"] == "permanent"
    assert src["notebook_id"] == nb["id"]


def test_sliding_window_ttl_keeps_active_and_purges_idle_while_preserving_transcript(mock_embeddings):
    active_conv = create_conversation(title="Active Chat")
    add_message(active_conv["id"], "auto", "user", "Active hello")
    f_active = save_file("active.txt", b"Active attachment body text.", "text/plain")
    s_active = ingestion.ingest_document(f_active, conversation_id=active_conv["id"])

    idle_conv = create_conversation(title="Idle Chat")
    add_message(idle_conv["id"], "auto", "user", "Old message that must survive")
    f_idle = save_file("idle.txt", b"Expired attachment body text.", "text/plain")
    s_idle = ingestion.ingest_document(f_idle, conversation_id=idle_conv["id"])
    _backdate_conversation(idle_conv["id"], days_ago=10)

    stats = sweep_expired_chat_attachments(ttl_days=7)
    assert stats["swept_sources"] == 1
    assert stats["deleted_files"] == 1
    assert s_idle["source_id"] in stats["swept_source_ids"]

    # Active attachment remains intact
    assert ks_repo.get_source(s_active["source_id"]) is not None
    assert Path(f_active.stored_path).exists()

    # Idle attachment & unreferenced physical blob are gone, but transcript is preserved!
    assert ks_repo.get_source(s_idle["source_id"]) is None
    assert not Path(f_idle.stored_path).exists()
    assert get_conversation(idle_conv["id"]) is not None
    msgs = get_messages(idle_conv["id"])
    assert len(msgs) == 1
    assert msgs[0]["content"] == "Old message that must survive"


def test_shared_sha256_blob_preserved_when_standalone_chat_expires(mock_embeddings):
    shared_bytes = b"Identical shared document content across chat and notebook."
    nb = create_notebook(name="Permanent Vault")
    idle_conv = create_conversation(title="Ephemeral Chat")

    f_nb = save_file("shared.txt", shared_bytes, "text/plain")
    s_nb = ingestion.ingest_document(f_nb, notebook_id=nb["id"])

    f_chat = save_file("shared.txt", shared_bytes, "text/plain")
    assert f_chat.id == f_nb.id  # SHA-256 deduplicated
    s_chat = ingestion.ingest_document(f_chat, conversation_id=idle_conv["id"])
    assert s_chat["source_id"] != s_nb["source_id"]

    _backdate_conversation(idle_conv["id"], days_ago=14)
    stats = sweep_expired_chat_attachments(ttl_days=7)

    assert stats["swept_sources"] == 1
    assert stats["deleted_files"] == 0  # Physical blob MUST NOT be deleted!
    assert ks_repo.get_source(s_chat["source_id"]) is None
    assert ks_repo.get_source(s_nb["source_id"]) is not None
    assert get_file(f_nb.id) is not None
    assert Path(f_nb.stored_path).exists()
