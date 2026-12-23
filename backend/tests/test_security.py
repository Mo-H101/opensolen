from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import pytest

from app.api.memories import _resolve_note_path
from app.api.middleware import BodySizeLimitMiddleware
from app.main import ALLOWED_CORS_ORIGINS, app as opensolen_app
from app.services.files.exceptions import InvalidExtensionError, UnsafeFilenameError
from app.services.files.storage import StorageCategory, storage
from app.services.files.validation import sanitize_filename, validate_file
from app.services.mcp.policy import is_tool_denied, requires_approval
from app.services.notebooks import _ensure_notebook_memory_dir
from app.services.redaction import redact_dict, redact_provider_error, redact_text


# ---------------------------------------------------------------------------
# 1. Path Traversal & File System Safety
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_path",
    [
        "../secret.md",
        "sub/../../secret.md",
        "/etc/passwd.md",
        "C:\\Windows\\win.ini.md",
        "\\\\server\\share\\note.md",
        "note\x00.md",
        "note.md:hidden",
        "CON.md",
        "nested/NUL.md",
        "notes.txt",
        "",
    ],
)
def test_memories_path_traversal_rejected(bad_path: str):
    with pytest.raises(HTTPException) as exc_info:
        _resolve_note_path(bad_path)
    assert exc_info.value.status_code == 400


def test_memories_valid_relative_path_allowed():
    resolved, rel = _resolve_note_path("projects/opensolen-notes.md")
    assert rel == "projects/opensolen-notes.md"
    assert resolved.name == "opensolen-notes.md"


@pytest.mark.parametrize("bad_slug", ["../escape", "a/b", "CON", "nul", ""])
def test_notebooks_slug_traversal_rejected(bad_slug: str):
    with pytest.raises(ValueError):
        _ensure_notebook_memory_dir(bad_slug)


@pytest.mark.parametrize(
    "bad_name",
    [
        "../evil.txt",
        "..\\evil.txt",
        "C:\\evil.txt",
        "\\\\server\\share\\evil.txt",
        "foo/bar.txt",
        "bad\x00name.txt",
        "note.txt:ads",
        "CON.txt",
        "NUL.pdf",
        "",
    ],
)
def test_file_validation_rejects_unsafe_filenames(bad_name: str):
    with pytest.raises(UnsafeFilenameError):
        sanitize_filename(bad_name)


def test_file_validation_rejects_disallowed_extension():
    with pytest.raises(InvalidExtensionError):
        validate_file("script.exe", b"MZ")


def test_storage_manager_blocks_traversal_and_external_delete(tmp_path: Path):
    with pytest.raises(UnsafeFilenameError):
        storage.save("../escape", "a.txt", b"hello")
    with pytest.raises(UnsafeFilenameError):
        storage.save(StorageCategory.KNOWLEDGE, "../escape.txt", b"hello")

    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("do not delete", encoding="utf-8")
    assert storage.delete(outside_file) is False
    assert outside_file.exists()


# ---------------------------------------------------------------------------
# 2. MCP Policy Gate
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "server_id,tool_name",
    [
        ("playwright", "browser_run_code_unsafe"),
        ("playwright", "BROWSER_RUN_CODE_UNSAFE"),
        ("playwright", "PLAYWRIGHT__Browser_Run_Code_Unsafe"),
        ("playwright", "fake__playwright__browser_run_code_unsafe"),
        ("playwright", "  browser-run-code-unsafe  "),
        ("custom", "execute_unsafe"),
        ("custom", "run_unsafe_eval"),
    ],
)
def test_policy_hard_denies_unsafe_variants(server_id: str, tool_name: str):
    denied, reason = is_tool_denied(server_id, tool_name, {})
    assert denied is True
    assert reason


def test_policy_server_denied_tools_case_and_prefix_insensitive():
    cfg = {"denied_tools": ["Playwright__DangerousAction"]}
    denied, _ = is_tool_denied("playwright", "fake__dangerous_action", cfg)
    assert denied is True


def test_policy_approval_classification():
    assert requires_approval("filesystem", "write_file", {"auto_approve_writes": False})[0] is True
    assert requires_approval("email", "send_email", {"auto_approve_writes": False})[0] is True
    assert requires_approval("filesystem", "read_file", {"auto_approve_writes": False})[0] is False
    assert requires_approval("filesystem", "list_directory", {"auto_approve_writes": False})[0] is False
    assert requires_approval("memory", "write_note", {"auto_approve_writes": True})[0] is False


# ---------------------------------------------------------------------------
# 3. BodySizeLimitMiddleware (Content-Length & Chunked)
# ---------------------------------------------------------------------------

def _build_limited_app(max_bytes: int = 128) -> FastAPI:
    mini = FastAPI()

    @mini.exception_handler(Exception)
    async def _catch_all(_req: Request, _exc: Exception):
        return JSONResponse(status_code=500, content={"detail": "error"})

    @mini.post("/echo")
    async def _echo(request: Request):
        body = await request.body()
        return {"size": len(body)}

    mini.add_middleware(BodySizeLimitMiddleware, max_bytes=max_bytes)
    return mini


def test_body_size_limit_declared_content_length():
    client = TestClient(_build_limited_app(max_bytes=64))
    ok = client.post("/echo", content=b"a" * 32)
    assert ok.status_code == 200
    too_big = client.post("/echo", content=b"a" * 128)
    assert too_big.status_code == 413


@pytest.mark.asyncio
async def test_body_size_limit_chunked_without_content_length():
    """Chunked ASGI requests with no Content-Length must abort with 413 cleanly."""
    app = _build_limited_app(max_bytes=50)
    chunks = [b"x" * 30, b"y" * 30, b"z" * 30]
    chunk_iter = iter(chunks)
    sent_messages: list[dict] = []

    async def receive():
        try:
            data = next(chunk_iter)
            return {"type": "http.request", "body": data, "more_body": True}
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        sent_messages.append(msg)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/echo",
        "raw_path": b"/echo",
        "query_string": b"",
        "headers": [(b"transfer-encoding", b"chunked")],
    }
    await app(scope, receive, send)
    start = next(m for m in sent_messages if m["type"] == "http.response.start")
    assert start["status"] == 413


# ---------------------------------------------------------------------------
# 4. CORS & Secret Redaction
# ---------------------------------------------------------------------------

def test_cors_origins_restricted():
    assert "*" not in ALLOWED_CORS_ORIGINS
    assert "http://localhost:5173" in ALLOWED_CORS_ORIGINS
    client = TestClient(opensolen_app)
    resp = client.options(
        "/api/health",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.headers.get("access-control-allow-origin") != "https://evil.example"


def test_secret_redaction_scrubs_tokens_and_headers():
    raw = (
        "Failed auth: Bearer super_secret_token_12345 "
        "sk-1234567890abcdef ghp_1234567890abcdefghij "
        "Authorization: secret-val x-api-key=mykey123"
    )
    scrubbed = redact_text(raw)
    assert "super_secret_token_12345" not in scrubbed
    assert "sk-1234567890abcdef" not in scrubbed
    assert "ghp_1234567890abcdefghij" not in scrubbed
    assert "mykey123" not in scrubbed

    prov = redact_provider_error("custom-key-999", 401, "Bad key custom-key-999")
    assert "custom-key-999" not in prov

    nested = redact_dict({"api_key": "topsecret", "safe": "Bearer tok_abcdef123"})
    assert nested["api_key"] == "<redacted>"
    assert "tok_abcdef123" not in nested["safe"]
