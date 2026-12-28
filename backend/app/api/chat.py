import asyncio
import json
import logging
from typing import Any, AsyncIterator, Optional, Union

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.chat.agent_loop import (
    AgentLoopOutcome,
    _strip_continuation_overlap,
    run_agentic_stream,
)
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    get_conversation,
    get_image_records_for_messages,
    get_last_assistant_message,
    get_message,
    get_messages,
    link_message_images,
    update_message,
    update_title,
)
from app.services.chat.edit_message_service import (
    edit_message,
    prepare_edit_message,
)
from app.services.chat.regeneration_service import (
    prepare_regeneration,
    regenerate_response,
)
from app.services.browser_live import browser_live_broker
from app.services.chat.smart_intent import (
    build_contextual_search_query,
    needs_auto_web_search,
    needs_live_browser,
)
from app.services.auth import active_remote_streams
from app.services.chat.post_turn_worker import post_turn_worker
from app.services.chat.stop_generation_service import stop_generation
from app.services.chat.stream_buffer import active_stream_registry
from app.services.chat.title_generator import generate_title
from app.services.files.service import get_file_by_id
from app.services.files.validation import ALLOWED_IMAGE_MIMES
from app.services.generation.generation_manager import (
    finish_generation,
    register_generation_task,
    start_generation,
)
from app.services.knowledge.rag import abuild_rag_context
from app.services.knowledge.repository import (
    bind_sources_to_conversation,
    list_sources_by_conversation,
    list_sources_by_notebook,
)
from app.services.llm.freellmapi_client import FreeLLMAPIError, freellmapi_client
from app.services.mcp.manager import mcp_manager
from app.services.mcp.policy import approval_broker
from app.services.mode_router import resolve_model_for_mode
from app.services.notebooks import get_notebook
from app.services.profiles import resolve_mode_and_profile
from app.services.prompt_builder import aformat_multimodal_content, build_messages
from app.services.redaction import redact_text
from app.services.research import (
    build_fast_web_search_context,
    format_web_sources_payload,
    generate_research_plan,
    is_raw_pseudo_tool_reply,
    run_deep_research_stream,
    run_fast_web_search,
    strip_redundant_sources_section,
    synthesize_fallback_web_answer,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chat", tags=["chat"])


SSE_RESPONSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}
SSE_KEEPALIVE_INTERVAL_SECONDS: float = 5.0
_UNTITLED_CONVERSATION_TITLES: frozenset[str] = frozenset(
    {"", "new conversation", "new chat"}
)


async def _safe_is_disconnected(request: Optional[Request]) -> bool:
    if request is None:
        return False
    try:
        return await request.is_disconnected()
    except RuntimeError:
        return False


def _sse(event: str, data: dict) -> str:
    from app.core.redaction import secret_redactor

    safe_data = secret_redactor.redact_sse_payload(event, data)
    return f"event: {event}\ndata: {json.dumps(safe_data, ensure_ascii=False)}\n\n"


def _needs_auto_title(conv_row: Optional[dict[str, Any]]) -> bool:
    if not conv_row:
        return False
    current = str(conv_row.get("title") or "").strip().lower()
    return current in _UNTITLED_CONVERSATION_TITLES


def _extract_first_user_seed(conv_id: str, fallback: str = "") -> str:
    seed = (fallback or "").strip()
    if seed:
        return seed
    try:
        for msg in get_messages(conv_id):
            if msg.get("role") == "user":
                txt = str(msg.get("content") or "").strip()
                if txt:
                    return txt
    except Exception:
        pass
    return "Image analysis"


async def _with_sse_keepalive(
    source: AsyncIterator[str],
    interval: Optional[float] = None,
) -> AsyncIterator[str]:
    """Wrap an SSE async generator to emit `: keepalive\n\n` comments during idle waits."""
    keepalive_sec = float(interval if interval is not None else SSE_KEEPALIVE_INTERVAL_SECONDS)
    ait = source.__aiter__()
    pending: Optional[asyncio.Task[str]] = None
    try:
        while True:
            if pending is None:
                pending = asyncio.create_task(ait.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=keepalive_sec)
            if not done:
                yield ": keepalive\n\n"
                continue
            try:
                chunk = pending.result()
            except StopAsyncIteration:
                pending = None
                break
            pending = None
            yield chunk
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            try:
                await pending
            except (asyncio.CancelledError, StopAsyncIteration, Exception):
                pass
        aclose = getattr(ait, "aclose", None)
        if callable(aclose):
            try:
                await aclose()
            except Exception:
                pass


def _normalize_source_ids(
    raw_ids: Optional[list[Union[str, int]]],
) -> list[str]:
    if not raw_ids:
        return []
    return [str(sid).strip() for sid in raw_ids if str(sid).strip()]


def _merge_notebook_source_ids(
    explicit_ids: list[str],
    notebook_id: Optional[int],
    conversation_id: Optional[str] = None,
) -> list[str]:
    merged = list(explicit_ids)
    seen = set(merged)
    if notebook_id is not None:
        for src in list_sources_by_notebook(notebook_id):
            sid = str(src["id"])
            if sid not in seen:
                merged.append(sid)
                seen.add(sid)
    if conversation_id:
        for src in list_sources_by_conversation(conversation_id):
            sid = str(src["id"])
            if sid not in seen:
                merged.append(sid)
                seen.add(sid)
    return merged


class AttachedFileMeta(BaseModel):
    file_id: str = Field(..., min_length=1, max_length=128)
    source_id: Optional[str] = Field(default=None, max_length=128)
    filename: str = Field(..., min_length=1, max_length=260)
    size_bytes: Optional[int] = None
    mime_type: Optional[str] = Field(default=None, max_length=128)


class ChatStreamRequest(BaseModel):
    conversation_id: Optional[str] = Field(default=None, max_length=128)
    notebook_id: Optional[int] = None
    message: str = Field(default="", max_length=200_000)
    model: Optional[str] = Field(default=None, max_length=120)
    assistant: str = Field(default="auto", max_length=40)
    deep_think: bool = False
    agent_mode: bool = False
    web_search: bool = False
    deep_research: bool = False
    deep_research_plan_only: bool = False
    escalate: bool = False
    knowledge_source_ids: Optional[list[Union[str, int]]] = Field(default=None, max_length=100)
    attached_files: Optional[list[AttachedFileMeta]] = Field(default=None, max_length=20)
    search_all_documents: bool = False
    image_file_ids: Optional[list[str]] = Field(default=None, max_length=4)
    incognito: bool = False
    browser_open: bool = False
    browser_url: Optional[str] = Field(default=None, max_length=2048)


class StopGenerationRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=128)


class ContinueStreamRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=128)
    message_id: Optional[int] = None
    model: Optional[str] = Field(default=None, max_length=120)
    assistant: str = Field(default="auto", max_length=40)


_CONTINUE_PROMPT_WORDS: frozenset[str] = frozenset(
    {"continue", "continue.", "keep going", "go on", "resume"}
)


class RegenerateRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=128)
    message_id: Optional[int] = None
    model: Optional[str] = Field(default=None, max_length=120)
    assistant: str = Field(default="auto", max_length=40)
    deep_think: bool = False
    escalate: bool = False
    stream: bool = True
    knowledge_source_ids: Optional[list[Union[str, int]]] = Field(default=None, max_length=100)
    search_all_documents: bool = False


class EditMessageRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=128)
    message_id: int
    content: str = Field(..., min_length=1, max_length=200_000)
    model: Optional[str] = Field(default=None, max_length=120)
    assistant: str = Field(default="auto", max_length=40)
    deep_think: bool = False
    escalate: bool = False
    stream: bool = False
    knowledge_source_ids: Optional[list[Union[str, int]]] = Field(default=None, max_length=100)
    search_all_documents: bool = False


async def _retrieve_rag_if_requested(
    query: str,
    knowledge_source_ids: Optional[list[Union[str, int]]],
    search_all_documents: bool,
    notebook_id: Optional[int] = None,
    conversation_id: Optional[str] = None,
) -> tuple[str, list[dict]]:
    explicit_ids = _normalize_source_ids(knowledge_source_ids)
    source_ids = _merge_notebook_source_ids(
        explicit_ids, notebook_id, conversation_id=conversation_id
    )
    if not source_ids and not search_all_documents:
        return "", []
    if not source_ids:
        from app.services.personal_intelligence import is_trivial_smalltalk

        if is_trivial_smalltalk(query):
            return "", []
    try:
        result = await abuild_rag_context(
            query,
            source_ids=source_ids if source_ids else None,
        )
        return result.get("context") or "", result.get("sources") or []
    except Exception:
        logger.exception("RAG retrieval failed; proceeding without document context.")
        return "", []


@router.post("/stream")
async def chat_stream_endpoint(
    body: ChatStreamRequest,
    request: Request,
):
    raw_image_ids = [
        str(fid).strip()
        for fid in (body.image_file_ids or [])
        if str(fid).strip()
    ]
    # Deduplicate preserving order (max 4 images)
    image_ids: list[str] = list(dict.fromkeys(raw_image_ids))[:4]
    attached_files_payload: list[dict[str, Any]] = [
        item.model_dump(exclude_none=True) for item in (body.attached_files or [])
    ]
    explicit_source_ids = _normalize_source_ids(body.knowledge_source_ids)
    for item in attached_files_payload:
        sid = str(item.get("source_id") or "").strip()
        if sid and sid not in explicit_source_ids:
            explicit_source_ids.append(sid)
    message_text = body.message or ""

    if not message_text.strip() and not image_ids and not attached_files_payload and not explicit_source_ids:
        raise HTTPException(
            status_code=422,
            detail="Message text or at least one file or image attachment is required.",
        )
    effective_message_text = (
        message_text.strip()
        if message_text.strip()
        else (
            "Summarize and explain the key contents of the attached file(s)."
            if (attached_files_payload or explicit_source_ids)
            else message_text
        )
    )

    # Validate referenced image files exist and are allowed images
    current_image_records: list[dict[str, Any]] = []
    for fid in image_ids:
        file_rec = await asyncio.to_thread(get_file_by_id, fid)
        if file_rec is None:
            raise HTTPException(status_code=400, detail=f"Image attachment '{fid}' not found.")
        mime = str(file_rec.get("mime_type") or "").lower()
        if mime not in ALLOWED_IMAGE_MIMES:
            raise HTTPException(status_code=415, detail=f"Attachment '{fid}' is not a valid image.")
        current_image_records.append(file_rec)

    conv_id = body.conversation_id
    is_new_chat = False
    resolved_notebook_id: Optional[int] = body.notebook_id
    is_incognito = bool(body.incognito)
    suppressed_memory_ids: set[str] = set()

    if not conv_id:
        conv = create_conversation(
            assistant=body.assistant,
            title="New Conversation",
            notebook_id=resolved_notebook_id,
            incognito=is_incognito,
        )
        conv_id = conv["id"]
        is_new_chat = True
    else:
        existing = get_conversation(conv_id)
        if existing is None:
            create_conversation(
                assistant=body.assistant,
                title="New Conversation",
                conversation_id=conv_id,
                notebook_id=resolved_notebook_id,
                incognito=is_incognito,
            )
            is_new_chat = True
        else:
            if resolved_notebook_id is None:
                resolved_notebook_id = existing.get("notebook_id")
            existing_msgs = get_messages(conv_id)
            # Incognito flag is locked once the first message is sent
            is_incognito = bool(existing.get("incognito", False))
            suppressed_memory_ids = set(existing.get("suppressed_memory_ids") or [])
            if len(existing_msgs) == 0 and (
                not existing.get("title")
                or existing["title"] == "New Conversation"
            ):
                is_new_chat = True

    notebook = (
        get_notebook(resolved_notebook_id)
        if resolved_notebook_id is not None
        else None
    )

    prior_history = get_messages(conv_id)

    # Smooth "continue" awareness: if user simply types "continue" when the latest
    # assistant message in this thread is marked incomplete, continue it in place.
    if (
        not is_new_chat
        and not image_ids
        and message_text.strip().lower() in _CONTINUE_PROMPT_WORDS
    ):
        last_asst = get_last_assistant_message(conv_id)
        if last_asst is not None and last_asst.get("incomplete") is True:
            return await _start_continue_stream_response(
                conversation_id=conv_id,
                target_message=last_asst,
                explicit_model=body.model,
                assistant=body.assistant,
                request=request,
            )

    # Bind newly attached documents to this conversation so follow-up turns keep full access
    if explicit_source_ids:
        await asyncio.to_thread(bind_sources_to_conversation, explicit_source_ids, conv_id)

    user_metadata: dict[str, Any] = {}
    if attached_files_payload:
        user_metadata["attached_files"] = attached_files_payload

    # Persist user message to SQLite BEFORE starting LLM/agent turn so a refresh never loses it
    user_message_id = add_message(
        conv_id,
        body.assistant,
        "user",
        message_text,
        metadata=user_metadata or None,
    )
    linked_images = (
        await asyncio.to_thread(
            link_message_images,
            user_message_id,
            image_ids,
            conv_id,
            resolved_notebook_id,
        )
        if image_ids
        else []
    )

    # Encode any prior history images and current turn images off the event loop
    history_msg_ids = [
        int(m["id"])
        for m in prior_history
        if m.get("role") == "user" and m.get("id") is not None and m.get("images")
    ]
    history_multimodal_map: dict[int, Any] = {}
    if history_msg_ids:
        hist_img_records = await asyncio.to_thread(
            get_image_records_for_messages, history_msg_ids
        )
        for m in prior_history:
            mid = m.get("id")
            if mid is not None and int(mid) in hist_img_records:
                history_multimodal_map[int(mid)] = await aformat_multimodal_content(
                    str(m.get("content") or ""),
                    hist_img_records[int(mid)],
                )

    current_message_payload = await aformat_multimodal_content(
        effective_message_text,
        current_image_records,
    )

    knowledge_context, rag_sources = await _retrieve_rag_if_requested(
        effective_message_text,
        explicit_source_ids or body.knowledge_source_ids,
        body.search_all_documents,
        notebook_id=resolved_notebook_id,
        conversation_id=conv_id,
    )

    has_attachments = bool(
        rag_sources
        or explicit_source_ids
        or attached_files_payload
        or body.search_all_documents
        or image_ids
    )
    has_images = bool(current_image_records or history_multimodal_map)

    profile, resolved_mode, is_auto_mode, mode_reason = resolve_mode_and_profile(
        body.assistant,
        message=effective_message_text,
        recent_messages=prior_history,
        has_attachments=has_attachments,
    )

    auto_live_browser = bool(
        not body.deep_research
        and not body.agent_mode
        and effective_message_text.strip()
        and needs_live_browser(effective_message_text, browser_open=body.browser_open)
    )
    auto_web_search = bool(
        not body.web_search
        and not body.deep_research
        and not body.agent_mode
        and not auto_live_browser
        and effective_message_text.strip()
        and needs_auto_web_search(effective_message_text, recent_messages=prior_history)
    )
    should_run_web_search = bool(
        (body.web_search or auto_web_search)
        and not body.deep_research
        and effective_message_text.strip()
    )

    live_models = await freellmapi_client.aget_cached_model_ids(refresh_if_stale=True)
    routing_decision = resolve_model_for_mode(
        resolved_mode,
        explicit_model=body.model,
        profile_model=profile.get("model"),
        agent_mode=body.agent_mode,
        escalate=body.escalate,
        has_images=has_images,
        available_models=live_models or None,
    )
    selected_model = routing_decision["model"]
    model_candidates = routing_decision["candidates"]
    routing_tier = routing_decision["tier"]
    temperature = float(profile.get("temperature", 0.4))

    # Decouple generation from the HTTP socket via a tracked background task
    cancel_event = start_generation(conv_id)
    active_stream_registry.start_stream(conv_id)

    async def _run_background_generation() -> None:
        stream_reg_id, _ = active_remote_streams.register(
            cancel_event=cancel_event,
            on_cancel=lambda cid=conv_id: stop_generation(cid),
        )
        outcome = AgentLoopOutcome()
        assistant_msg_id: Optional[int] = None
        meta_emitted = False
        linked_assistant_images: list[dict[str, Any]] = []
        executed_tool_calls: list[dict[str, Any]] = []

        def _publish(event_name: str, payload: dict[str, Any]) -> None:
            active_stream_registry.publish(conv_id, event_name, payload)

        def _persist_tool_progress_snapshot() -> None:
            nonlocal assistant_msg_id
            if not executed_tool_calls or get_conversation(conv_id) is None:
                return
            snap_meta: dict[str, Any] = {
                "tool_calls": list(executed_tool_calls),
                "in_progress": True,
            }
            if structured_web_sources:
                snap_meta["web_sources"] = structured_web_sources
                snap_meta["sources"] = structured_web_sources
            try:
                if assistant_msg_id is None:
                    assistant_msg_id = add_message(
                        conv_id,
                        body.assistant,
                        "assistant",
                        outcome.final_text or "",
                        routed_via=outcome.routed_via,
                        metadata=snap_meta,
                    )
                else:
                    update_message(
                        assistant_msg_id,
                        outcome.final_text or "",
                        routed_via=outcome.routed_via,
                        metadata=snap_meta,
                    )
            except Exception:
                pass

        try:
            _publish(
                "conversation",
                {
                    "conversation_id": conv_id,
                    "user_message_id": user_message_id,
                    "notebook_id": resolved_notebook_id,
                    "incognito": is_incognito,
                    "images": linked_images,
                    "attached_files": attached_files_payload,
                },
            )
            if is_new_chat:
                _publish(
                    "new_thread_created",
                    {
                        "conversation_id": conv_id,
                        "title": "New Conversation",
                        "assistant": body.assistant,
                        "notebook_id": resolved_notebook_id,
                        "incognito": is_incognito,
                    },
                )

            web_search_context = ""
            effective_search_query = ""
            structured_web_sources: list[dict[str, Any]] = []
            generated_research_plan: Optional[dict[str, Any]] = None
            if should_run_web_search:
                _publish(
                    "status",
                    {
                        "stage": "web_search",
                        "message": "Searching the web…",
                        "auto_web_search": auto_web_search,
                    },
                )
                try:
                    search_query = build_contextual_search_query(
                        effective_message_text, prior_history
                    )
                    effective_search_query = search_query or effective_message_text
                    web_search_sources, _ws_warnings = await run_fast_web_search(
                        effective_search_query
                    )
                    structured_web_sources = format_web_sources_payload(web_search_sources, used=True)
                    web_search_context = build_fast_web_search_context(
                        effective_search_query, web_search_sources
                    )
                    _publish(
                        "status",
                        {
                            "stage": "web_search_done",
                            "message": "Searched the web",
                            "auto_web_search": auto_web_search,
                            "source_count": len(structured_web_sources),
                        },
                    )
                except Exception:
                    logger.exception("Fast web search failed; proceeding with normal chat.")

            applied_memories: list[dict[str, Any]] = []
            personal_memory_context = ""
            active_browser_context = ""
            if not is_incognito:
                try:
                    from app.services.personal_intelligence import (
                        get_memory_privacy_flags,
                        personal_intelligence_store,
                    )

                    mem_flags = get_memory_privacy_flags()
                    mem_res = await asyncio.to_thread(
                        personal_intelligence_store.retrieve_memory_context,
                        effective_message_text,
                        active_persona=body.assistant if body.assistant != "auto" else resolved_mode,
                        workspace_id=str(settings.workspace_path),
                        cross_chat_memory_enabled=mem_flags["cross_chat_memory_enabled"],
                        personal_intelligence_enabled=mem_flags["personal_intelligence_enabled"],
                        workspace_strict=mem_flags["memory_workspace_strict"],
                        incognito=is_incognito,
                        suppressed_memory_ids=suppressed_memory_ids,
                    )
                    personal_memory_context = mem_res.get("untrusted_context") or ""
                    applied_memories = mem_res.get("applied_memories") or []
                    if applied_memories:
                        _publish(
                            "memory_applied",
                            {
                                "memories": applied_memories,
                                "token_estimate": mem_res.get("token_estimate", 0),
                            },
                        )
                except Exception:
                    logger.debug("Personal intelligence retrieval skipped due to error.", exc_info=True)

            if not body.deep_research:
                try:
                    from app.services.personal_intelligence import is_trivial_smalltalk
                    from app.services.chat.browser_state_store import (
                        get_conversation_browser_state,
                        is_valid_browser_url,
                    )

                    if effective_message_text.strip() and not is_trivial_smalltalk(effective_message_text):
                        saved_browser = await asyncio.to_thread(
                            get_conversation_browser_state, conv_id
                        )
                        active_url = ""
                        active_title = ""
                        if body.browser_open and body.browser_url and is_valid_browser_url(body.browser_url):
                            active_url = str(body.browser_url).strip()
                            if saved_browser.get("current_url") == active_url:
                                active_title = str(saved_browser.get("current_title") or "").strip()
                        elif saved_browser.get("current_url") and is_valid_browser_url(saved_browser["current_url"]):
                            active_url = str(saved_browser["current_url"]).strip()
                            active_title = str(saved_browser.get("current_title") or "").strip()
                        if active_url:
                            active_browser_context = (
                                f"{active_title} ({active_url})" if active_title else active_url
                            )
                except Exception:
                    logger.debug("Saved browser state lookup skipped.", exc_info=True)

            prompt = build_messages(
                messages=prior_history,
                message=current_message_payload,
                profile=profile,
                knowledge_context=knowledge_context,
                deep_think=body.deep_think,
                memory_connected=not is_incognito,
                notebook=notebook,
                agent_mode=body.agent_mode,
                history_multimodal_map=history_multimodal_map,
                web_search_context=web_search_context,
                personal_memory_context=personal_memory_context,
                active_browser_context=active_browser_context,
            )

            if body.deep_research and body.deep_research_plan_only:
                _publish(
                    "research_progress",
                    {
                        "stage": "planning",
                        "message": "Drafting adaptive research plan…",
                        "queries": [],
                        "sources": [],
                        "source_count": 0,
                    },
                )
                generated_research_plan = await generate_research_plan(
                    message_text,
                    conversation_id=conv_id,
                    model=body.model,
                    escalate=body.escalate,
                )
                outcome.final_text = generated_research_plan["overview"]
                _publish("research_plan", generated_research_plan)
            elif body.deep_research:
                async for event_name, event_data in run_deep_research_stream(
                    topic=message_text,
                    model=body.model,
                    escalate=body.escalate,
                    notebook=notebook,
                    cancel_event=cancel_event,
                    request=None,
                    outcome=outcome,
                ):
                    if event_name == "meta":
                        meta_emitted = True
                    _publish(event_name, event_data)
            else:
                if rag_sources:
                    _publish("sources", {"sources": rag_sources})

                agent_stream_kwargs: dict[str, Any] = {
                    "conversation_id": conv_id,
                    "assistant": body.assistant,
                    "prompt_messages": prompt,
                    "model": selected_model,
                    "model_candidates": model_candidates,
                    "temperature": temperature,
                    "cancel_event": cancel_event,
                    "request": None,
                    "outcome": outcome,
                    "persist_tool_messages": True,
                    "agent_mode": body.agent_mode,
                }
                if body.browser_open:
                    agent_stream_kwargs["browser_open"] = True
                    if body.browser_url:
                        agent_stream_kwargs["browser_url"] = body.browser_url
                if structured_web_sources:
                    agent_stream_kwargs["web_search_sources"] = structured_web_sources
                    agent_stream_kwargs["web_search_query"] = (
                        effective_search_query or effective_message_text
                    )

                async for event_name, event_data in run_agentic_stream(**agent_stream_kwargs):
                    if event_name == "meta":
                        meta_emitted = True
                        enriched = {
                            **event_data,
                            "mode": resolved_mode,
                            "auto_mode": is_auto_mode,
                            "mode_reason": mode_reason,
                            "routing_tier": routing_tier,
                            "escalated": body.escalate,
                            "auto_web_search": auto_web_search,
                        }
                        _publish("meta", enriched)
                    else:
                        if event_name == "tool_start":
                            tc_id = str(event_data.get("id") or f"tool-{len(executed_tool_calls) + 1}")
                            executed_tool_calls.append(
                                {
                                    "id": tc_id,
                                    "name": str(event_data.get("name") or "tool"),
                                    "arguments": event_data.get("arguments") if isinstance(event_data.get("arguments"), dict) else {},
                                    "status": "running",
                                }
                            )
                            _persist_tool_progress_snapshot()
                        elif event_name == "tool_result":
                            tc_id = str(event_data.get("id") or "")
                            matched = next((t for t in executed_tool_calls if t.get("id") == tc_id), None)
                            status_val = "done" if event_data.get("ok", True) else "error"
                            if matched is not None:
                                matched["status"] = status_val
                                matched["summary"] = str(event_data.get("summary") or event_data.get("result_preview") or "")[:240]
                                matched["ok"] = bool(event_data.get("ok", True))
                            else:
                                executed_tool_calls.append(
                                    {
                                        "id": tc_id or f"tool-{len(executed_tool_calls) + 1}",
                                        "name": str(event_data.get("name") or "tool"),
                                        "arguments": {},
                                        "status": status_val,
                                        "summary": str(event_data.get("summary") or event_data.get("result_preview") or "")[:240],
                                        "ok": bool(event_data.get("ok", True)),
                                    }
                                )
                            _persist_tool_progress_snapshot()
                        _publish(event_name, event_data)

                if not structured_web_sources and outcome.captured_web_sources:
                    structured_web_sources = list(outcome.captured_web_sources)

                if structured_web_sources:
                    if outcome.final_text and is_raw_pseudo_tool_reply(outcome.final_text):
                        outcome.final_text = synthesize_fallback_web_answer(
                            effective_search_query or effective_message_text,
                            structured_web_sources,
                        )
                    elif outcome.final_text:
                        outcome.final_text = strip_redundant_sources_section(outcome.final_text)
                    _publish(
                        "sources",
                        {
                            "sources": rag_sources or [],
                            "web_sources": structured_web_sources,
                        },
                    )

            if not meta_emitted:
                _publish(
                    "meta",
                    {
                        "routed_via": outcome.routed_via,
                        "served_provider": outcome.served_provider,
                        "served_model": outcome.served_model,
                        "fallback_attempts": outcome.fallback_attempts,
                        "fallback_trail_summary": outcome.fallback_trail_summary,
                        "mode": "research" if body.deep_research else resolved_mode,
                        "auto_mode": False if body.deep_research else is_auto_mode,
                        "mode_reason": "Deep Research Mode" if body.deep_research else mode_reason,
                        "routing_tier": routing_tier,
                        "escalated": body.escalate,
                        "auto_web_search": auto_web_search,
                    },
                )

        except asyncio.CancelledError:
            outcome.stopped = True
        except FreeLLMAPIError as exc:
            err_lower = str(exc).lower()
            is_rate_limit = any(tok in err_lower for tok in ("429", "rate limit", "cooldown", "free limit", "exhaust"))
            if outcome.final_text.strip():
                outcome.incomplete = True
                outcome.incomplete_reason = "rate_limit" if is_rate_limit else "provider_error"
                outcome.resume_available = True
            else:
                _publish("error", {"error": redact_text(str(exc)), "rate_limited": is_rate_limit})
        except Exception as exc:
            logger.exception("Unexpected error in chat stream for %s: %s", conv_id, redact_text(str(exc)))
            if outcome.final_text.strip():
                outcome.incomplete = True
                outcome.incomplete_reason = "provider_error"
                outcome.resume_available = True
            else:
                _publish("error", {"error": "An internal error occurred while generating the response."})
        finally:
            active_remote_streams.unregister(stream_reg_id)
            finish_generation(conv_id)
            approval_broker.cancel_for_conversation(conv_id)
            if browser_live_broker.is_agent_browsing(conv_id):
                _publish("browser_state", browser_live_broker.mark_agent_idle(conv_id))

            msg_metadata: dict[str, Any] = {}
            if outcome.incomplete:
                msg_metadata.update(
                    {
                        "incomplete": True,
                        "incomplete_reason": outcome.incomplete_reason or "rate_limit",
                        "resume_available": True,
                    }
                )
            if structured_web_sources:
                msg_metadata["web_sources"] = structured_web_sources
                msg_metadata["sources"] = structured_web_sources
            if executed_tool_calls:
                msg_metadata["tool_calls"] = list(executed_tool_calls)
            if applied_memories:
                msg_metadata["applied_memories"] = list(applied_memories)
            if generated_research_plan is not None:
                msg_metadata["research_plan"] = generated_research_plan
                msg_metadata["status"] = "awaiting_approval"
            if outcome.served_provider:
                msg_metadata["served_provider"] = outcome.served_provider
            if outcome.served_model:
                msg_metadata["served_model"] = outcome.served_model
            if outcome.fallback_attempts > 0:
                msg_metadata["fallback_attempts"] = outcome.fallback_attempts
            if outcome.fallback_trail_summary:
                msg_metadata["fallback_trail_summary"] = outcome.fallback_trail_summary

            should_save_assistant = bool(
                outcome.final_text
                or outcome.captured_images
                or outcome.incomplete
                or generated_research_plan
                or executed_tool_calls
            )
            if should_save_assistant and get_conversation(conv_id) is not None:
                if assistant_msg_id is not None:
                    update_message(
                        assistant_msg_id,
                        outcome.final_text,
                        routed_via=outcome.routed_via,
                        metadata=msg_metadata or None,
                        clear_metadata=not bool(msg_metadata),
                    )
                else:
                    assistant_msg_id = add_message(
                        conv_id,
                        body.assistant,
                        "assistant",
                        outcome.final_text,
                        routed_via=outcome.routed_via,
                        metadata=msg_metadata or None,
                    )
                if outcome.captured_images:
                    linked_assistant_images = await asyncio.to_thread(
                        link_message_images,
                        assistant_msg_id,
                        [img["file_id"] for img in outcome.captured_images],
                        conv_id,
                        resolved_notebook_id,
                    )

        if outcome.incomplete:
            _publish(
                "partial_saved",
                {
                    "conversation_id": conv_id,
                    "message_id": assistant_msg_id,
                    "incomplete": True,
                    "incomplete_reason": outcome.incomplete_reason or "rate_limit",
                    "resume_available": True,
                },
            )

        # Dispatch post-answer title generation & memory extraction strictly out-of-band
        # so the SSE stream emits `done` and closes in < 250ms after the final token.
        if (is_new_chat or _needs_auto_title(get_conversation(conv_id))) and not outcome.stopped:
            title_seed = _extract_first_user_seed(conv_id, fallback=effective_message_text)
            attached_names = [
                str(f.get("filename") or "").strip()
                for f in attached_files_payload
                if f.get("filename")
            ]
            post_turn_worker.enqueue_title(
                conversation_id=conv_id,
                title_seed=title_seed,
                model=selected_model,
                assistant_reply=outcome.final_text,
                attached_filenames=attached_names or None,
                title_fn=generate_title,
            )

        if not is_incognito and not outcome.stopped and message_text.strip():
            prior_asst_text = ""
            for prev_m in reversed(prior_history):
                if prev_m.get("role") == "assistant":
                    prior_asst_text = str(prev_m.get("content") or "")
                    break
            post_turn_worker.enqueue_memory_extraction(
                conversation_id=conv_id,
                user_message_id=user_message_id,
                user_message=message_text,
                prior_assistant=prior_asst_text,
                user_metadata=user_metadata,
                workspace_id=str(settings.workspace_path),
                incognito=is_incognito,
            )

        done_payload: dict[str, Any] = {
            "conversation_id": conv_id,
            "message_id": assistant_msg_id,
            "routed_via": outcome.routed_via,
            "served_provider": outcome.served_provider,
            "served_model": outcome.served_model,
            "fallback_attempts": outcome.fallback_attempts,
            "fallback_trail_summary": outcome.fallback_trail_summary,
            "mode": "research" if body.deep_research else resolved_mode,
            "auto_mode": False if body.deep_research else is_auto_mode,
            "stopped": outcome.stopped,
            "incomplete": outcome.incomplete,
            "incomplete_reason": outcome.incomplete_reason,
            "resume_available": outcome.resume_available,
            "incognito": is_incognito,
        }
        if applied_memories:
            done_payload["applied_memories"] = applied_memories
        if linked_assistant_images:
            done_payload["images"] = linked_assistant_images
        if generated_research_plan is not None:
            done_payload["research_plan"] = generated_research_plan
        _publish("done", done_payload)
        active_stream_registry.finish_stream(conv_id, cancelled=outcome.stopped)

    bg_task = asyncio.create_task(_run_background_generation())
    active_stream_registry.set_task(conv_id, bg_task)
    register_generation_task(conv_id, bg_task)

    async def subscriber_stream() -> AsyncIterator[str]:
        async for seq, event_name, event_data in active_stream_registry.subscribe(
            conv_id,
            after_seq=0,
        ):
            if await _safe_is_disconnected(request):
                break
            yield f"id: {seq}\n{_sse(event_name, event_data)}"

    return StreamingResponse(
        _with_sse_keepalive(subscriber_stream()),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


async def _start_continue_stream_response(
    *,
    conversation_id: str,
    target_message: dict[str, Any],
    explicit_model: Optional[str],
    assistant: str,
    request: Request,
) -> StreamingResponse:
    conv = get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    target_msg_id = int(target_message["id"])
    existing_content = str(target_message.get("content") or "")
    all_msgs = get_messages(conversation_id)
    prior_before_target: list[dict[str, Any]] = []
    for m in all_msgs:
        if int(m["id"]) == target_msg_id:
            break
        prior_before_target.append(m)

    profile, resolved_mode, is_auto_mode, mode_reason = resolve_mode_and_profile(
        assistant or conv.get("assistant") or "auto",
        message=existing_content,
        recent_messages=prior_before_target,
    )
    notebook_id = conv.get("notebook_id")
    notebook = get_notebook(notebook_id) if notebook_id is not None else None
    base_prompt = build_messages(
        messages=prior_before_target,
        message="",
        profile=profile,
        memory_connected=True,
        notebook=notebook,
    )
    # Remove empty trailing user message added by build_messages when message=""
    if base_prompt and base_prompt[-1].get("role") == "user" and not str(base_prompt[-1].get("content") or "").strip():
        base_prompt.pop()
    base_prompt.append({"role": "assistant", "content": existing_content})
    base_prompt.append(
        {
            "role": "system",
            "content": (
                "Continue seamlessly from the exact point where the previous assistant "
                "message stopped. Do NOT repeat text already written."
            ),
        }
    )

    live_models = await freellmapi_client.aget_cached_model_ids(refresh_if_stale=True)
    routing_decision = resolve_model_for_mode(
        resolved_mode,
        explicit_model=explicit_model,
        profile_model=profile.get("model"),
        available_models=live_models or None,
    )
    selected_model = routing_decision["model"]
    model_candidates = routing_decision["candidates"]
    routing_tier = routing_decision["tier"]
    temperature = float(profile.get("temperature", 0.4))

    cancel_event = start_generation(conversation_id)
    active_stream_registry.start_stream(conversation_id)

    async def _run_continue_background() -> None:
        stream_reg_id, _ = active_remote_streams.register(
            cancel_event=cancel_event,
            on_cancel=lambda cid=conversation_id: stop_generation(cid),
        )
        outcome = AgentLoopOutcome()
        continuation_parts: list[str] = []
        need_overlap_trim = True
        meta_emitted = False

        def _publish(event_name: str, payload: dict[str, Any]) -> None:
            active_stream_registry.publish(conversation_id, event_name, payload)

        try:
            _publish(
                "status",
                {"stage": "continuing", "message": "Continuing response…"},
            )
            async for event_name, event_data in run_agentic_stream(
                conversation_id=conversation_id,
                assistant=assistant,
                prompt_messages=base_prompt,
                model=selected_model,
                model_candidates=model_candidates,
                temperature=temperature,
                cancel_event=cancel_event,
                request=None,
                outcome=outcome,
                persist_tool_messages=False,
                agent_mode=False,
            ):
                if event_name == "meta":
                    meta_emitted = True
                    _publish(
                        "meta",
                        {
                            **event_data,
                            "mode": resolved_mode,
                            "auto_mode": is_auto_mode,
                            "mode_reason": mode_reason,
                            "routing_tier": routing_tier,
                        },
                    )
                elif event_name == "delta":
                    delta_text = str(event_data.get("content") or "")
                    if delta_text and need_overlap_trim:
                        delta_text = _strip_continuation_overlap(existing_content, delta_text)
                        need_overlap_trim = False
                    if delta_text:
                        continuation_parts.append(delta_text)
                        _publish("delta", {**event_data, "content": delta_text})
                    elif event_data.get("reasoning"):
                        _publish("delta", {"reasoning": event_data["reasoning"]})
                else:
                    _publish(event_name, event_data)

            if not meta_emitted:
                _publish(
                    "meta",
                    {
                        "routed_via": outcome.routed_via or target_message.get("routed_via"),
                        "mode": resolved_mode,
                        "auto_mode": is_auto_mode,
                        "mode_reason": mode_reason,
                        "routing_tier": routing_tier,
                    },
                )
        except asyncio.CancelledError:
            outcome.stopped = True
        except FreeLLMAPIError as exc:
            outcome.incomplete = True
            outcome.incomplete_reason = (
                "rate_limit"
                if "429" in str(exc).lower() or "rate" in str(exc).lower()
                else "provider_error"
            )
            outcome.resume_available = True
        except Exception as exc:
            logger.exception("Unexpected error in continue stream for %s: %s", conversation_id, redact_text(str(exc)))
            outcome.incomplete = True
            outcome.incomplete_reason = "provider_error"
            outcome.resume_available = True
        finally:
            active_remote_streams.unregister(stream_reg_id)
            finish_generation(conversation_id)
            approval_broker.cancel_for_conversation(conversation_id)

            appended = "".join(continuation_parts)
            combined = existing_content + appended
            still_incomplete = bool(outcome.incomplete or outcome.stopped or not appended.strip())
            next_meta: Optional[dict[str, Any]] = None
            if still_incomplete:
                next_meta = {
                    "incomplete": True,
                    "incomplete_reason": outcome.incomplete_reason or ("stopped" if outcome.stopped else "rate_limit"),
                    "resume_available": True,
                }
            if get_conversation(conversation_id) is not None:
                update_message(
                    target_msg_id,
                    combined,
                    routed_via=outcome.routed_via or target_message.get("routed_via"),
                    metadata=next_meta if still_incomplete else None,
                    clear_metadata=not still_incomplete,
                )

        if still_incomplete:
            _publish(
                "partial_saved",
                {
                    "conversation_id": conversation_id,
                    "message_id": target_msg_id,
                    "incomplete": True,
                    "incomplete_reason": outcome.incomplete_reason or "rate_limit",
                    "resume_available": True,
                },
            )

        _publish(
            "done",
            {
                "conversation_id": conversation_id,
                "message_id": target_msg_id,
                "routed_via": outcome.routed_via or target_message.get("routed_via"),
                "mode": resolved_mode,
                "auto_mode": is_auto_mode,
                "stopped": outcome.stopped,
                "incomplete": still_incomplete,
                "incomplete_reason": outcome.incomplete_reason if still_incomplete else None,
                "resume_available": still_incomplete,
            },
        )
        active_stream_registry.finish_stream(conversation_id, cancelled=outcome.stopped)

    bg_task = asyncio.create_task(_run_continue_background())
    active_stream_registry.set_task(conversation_id, bg_task)
    register_generation_task(conversation_id, bg_task)

    async def subscriber_stream() -> AsyncIterator[str]:
        async for seq, event_name, event_data in active_stream_registry.subscribe(
            conversation_id,
            after_seq=0,
        ):
            if await _safe_is_disconnected(request):
                break
            yield f"id: {seq}\n{_sse(event_name, event_data)}"

    return StreamingResponse(
        _with_sse_keepalive(subscriber_stream()),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


@router.post("/continue")
async def chat_continue_endpoint(
    body: ContinueStreamRequest,
    request: Request,
):
    """
    Continue a saved incomplete assistant message in place, streaming via
    ActiveStreamRegistry and updating the saved SQLite row on completion.
    """
    conv = get_conversation(body.conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    target = (
        get_message(body.message_id)
        if body.message_id is not None
        else get_last_assistant_message(body.conversation_id)
    )
    if target is None or target.get("conversation_id") != body.conversation_id or target.get("role") != "assistant":
        raise HTTPException(status_code=404, detail="Assistant message not found.")
    return await _start_continue_stream_response(
        conversation_id=body.conversation_id,
        target_message=target,
        explicit_model=body.model,
        assistant=body.assistant,
        request=request,
    )


@router.get("/streams/active")
async def list_active_streams_endpoint():
    """Return all conversation IDs that currently have an active background stream."""
    return {
        "active_conversation_ids": active_stream_registry.list_active_conversation_ids()
    }


@router.get("/streams/{conversation_id}")
async def resume_chat_stream_endpoint(
    conversation_id: str,
    request: Request,
    after_seq: int = 0,
):
    """
    Reattach to an active (or recently completed) chat SSE stream by `conversation_id`.
    Replays buffered events with `seq > after_seq` and streams live events until completion.
    """
    session = active_stream_registry.get_session(conversation_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="No active stream for this conversation.",
        )

    async def resume_stream() -> AsyncIterator[str]:
        async for seq, event_name, event_data in active_stream_registry.subscribe(
            conversation_id,
            after_seq=max(0, int(after_seq)),
        ):
            if await _safe_is_disconnected(request):
                break
            yield f"id: {seq}\n{_sse(event_name, event_data)}"

    return StreamingResponse(
        _with_sse_keepalive(resume_stream()),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


@router.post("/stop")
async def chat_stop_endpoint(body: StopGenerationRequest):
    approval_broker.cancel_for_conversation(body.conversation_id)
    result = stop_generation(body.conversation_id)
    bg_task = active_stream_registry.get_task(body.conversation_id)
    if bg_task is None or bg_task.done():
        active_stream_registry.cancel_stream(body.conversation_id)
    return result


@router.post("/regenerate")
async def chat_regenerate_endpoint(
    body: RegenerateRequest,
    request: Request,
):
    stop_generation(body.conversation_id)
    approval_broker.cancel_for_conversation(body.conversation_id)
    source_ids = _normalize_source_ids(body.knowledge_source_ids)
    if not body.stream:
        try:
            return await regenerate_response(
                conversation_id=body.conversation_id,
                assistant=body.assistant,
                model=body.model,
                deep_think=body.deep_think,
                escalate=body.escalate,
                knowledge_source_ids=source_ids if source_ids else None,
                search_all_documents=body.search_all_documents,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except FreeLLMAPIError as exc:
            raise HTTPException(status_code=502, detail=str(exc))

    try:
        (
            target,
            branch_parent_id,
            prompt,
            version,
            profile,
            rag_sources,
            resolved_mode,
            is_auto_mode,
            mode_reason,
            has_images,
        ) = await prepare_regeneration(
            conversation_id=body.conversation_id,
            assistant=body.assistant,
            message_id=body.message_id,
            deep_think=body.deep_think,
            knowledge_source_ids=source_ids if source_ids else None,
            search_all_documents=body.search_all_documents,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    live_models = await freellmapi_client.aget_cached_model_ids(refresh_if_stale=True)
    routing_decision = resolve_model_for_mode(
        resolved_mode,
        explicit_model=body.model,
        profile_model=profile.get("model"),
        escalate=body.escalate,
        has_images=has_images,
        available_models=live_models or None,
    )
    selected_model = routing_decision["model"]
    model_candidates = routing_decision["candidates"]
    routing_tier = routing_decision["tier"]
    temperature = float(profile.get("temperature", 0.4))

    conv_id = body.conversation_id
    cancel_event = start_generation(conv_id)
    active_stream_registry.start_stream(conv_id)

    async def _run_regen_background() -> None:
        stream_reg_id, _ = active_remote_streams.register(
            cancel_event=cancel_event,
            on_cancel=lambda cid=conv_id: stop_generation(cid),
        )
        outcome = AgentLoopOutcome()
        new_assistant_msg_id: Optional[int] = None
        meta_emitted = False
        linked_regen_images: list[dict[str, Any]] = []

        def _publish(event_name: str, payload: dict[str, Any]) -> None:
            active_stream_registry.publish(conv_id, event_name, payload)

        try:
            if rag_sources:
                _publish("sources", {"sources": rag_sources})

            async for event_name, event_data in run_agentic_stream(
                conversation_id=conv_id,
                assistant=body.assistant,
                prompt_messages=prompt,
                model=selected_model,
                model_candidates=model_candidates,
                temperature=temperature,
                cancel_event=cancel_event,
                request=None,
                outcome=outcome,
                persist_tool_messages=False,
            ):
                if event_name == "meta":
                    meta_emitted = True
                    _publish(
                        "meta",
                        {
                            **event_data,
                            "mode": resolved_mode,
                            "auto_mode": is_auto_mode,
                            "mode_reason": mode_reason,
                            "routing_tier": routing_tier,
                            "escalated": body.escalate,
                        },
                    )
                else:
                    _publish(event_name, event_data)

            if not meta_emitted:
                _publish(
                    "meta",
                    {
                        "routed_via": outcome.routed_via,
                        "mode": resolved_mode,
                        "auto_mode": is_auto_mode,
                        "mode_reason": mode_reason,
                        "routing_tier": routing_tier,
                        "escalated": body.escalate,
                    },
                )
        except asyncio.CancelledError:
            outcome.stopped = True
        except FreeLLMAPIError as exc:
            if outcome.final_text.strip():
                outcome.incomplete = True
                outcome.incomplete_reason = "rate_limit" if "429" in str(exc).lower() or "rate" in str(exc).lower() else "provider_error"
                outcome.resume_available = True
            else:
                _publish("error", {"error": redact_text(str(exc))})
        except Exception as exc:
            logger.exception("Unexpected error in regen stream for %s: %s", conv_id, redact_text(str(exc)))
            if outcome.final_text.strip():
                outcome.incomplete = True
                outcome.incomplete_reason = "provider_error"
                outcome.resume_available = True
            else:
                _publish("error", {"error": "An internal error occurred while regenerating the response."})
        finally:
            active_remote_streams.unregister(stream_reg_id)
            finish_generation(conv_id)
            approval_broker.cancel_for_conversation(conv_id)
            msg_metadata: Optional[dict[str, Any]] = None
            if outcome.incomplete:
                msg_metadata = {
                    "incomplete": True,
                    "incomplete_reason": outcome.incomplete_reason or "rate_limit",
                    "resume_available": True,
                }
            conv_row = get_conversation(conv_id)
            if (outcome.final_text or outcome.captured_images or outcome.incomplete) and conv_row is not None:
                new_assistant_msg_id = add_message(
                    conv_id,
                    body.assistant,
                    "assistant",
                    outcome.final_text,
                    routed_via=outcome.routed_via,
                    parent_id=branch_parent_id,
                    metadata=msg_metadata,
                )
                if outcome.captured_images:
                    linked_regen_images = await asyncio.to_thread(
                        link_message_images,
                        new_assistant_msg_id,
                        [img["file_id"] for img in outcome.captured_images],
                        conv_id,
                        conv_row.get("notebook_id"),
                    )

        # Dispatch async auto-title out-of-band if conversation is still untitled
        if (outcome.final_text or outcome.captured_images) and not outcome.stopped and _needs_auto_title(get_conversation(conv_id)):
            title_seed = _extract_first_user_seed(conv_id)
            post_turn_worker.enqueue_title(
                conversation_id=conv_id,
                title_seed=title_seed,
                model=selected_model,
                assistant_reply=outcome.final_text,
                title_fn=generate_title,
            )

        if outcome.incomplete:
            _publish(
                "partial_saved",
                {
                    "conversation_id": conv_id,
                    "message_id": new_assistant_msg_id,
                    "incomplete": True,
                    "incomplete_reason": outcome.incomplete_reason or "rate_limit",
                    "resume_available": True,
                },
            )

        regen_done: dict[str, Any] = {
            "conversation_id": conv_id,
            "message_id": new_assistant_msg_id if new_assistant_msg_id is not None else target["id"],
            "parent_id": branch_parent_id,
            "version": version,
            "routed_via": outcome.routed_via,
            "mode": resolved_mode,
            "auto_mode": is_auto_mode,
            "stopped": outcome.stopped,
            "incomplete": outcome.incomplete,
            "incomplete_reason": outcome.incomplete_reason,
            "resume_available": outcome.resume_available,
        }
        if linked_regen_images:
            regen_done["images"] = linked_regen_images
        _publish("done", regen_done)
        active_stream_registry.finish_stream(conv_id, cancelled=outcome.stopped)

    bg_task = asyncio.create_task(_run_regen_background())
    active_stream_registry.set_task(conv_id, bg_task)
    register_generation_task(conv_id, bg_task)

    async def subscriber_stream() -> AsyncIterator[str]:
        async for seq, event_name, event_data in active_stream_registry.subscribe(
            conv_id,
            after_seq=0,
        ):
            if await _safe_is_disconnected(request):
                break
            yield f"id: {seq}\n{_sse(event_name, event_data)}"

    return StreamingResponse(
        _with_sse_keepalive(subscriber_stream()),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


@router.post("/edit")
async def chat_edit_endpoint(
    body: EditMessageRequest,
    request: Request,
):
    stop_generation(body.conversation_id)
    approval_broker.cancel_for_conversation(body.conversation_id)
    source_ids = _normalize_source_ids(body.knowledge_source_ids)
    if not body.stream:
        try:
            return await edit_message(
                conversation_id=body.conversation_id,
                message_id=body.message_id,
                new_content=body.content,
                assistant=body.assistant,
                model=body.model,
                deep_think=body.deep_think,
                escalate=body.escalate,
                knowledge_source_ids=source_ids if source_ids else None,
                search_all_documents=body.search_all_documents,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except FreeLLMAPIError as exc:
            raise HTTPException(status_code=502, detail=str(exc))

    try:
        (
            new_user_message_id,
            prompt,
            profile,
            rag_sources,
            resolved_mode,
            is_auto_mode,
            mode_reason,
            has_images,
            linked_images,
        ) = await prepare_edit_message(
            conversation_id=body.conversation_id,
            message_id=body.message_id,
            new_content=body.content,
            assistant=body.assistant,
            deep_think=body.deep_think,
            knowledge_source_ids=source_ids if source_ids else None,
            search_all_documents=body.search_all_documents,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    live_models = await freellmapi_client.aget_cached_model_ids(refresh_if_stale=True)
    routing_decision = resolve_model_for_mode(
        resolved_mode,
        explicit_model=body.model,
        profile_model=profile.get("model"),
        escalate=body.escalate,
        has_images=has_images,
        available_models=live_models or None,
    )
    selected_model = routing_decision["model"]
    model_candidates = routing_decision["candidates"]
    routing_tier = routing_decision["tier"]
    temperature = float(profile.get("temperature", 0.4))

    conv_id = body.conversation_id
    cancel_event = start_generation(conv_id)
    active_stream_registry.start_stream(conv_id)

    async def _run_edit_background() -> None:
        stream_reg_id, _ = active_remote_streams.register(
            cancel_event=cancel_event,
            on_cancel=lambda cid=conv_id: stop_generation(cid),
        )
        outcome = AgentLoopOutcome()
        assistant_msg_id: Optional[int] = None
        meta_emitted = False
        linked_edit_images: list[dict[str, Any]] = []

        def _publish(event_name: str, payload: dict[str, Any]) -> None:
            active_stream_registry.publish(conv_id, event_name, payload)

        try:
            _publish(
                "conversation",
                {
                    "conversation_id": conv_id,
                    "user_message_id": new_user_message_id,
                    "images": linked_images,
                },
            )

            if rag_sources:
                _publish("sources", {"sources": rag_sources})

            async for event_name, event_data in run_agentic_stream(
                conversation_id=conv_id,
                assistant=body.assistant,
                prompt_messages=prompt,
                model=selected_model,
                model_candidates=model_candidates,
                temperature=temperature,
                cancel_event=cancel_event,
                request=None,
                outcome=outcome,
                persist_tool_messages=True,
            ):
                if event_name == "meta":
                    meta_emitted = True
                    _publish(
                        "meta",
                        {
                            **event_data,
                            "mode": resolved_mode,
                            "auto_mode": is_auto_mode,
                            "mode_reason": mode_reason,
                            "routing_tier": routing_tier,
                            "escalated": body.escalate,
                        },
                    )
                else:
                    _publish(event_name, event_data)

            if not meta_emitted:
                _publish(
                    "meta",
                    {
                        "routed_via": outcome.routed_via,
                        "mode": resolved_mode,
                        "auto_mode": is_auto_mode,
                        "mode_reason": mode_reason,
                        "routing_tier": routing_tier,
                        "escalated": body.escalate,
                    },
                )
        except asyncio.CancelledError:
            outcome.stopped = True
        except FreeLLMAPIError as exc:
            if outcome.final_text.strip():
                outcome.incomplete = True
                outcome.incomplete_reason = "rate_limit" if "429" in str(exc).lower() or "rate" in str(exc).lower() else "provider_error"
                outcome.resume_available = True
            else:
                _publish("error", {"error": redact_text(str(exc))})
        except Exception as exc:
            logger.exception("Unexpected error in edit stream for %s: %s", conv_id, redact_text(str(exc)))
            if outcome.final_text.strip():
                outcome.incomplete = True
                outcome.incomplete_reason = "provider_error"
                outcome.resume_available = True
            else:
                _publish("error", {"error": "An internal error occurred while editing the message."})
        finally:
            active_remote_streams.unregister(stream_reg_id)
            finish_generation(conv_id)
            approval_broker.cancel_for_conversation(conv_id)
            msg_metadata: Optional[dict[str, Any]] = None
            if outcome.incomplete:
                msg_metadata = {
                    "incomplete": True,
                    "incomplete_reason": outcome.incomplete_reason or "rate_limit",
                    "resume_available": True,
                }
            conv_row = get_conversation(conv_id)
            if (outcome.final_text or outcome.captured_images or outcome.incomplete) and conv_row is not None:
                assistant_msg_id = add_message(
                    conv_id,
                    body.assistant,
                    "assistant",
                    outcome.final_text,
                    routed_via=outcome.routed_via,
                    parent_id=new_user_message_id,
                    metadata=msg_metadata,
                )
                if outcome.captured_images:
                    linked_edit_images = await asyncio.to_thread(
                        link_message_images,
                        assistant_msg_id,
                        [img["file_id"] for img in outcome.captured_images],
                        conv_id,
                        conv_row.get("notebook_id"),
                    )

        # Dispatch async auto-title out-of-band if conversation is still untitled
        if (outcome.final_text or outcome.captured_images) and not outcome.stopped and _needs_auto_title(get_conversation(conv_id)):
            title_seed = _extract_first_user_seed(conv_id, fallback=body.content)
            post_turn_worker.enqueue_title(
                conversation_id=conv_id,
                title_seed=title_seed,
                model=selected_model,
                assistant_reply=outcome.final_text,
                title_fn=generate_title,
            )

        if outcome.incomplete:
            _publish(
                "partial_saved",
                {
                    "conversation_id": conv_id,
                    "message_id": assistant_msg_id,
                    "incomplete": True,
                    "incomplete_reason": outcome.incomplete_reason or "rate_limit",
                    "resume_available": True,
                },
            )

        edit_done: dict[str, Any] = {
            "conversation_id": conv_id,
            "message_id": assistant_msg_id,
            "routed_via": outcome.routed_via,
            "mode": resolved_mode,
            "auto_mode": is_auto_mode,
            "stopped": outcome.stopped,
            "incomplete": outcome.incomplete,
            "incomplete_reason": outcome.incomplete_reason,
            "resume_available": outcome.resume_available,
        }
        if linked_edit_images:
            edit_done["images"] = linked_edit_images
        _publish("done", edit_done)
        active_stream_registry.finish_stream(conv_id, cancelled=outcome.stopped)

    bg_task = asyncio.create_task(_run_edit_background())
    active_stream_registry.set_task(conv_id, bg_task)
    register_generation_task(conv_id, bg_task)

    async def subscriber_stream() -> AsyncIterator[str]:
        async for seq, event_name, event_data in active_stream_registry.subscribe(
            conv_id,
            after_seq=0,
        ):
            if await _safe_is_disconnected(request):
                break
            yield f"id: {seq}\n{_sse(event_name, event_data)}"

    return StreamingResponse(
        _with_sse_keepalive(subscriber_stream()),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )
