from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.database.database import get_connection
from app.main import app
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    get_messages,
    link_message_images,
)
from app.services.files.service import save_image_file
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mode_router import resolve_model_for_mode
from app.services.notebooks import create_notebook
from app.services.retention import sweep_expired_chat_attachments
from app.services.search import search_messages

# Minimal valid binary headers/payloads for magic-byte testing
PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
WEBP_BYTES = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
GIF_BYTES = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"


# ---------------------------------------------------------------------------
# Step 1: Image magic-byte validation, SHA-256 vault, multimodal & FTS5
# ---------------------------------------------------------------------------


def test_image_upload_magic_bytes_and_sha256_dedup():
    client = TestClient(app)

    # Valid PNG upload + deduplication
    r1 = client.post(
        "/api/files/upload-image",
        files={"file": ("diagram.png", PNG_BYTES, "image/png")},
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["mime_type"] == "image/png"
    assert body1["url"] == f"/api/files/{body1['file_id']}/content"
    assert body1["file_hash"]

    # Identical content deduplicates to same file_id
    r2 = client.post(
        "/api/files/upload-image",
        files={"file": ("copy.png", PNG_BYTES, "image/png")},
    )
    assert r2.status_code == 200
    assert r2.json()["file_id"] == body1["file_id"]

    # Content endpoint streams exact bytes with nosniff
    r_content = client.get(body1["url"])
    assert r_content.status_code == 200
    assert r_content.content == PNG_BYTES
    assert r_content.headers["content-type"] == "image/png"
    assert r_content.headers["x-content-type-options"] == "nosniff"

    # Valid JPEG, WebP, GIF
    for fname, raw, mime in [
        ("photo.jpg", JPEG_BYTES, "image/jpeg"),
        ("pic.webp", WEBP_BYTES, "image/webp"),
        ("anim.gif", GIF_BYTES, "image/gif"),
    ]:
        resp = client.post(
            "/api/files/upload-image",
            files={"file": (fname, raw, mime)},
        )
        assert resp.status_code == 200, f"Failed for {fname}: {resp.text}"
        assert resp.json()["mime_type"] == mime

    # Spoofed PNG (HTML/script disguised as .png) MUST be rejected
    r_spoof = client.post(
        "/api/files/upload-image",
        files={"file": ("evil.png", b"<html><script>alert(1)</script></html>", "image/png")},
    )
    assert r_spoof.status_code == 415

    # Mismatched extension (PNG bytes with .jpg extension) MUST be rejected
    r_mismatch = client.post(
        "/api/files/upload-image",
        files={"file": ("wrong.jpg", PNG_BYTES, "image/jpeg")},
    )
    assert r_mismatch.status_code == 415

    # Empty image rejected
    r_empty = client.post(
        "/api/files/upload-image",
        files={"file": ("empty.png", b"", "image/png")},
    )
    assert r_empty.status_code == 400


def test_image_upload_enforces_size_limit(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "max_image_upload_mb", 1)
    client = TestClient(app)
    oversized = PNG_BYTES + (b"\x00" * (1024 * 1024 + 64))
    resp = client.post(
        "/api/files/upload-image",
        files={"file": ("huge.png", oversized, "image/png")},
    )
    assert resp.status_code == 413


def test_model_route_vision_selection_and_precedence():
    # Auto mode + images + escalate=False -> vision tier
    res_vision = resolve_model_for_mode("general", escalate=False, has_images=True)
    assert res_vision["tier"] == "vision"
    assert res_vision["candidates"][-1] == "auto"
    assert "gemini" in res_vision["model"]
    assert len(res_vision["candidates"]) == len(set(res_vision["candidates"]))

    # Heavy/Escalate + images -> vision_heavy tier (no text-only heavy candidates)
    res_vheavy = resolve_model_for_mode("general", escalate=True, has_images=True)
    assert res_vheavy["tier"] == "vision_heavy"
    assert res_vheavy["escalated"] is True
    assert res_vheavy["candidates"][-1] == "auto"
    assert "deepseek/deepseek-reasoner" not in res_vheavy["candidates"]
    assert "groq/llama-3.3-70b-versatile" not in res_vheavy["candidates"]
    assert "gemini" in res_vheavy["model"]
    assert len(res_vheavy["candidates"]) == len(set(res_vheavy["candidates"]))

    # Text-only Heavy/Escalate still uses heavy tier
    res_heavy_text = resolve_model_for_mode("general", escalate=True, has_images=False)
    assert res_heavy_text["tier"] == "heavy"

    # Explicit manual model pin still takes precedence over vision & escalate
    res_manual = resolve_model_for_mode(
        "general", explicit_model="custom/pin", escalate=True, has_images=True
    )
    assert res_manual["tier"] == "manual"
    assert res_manual["model"] == "custom/pin"
    assert res_manual["candidates"] == ["custom/pin", "auto"]


def test_multimodal_chat_stream_payload_and_fts_exclusion(
    monkeypatch: pytest.MonkeyPatch,
):
    client = TestClient(app)
    up = client.post(
        "/api/files/upload-image",
        files={"file": ("chart.png", PNG_BYTES, "image/png")},
    )
    assert up.status_code == 200
    file_id = up.json()["file_id"]

    captured_payloads: list[dict] = []

    async def fake_stream(payload: dict):
        captured_payloads.append(payload)
        yield {"type": "meta", "routed_via": "gemini/gemini-2.5-flash"}
        yield {"type": "delta", "content": "I see a 1x1 test PNG."}

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", fake_stream)
    monkeypatch.setattr(
        "app.api.chat.generate_title",
        AsyncMock(return_value="Chart Inspection"),
    )

    resp = client.post(
        "/api/chat/stream",
        json={
            "message": "What is in this chart?",
            "image_file_ids": [file_id],
            "model": "auto",
            "assistant": "auto",
        },
    )
    assert resp.status_code == 200
    assert "I see a 1x1 test PNG." in resp.text

    # Verify OpenAI-compatible multimodal content array was sent to FreeLLMAPI
    assert len(captured_payloads) == 1
    sent = captured_payloads[0]
    assert sent["model"] == resolve_model_for_mode("general", has_images=True)["model"]
    user_wire_msgs = [m for m in sent["messages"] if m["role"] == "user"]
    assert len(user_wire_msgs) == 1
    content_parts = user_wire_msgs[0]["content"]
    assert isinstance(content_parts, list)
    assert {"type": "text", "text": "What is in this chart?"} in content_parts
    image_parts = [p for p in content_parts if p.get("type") == "image_url"]
    assert len(image_parts) == 1
    assert image_parts[0]["image_url"]["url"].startswith("data:image/png;base64,")

    # Verify messages.content & messages_fts NEVER store base64 data
    conn = get_connection()
    try:
        rows = conn.execute("SELECT id, conversation_id, role, content FROM messages").fetchall()
        assert len(rows) >= 2
        conv_id = rows[0]["conversation_id"]
        for r in rows:
            assert "data:image/" not in (r["content"] or "")
            assert "base64," not in (r["content"] or "")
    finally:
        conn.close()

    assert search_messages("iVBORw0KGgo") == []
    assert search_messages("base64") == []
    assert len(search_messages("chart")) >= 1

    # Verify conversation reload returns image metadata without leaking stored_path
    r_conv = client.get(f"/api/conversations/{conv_id}")
    assert r_conv.status_code == 200
    user_msgs = [m for m in r_conv.json()["messages"] if m["role"] == "user"]
    assert len(user_msgs) == 1
    assert len(user_msgs[0]["images"]) == 1
    img_meta = user_msgs[0]["images"][0]
    assert img_meta["file_id"] == file_id
    assert img_meta["url"] == f"/api/files/{file_id}/content"
    assert "stored_path" not in img_meta


def test_image_retention_ephemeral_swept_and_notebook_permanent():
    # Ephemeral standalone chat image
    stored_eph = save_image_file("eph.png", PNG_BYTES, "image/png")
    conv_eph = create_conversation(title="Old Standalone")
    msg_eph = add_message(conv_eph["id"], "auto", "user", "Check this")
    link_message_images(msg_eph, [stored_eph.id], conv_eph["id"], notebook_id=None)

    # Permanent notebook chat image (different bytes so different hash)
    stored_perm = save_image_file("perm.jpg", JPEG_BYTES, "image/jpeg")
    nb = create_notebook(name="Vision Notebook")
    conv_nb = create_conversation(title="Notebook Chat", notebook_id=nb["id"])
    msg_nb = add_message(conv_nb["id"], "auto", "user", "Permanent image")
    link_message_images(msg_nb, [stored_perm.id], conv_nb["id"], notebook_id=nb["id"])

    # Age both conversations 15 days
    old_ts = (datetime.now(timezone.utc) - timedelta(days=15)).isoformat()
    conn = get_connection()
    try:
        conn.execute("UPDATE conversations SET last_activity_at = ?, created_at = ?", (old_ts, old_ts))
        conn.commit()
    finally:
        conn.close()

    stats = sweep_expired_chat_attachments(ttl_days=7)
    assert stats["swept_images"] == 1
    assert stats["deleted_files"] == 1
    assert not Path(stored_eph.stored_path).exists()
    assert Path(stored_perm.stored_path).exists()
    assert len(get_messages(conv_nb["id"])[0]["images"]) == 1


# ---------------------------------------------------------------------------
# Step 4: One-Click Memory Extraction (Preview -> Path-Safe Save)
# ---------------------------------------------------------------------------


def test_memory_extract_preview_notebook_scope_and_path_safety(
    monkeypatch: pytest.MonkeyPatch,
):
    nb = create_notebook(name="OpenSolen Architecture")
    conv = create_conversation(title="SQLite Decisions", notebook_id=nb["id"])
    add_message(conv["id"], "auto", "user", "We decided to keep SQLite WAL and never store base64 in messages.")
    add_message(conv["id"], "auto", "assistant", "Great choice — keeping FTS5 clean avoids bloat.")

    async def fake_chat(payload: dict):
        return (
            {
                "choices": [
                    {
                        "message": {
                            "content": (
                                "```json\n"
                                '{"title": "SQLite WAL Decision", "folder": "ignored/folder", '
                                '"tags": ["sqlite", "architecture"], '
                                '"content": "# SQLite WAL Decision\\n\\n- Keep SQLite WAL enabled.\\n- Never store base64 blobs in messages.content."}'
                                "\n```"
                            )
                        }
                    }
                ]
            },
            "gemini/gemini-2.0-flash",
        )

    monkeypatch.setattr(freellmapi_client, "achat_messages", fake_chat)

    client = TestClient(app)
    resp = client.post(f"/api/conversations/{conv['id']}/extract-memory")
    assert resp.status_code == 200
    proposal = resp.json()
    assert proposal["title"] == "SQLite WAL Decision"
    assert proposal["folder"] == f"notebooks/{nb['slug']}"
    assert proposal["suggested_path"].startswith(f"notebooks/{nb['slug']}/")
    assert proposal["suggested_path"].endswith(".md")
    assert proposal["tags"] == ["sqlite", "architecture"]
    assert "SQLite WAL" in proposal["content"]

    # Preview MUST NOT write to disk yet
    memory_root = settings.basic_memory_path
    assert list(memory_root.rglob("*.md")) == []

    # Save step via path-safe PUT /api/memories/{path}
    r_save = client.put(
        f"/api/memories/{proposal['suggested_path']}",
        json={"content": proposal["content"]},
    )
    assert r_save.status_code == 200
    assert (memory_root / proposal["suggested_path"]).is_file()

    # Path traversal on save MUST be rejected
    r_escape = client.put(
        "/api/memories/../outside.md",
        json={"content": "nope"},
    )
    assert r_escape.status_code in (400, 404)


def test_memory_extract_empty_conversation_and_malformed_llm_output(
    monkeypatch: pytest.MonkeyPatch,
):
    client = TestClient(app)

    # Empty conversation -> 400
    empty_conv = create_conversation(title="Empty Chat")
    r_empty = client.post(f"/api/conversations/{empty_conv['id']}/extract-memory")
    assert r_empty.status_code == 400

    # Non-existent conversation -> 404
    r_missing = client.post("/api/conversations/nonexistent-conv-id/extract-memory")
    assert r_missing.status_code == 404

    # Malformed LLM output -> 502 graceful error
    conv = create_conversation(title="Malformed Test")
    add_message(conv["id"], "auto", "user", "Remember I prefer dark mode.")

    async def fake_bad_chat(payload: dict):
        return (
            {"choices": [{"message": {"content": "Sorry, I am not returning JSON today."}}]},
            "auto",
        )

    monkeypatch.setattr(freellmapi_client, "achat_messages", fake_bad_chat)
    r_bad = client.post(f"/api/conversations/{conv['id']}/extract-memory")
    assert r_bad.status_code == 502
    assert "parse" in r_bad.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Phase 9 Polish: Regenerate & Edit multimodal preservation, memory collision
# avoidance, and graceful 404/415 on expired/missing/non-image content
# ---------------------------------------------------------------------------


def test_regenerate_and_edit_preserve_images_and_vision_routing(
    monkeypatch: pytest.MonkeyPatch,
):
    client = TestClient(app)
    stored = save_image_file("diagram.png", PNG_BYTES, "image/png")
    conv = create_conversation(title="Vision Regen & Edit")
    user_msg_id = add_message(conv["id"], "auto", "user", "Describe this diagram")
    link_message_images(user_msg_id, [stored.id], conv["id"], notebook_id=None)
    assistant_msg_id = add_message(conv["id"], "auto", "assistant", "Initial reply")

    captured: list[dict] = []

    async def fake_stream(payload: dict):
        captured.append(payload)
        yield {"type": "meta", "routed_via": "gemini/gemini-2.5-flash"}
        yield {"type": "delta", "content": "Vision regenerated reply"}

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", fake_stream)

    # 1. Regenerate assistant reply -> must send multimodal image_url & route to vision
    r_regen = client.post(
        "/api/chat/regenerate",
        json={
            "conversation_id": conv["id"],
            "message_id": assistant_msg_id,
            "model": "auto",
            "assistant": "auto",
            "stream": True,
        },
    )
    assert r_regen.status_code == 200
    assert "Vision regenerated reply" in r_regen.text
    assert len(captured) == 1
    regen_payload = captured[0]
    assert regen_payload["model"] == resolve_model_for_mode("general", has_images=True)["model"]
    regen_user_msgs = [m for m in regen_payload["messages"] if m["role"] == "user"]
    assert isinstance(regen_user_msgs[0]["content"], list)
    assert regen_user_msgs[0]["content"][1]["type"] == "image_url"
    assert regen_user_msgs[0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")

    # 2. Edit + Resend user message -> must preserve message_images, send image_url,
    #    select vision tier, and keep messages_fts free of base64
    captured.clear()
    r_edit = client.post(
        "/api/chat/edit",
        json={
            "conversation_id": conv["id"],
            "message_id": user_msg_id,
            "content": "List the labels in this diagram",
            "model": "auto",
            "assistant": "auto",
            "stream": True,
        },
    )
    assert r_edit.status_code == 200
    assert len(captured) == 1
    edit_payload = captured[0]
    assert edit_payload["model"] == resolve_model_for_mode("general", has_images=True)["model"]
    edit_user_msgs = [m for m in edit_payload["messages"] if m["role"] == "user"]
    assert isinstance(edit_user_msgs[0]["content"], list)
    assert edit_user_msgs[0]["content"][0] == {"type": "text", "text": "List the labels in this diagram"}
    assert edit_user_msgs[0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")

    # Verify message_images link survived edit on new branch and FTS5 stays clean of base64
    reloaded = get_messages(conv["id"])
    user_reloaded = next(m for m in reloaded if m["role"] == "user")
    assert user_reloaded["content"] == "List the labels in this diagram"
    assert len(user_reloaded["images"]) == 1
    assert user_reloaded["images"][0]["file_id"] == stored.id
    assert search_messages("iVBORw0KGgo") == []
    assert search_messages("base64") == []
    assert len(search_messages("labels")) >= 1


def test_memory_extract_avoids_overwriting_existing_note(
    monkeypatch: pytest.MonkeyPatch,
):
    # Pre-create an existing note at notes/sqlite-wal-decision.md
    memory_root = settings.basic_memory_path
    existing_file = memory_root / "notes" / "sqlite-wal-decision.md"
    existing_file.parent.mkdir(parents=True, exist_ok=True)
    existing_file.write_text("# Original Note\n\nDo not overwrite!", encoding="utf-8")

    conv = create_conversation(title="SQLite WAL Decision")
    add_message(conv["id"], "auto", "user", "Keep SQLite WAL enabled.")

    async def fake_chat(payload: dict):
        return (
            {
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"title": "SQLite WAL Decision", "folder": "notes", '
                                '"tags": ["sqlite"], '
                                '"content": "# SQLite WAL Decision\\n\\n- New content."}'
                            )
                        }
                    }
                ]
            },
            "auto",
        )

    monkeypatch.setattr(freellmapi_client, "achat_messages", fake_chat)

    client = TestClient(app)
    resp = client.post(f"/api/conversations/{conv['id']}/extract-memory")
    assert resp.status_code == 200
    proposal = resp.json()
    assert proposal["suggested_path"] == "notes/sqlite-wal-decision-2.md"
    assert proposal["path_conflict_resolved"] is True
    # Original file must remain completely untouched
    assert existing_file.read_text(encoding="utf-8") == "# Original Note\n\nDo not overwrite!"


def test_expired_and_missing_image_content_returns_404_and_non_image_415():
    from app.services.files.service import save_file

    client = TestClient(app)

    # 1. Swept ephemeral image returns clean 404
    stored_eph = save_image_file("ephemeral.png", PNG_BYTES, "image/png")
    conv = create_conversation(title="Idle Image Chat")
    mid = add_message(conv["id"], "auto", "user", "Old image")
    link_message_images(mid, [stored_eph.id], conv["id"], notebook_id=None)

    old_ts = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    conn = get_connection()
    try:
        conn.execute("UPDATE conversations SET last_activity_at = ?, created_at = ?", (old_ts, old_ts))
        conn.commit()
    finally:
        conn.close()

    sweep_expired_chat_attachments(ttl_days=7)
    r_swept = client.get(f"/api/files/{stored_eph.id}/content")
    assert r_swept.status_code == 404

    # 2. Image whose physical blob was deleted from disk returns clean 404 (never 500)
    stored_missing = save_image_file("missing.jpg", JPEG_BYTES, "image/jpeg")
    Path(stored_missing.stored_path).unlink()
    r_missing = client.get(f"/api/files/{stored_missing.id}/content")
    assert r_missing.status_code == 404

    # 3. Non-image file returns clean 415
    stored_txt = save_file("readme.txt", b"hello world", "text/plain")
    r_txt = client.get(f"/api/files/{stored_txt.id}/content")
    assert r_txt.status_code == 415
