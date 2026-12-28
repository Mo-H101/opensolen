import asyncio
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.chat.conversation import (
    create_conversation,
    delete_conversation,
    get_conversation,
    get_messages,
    get_messages_paginated,
    rename_conversation,
    select_branch,
)
from app.services.chat.conversation_list import get_conversations
from app.services.chat.stop_generation_service import stop_generation
from app.services.mcp.policy import approval_broker
from app.services.notebooks import get_notebook

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


class CreateConversationRequest(BaseModel):
    assistant: str = "auto"
    title: str = Field(default="New Conversation", max_length=200)
    notebook_id: Optional[int] = None
    incognito: bool = False


class RenameConversationRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


class SelectBranchRequest(BaseModel):
    message_id: Optional[int] = None
    leaf_id: Optional[int] = None


class SuppressMemoryRequest(BaseModel):
    memory_id: str = Field(..., min_length=1, max_length=128)


@router.get("")
async def list_conversations_endpoint(
    notebook_id: Optional[int] = Query(default=None),
    standalone_only: bool = Query(default=False),
):
    return {
        "conversations": get_conversations(
            notebook_id=notebook_id,
            standalone_only=standalone_only,
        )
    }


@router.post("", status_code=201)
async def create_conversation_endpoint(
    body: Optional[CreateConversationRequest] = None,
):
    req = body or CreateConversationRequest()
    if req.notebook_id is not None and get_notebook(req.notebook_id) is None:
        raise HTTPException(status_code=404, detail="Notebook not found.")

    conv = create_conversation(
        assistant=req.assistant,
        title=req.title.strip() or "New Conversation",
        notebook_id=req.notebook_id,
        incognito=req.incognito,
    )
    conv["messages"] = []
    return conv


@router.get("/{conversation_id}")
async def get_conversation_endpoint(
    conversation_id: str,
    before_id: Optional[int] = Query(default=None),
    before_seq: Optional[int] = Query(default=None),
    limit: Optional[int] = Query(default=None, ge=1, le=200),
):
    conv = get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    cursor_id = before_id if before_id is not None else before_seq
    if cursor_id is not None or limit is not None:
        page = get_messages_paginated(
            conversation_id,
            before_id=cursor_id,
            limit=limit if limit is not None else 50,
        )
        conv["messages"] = page["messages"]
        conv["has_more"] = page["has_more"]
        conv["next_before_id"] = page["next_before_id"]
    else:
        conv["messages"] = get_messages(conversation_id)
    return conv


@router.get("/{conversation_id}/messages")
async def get_conversation_messages_endpoint(
    conversation_id: str,
    before_id: Optional[int] = Query(default=None),
    before_seq: Optional[int] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    conv = get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    cursor_id = before_id if before_id is not None else before_seq
    return get_messages_paginated(
        conversation_id,
        before_id=cursor_id,
        limit=limit,
    )


@router.patch("/{conversation_id}")
async def update_conversation_endpoint(
    conversation_id: str,
    body: RenameConversationRequest,
):
    new_title = body.title.strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Title cannot be empty.")

    updated = rename_conversation(conversation_id, new_title)
    if not updated:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    conv = get_conversation(conversation_id)
    return conv


@router.post("/{conversation_id}/branch")
async def select_branch_endpoint(
    conversation_id: str,
    body: SelectBranchRequest,
):
    """
    Phase 10: Switch the active branch of `conversation_id` to the branch
    containing `message_id` (or `leaf_id`), returning the active message path
    with sibling branch metadata (`branch_index`, `branch_count`, `sibling_ids`).
    """
    target_id = body.message_id if body.message_id is not None else body.leaf_id
    if target_id is None:
        raise HTTPException(
            status_code=400,
            detail="Either message_id or leaf_id is required.",
        )

    try:
        return await asyncio.to_thread(select_branch, conversation_id, target_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{conversation_id}/export")
async def export_conversation_endpoint(
    conversation_id: str,
    format: str = Query(default="md", pattern="^(md|markdown|html|pdf)$"),
):
    from fastapi.responses import Response
    from app.services.export import (
        render_conversation_markdown,
        render_conversation_print_html,
        sanitize_export_filename,
    )

    conv = await asyncio.to_thread(get_conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    messages = await asyncio.to_thread(get_messages, conversation_id)
    notebook_name = None
    if conv.get("notebook_id") is not None:
        nb = await asyncio.to_thread(get_notebook, conv["notebook_id"])
        if nb:
            notebook_name = nb.get("name")

    fmt = format.lower()
    if fmt in ("html", "pdf"):
        pdf_mode = fmt == "pdf"
        html_doc = await asyncio.to_thread(
            render_conversation_print_html,
            conv,
            messages,
            notebook_name=notebook_name,
            pdf_mode=pdf_mode,
        )
        filename = sanitize_export_filename(conv.get("title"), "html", fallback="opensolen-chat")
        pdf_filename = sanitize_export_filename(conv.get("title"), "pdf", fallback="opensolen-chat")
        return Response(
            content=html_doc.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-OpenSolen-Export-Bridge": "print-html-m5-webview2",
                "X-OpenSolen-Export-Filename": pdf_filename,
            },
        )

    md_text = await asyncio.to_thread(
        render_conversation_markdown, conv, messages, notebook_name=notebook_name
    )
    filename = sanitize_export_filename(conv.get("title"), "md", fallback="opensolen-chat")
    return Response(
        content=md_text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{conversation_id}/messages/{message_id}/report-export")
async def export_conversation_message_research_report_endpoint(
    conversation_id: str,
    message_id: int,
    format: Literal["md", "txt", "html"] = Query(default="md"),
    pdf_mode: bool = Query(default=True),
):
    """Export a persisted Deep Research report attached to a conversation message."""
    from app.api.research import export_saved_research_report_endpoint

    return await export_saved_research_report_endpoint(
        conversation_id=conversation_id,
        message_id=message_id,
        format=format,
        pdf_mode=pdf_mode,
    )


@router.post("/{conversation_id}/extract-memory")
async def extract_memory_endpoint(conversation_id: str):
    """
    Phase 9: Distill durable facts/decisions from a conversation into a
    previewable Basic Memory note proposal WITHOUT writing to disk.
    """
    from app.services.memory_extract import (
        MemoryExtractionError,
        extract_memory_from_conversation,
    )

    try:
        return await extract_memory_from_conversation(conversation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except MemoryExtractionError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/{conversation_id}/derived-memories")
async def get_derived_memories_endpoint(conversation_id: str):
    """Return Personal Intelligence facts & directives originated by this conversation."""
    from app.services.personal_intelligence import personal_intelligence_store

    return await asyncio.to_thread(
        personal_intelligence_store.get_derived_memories_for_conversation,
        conversation_id,
    )


@router.post("/{conversation_id}/suppress-memory")
async def suppress_memory_endpoint(conversation_id: str, body: SuppressMemoryRequest):
    """Suppress a specific personal memory/directive for this conversation only."""
    from app.services.chat.conversation import suppress_memory_for_conversation

    try:
        suppressed = await asyncio.to_thread(
            suppress_memory_for_conversation,
            conversation_id,
            body.memory_id,
        )
        return {"conversation_id": conversation_id, "suppressed_memory_ids": suppressed}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class BrowserHistoryEntryRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=4096)
    title: str = Field(default="", max_length=300)
    visited_at: str = Field(default="", max_length=64)
    source: Literal["user", "agent"] = "user"


class UpdateBrowserStateRequest(BaseModel):
    current_url: Optional[str] = Field(default=None, max_length=4096)
    current_title: Optional[str] = Field(default=None, max_length=300)
    history: Optional[list[BrowserHistoryEntryRequest]] = None
    history_index: Optional[int] = None
    is_open: Optional[bool] = None


@router.get("/{conversation_id}/browser-state")
async def get_conversation_browser_state_endpoint(conversation_id: str):
    """Return persisted Live Browser URL, title, navigation history, and open state for a conversation."""
    from app.services.chat.browser_state_store import get_conversation_browser_state

    if get_conversation(conversation_id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return await asyncio.to_thread(get_conversation_browser_state, conversation_id)


@router.put("/{conversation_id}/browser-state")
async def put_conversation_browser_state_endpoint(
    conversation_id: str,
    body: UpdateBrowserStateRequest,
):
    """Persist Live Browser URL, title, navigation history (max 50), and open state for a conversation."""
    from app.services.chat.browser_state_store import save_conversation_browser_state

    if get_conversation(conversation_id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    history_payload = (
        [entry.model_dump() for entry in body.history]
        if body.history is not None
        else None
    )
    try:
        return await asyncio.to_thread(
            save_conversation_browser_state,
            conversation_id,
            current_url=body.current_url,
            current_title=body.current_title,
            history=history_payload,
            history_index=body.history_index,
            is_open=body.is_open,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{conversation_id}")
async def delete_conversation_endpoint(
    conversation_id: str,
    delete_derived_memories: bool = Query(default=False),
):
    stop_generation(conversation_id)
    approval_broker.cancel_for_conversation(conversation_id)
    deleted = delete_conversation(conversation_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    derived_deleted = {"deleted_facts": 0, "deleted_directives": 0}
    if delete_derived_memories:
        from app.services.personal_intelligence import personal_intelligence_store

        derived_deleted = await asyncio.to_thread(
            personal_intelligence_store.delete_derived_memories_for_conversation,
            conversation_id,
        )

    return {
        "deleted": True,
        "id": conversation_id,
        "deleted_derived_facts": derived_deleted["deleted_facts"],
        "deleted_derived_directives": derived_deleted["deleted_directives"],
    }
