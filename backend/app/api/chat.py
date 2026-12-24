import asyncio
import json
import logging
from typing import Any, AsyncIterator, Optional, Union

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.chat.agent_loop import AgentLoopOutcome, run_agentic_stream
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    get_conversation,
    get_image_records_for_messages,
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
from app.services.auth import active_remote_streams
from app.services.chat.stop_generation_service import stop_generation
from app.services.chat.stream_buffer import active_stream_registry
from app.services.chat.title_generator import generate_title
from app.services.files.service import get_file_by_id
from app.services.files.validation import ALLOWED_IMAGE_MIMES
from app.services.generation.generation_manager import (
    finish_generation,
    start_generation,
)
from app.services.knowledge.rag import abuild_rag_context
from app.services.knowledge.repository import list_sources_by_notebook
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
    run_deep_research_stream,
    run_fast_web_search,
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
) -> list[str]:
    merged = list(explicit_ids)
    seen = set(merged)
    if notebook_id is not None:
        for src in list_sources_by_notebook(notebook_id):
            sid = str(src["id"])
            if sid not in seen:
                merged.append(sid)
                seen.add(sid)
    return merged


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
    escalate: bool = False
    knowledge_source_ids: Optional[list[Union[str, int]]] = Field(default=None, max_length=100)
    search_all_documents: bool = False
    image_file_ids: Optional[list[str]] = Field(default=None, max_length=4)


class StopGenerationRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=128)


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
) -> tuple[str, list[dict]]:
    explicit_ids = _normalize_source_ids(knowledge_source_ids)
    source_ids = _merge_notebook_source_ids(explicit_ids, notebook_id)
    if not source_ids and not search_all_documents:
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
    message_text = body.message or ""

    if not message_text.strip() and not image_ids:
        raise HTTPException(
            status_code=422,
            detail="Message text or at least one image attachment is required.",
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

    if not conv_id:
        conv = create_conversation(
            assistant=body.assistant,
            title="New Conversation",
            notebook_id=resolved_notebook_id,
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
            )
            is_new_chat = True
        else:
            if resolved_notebook_id is None:
                resolved_notebook_id = existing.get("notebook_id")
            existing_msgs = get_messages(conv_id)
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
    # Persist plain text only in messages.content (NEVER base64)
    user_message_id = add_message(
        conv_id,
        body.assistant,
        "user",
        message_text,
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
        message_text,
        current_image_records,
    )

    knowledge_context, rag_sources = await _retrieve_rag_if_requested(
        message_text,
        body.knowledge_source_ids,
        body.search_all_documents,
        notebook_id=resolved_notebook_id,
    )

    has_attachments = bool(
        rag_sources
        or body.knowledge_source_ids
        or body.search_all_documents
        or image_ids
    )
    has_images = bool(current_image_records or history_multimodal_map)

    profile, resolved_mode, is_auto_mode, mode_reason = resolve_mode_and_profile(
        body.assistant,
        message=message_text,
        recent_messages=prior_history,
        has_attachments=has_attachments,
    )

    web_search_context = ""
    web_search_sources: list[dict[str, Any]] = []
    if body.web_search and not body.deep_research and message_text.strip():
        try:
            web_search_sources, _ws_warnings = await run_fast_web_search(message_text)
            web_search_context = build_fast_web_search_context(message_text, web_search_sources)
        except Exception:
            logger.exception("Fast web search failed; proceeding with normal chat.")

    prompt = build_messages(
        messages=prior_history,
        message=current_message_payload,
        profile=profile,
        knowledge_context=knowledge_context,
        deep_think=body.deep_think,
        memory_connected=True,
        notebook=notebook,
        agent_mode=body.agent_mode,
        history_multimodal_map=history_multimodal_map,
        web_search_context=web_search_context,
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

    async def event_stream() -> AsyncIterator[str]:
        cancel_event = start_generation(conv_id)
        active_stream_registry.start_stream(conv_id)
        stream_reg_id, _ = active_remote_streams.register(
            cancel_event=cancel_event,
            on_cancel=lambda cid=conv_id: stop_generation(cid),
        )
        outcome = AgentLoopOutcome()
        assistant_msg_id: Optional[int] = None
        meta_emitted = False
        linked_assistant_images: list[dict[str, Any]] = []

        def _emit(event_name: str, payload: dict[str, Any]) -> str:
            active_stream_registry.publish(conv_id, event_name, payload)
            return _sse(event_name, payload)

        try:
            yield _emit(
                "conversation",
                {
                    "conversation_id": conv_id,
                    "user_message_id": user_message_id,
                    "notebook_id": resolved_notebook_id,
                    "images": linked_images,
                },
            )
            if is_new_chat:
                yield _emit(
                    "new_thread_created",
                    {
                        "conversation_id": conv_id,
                        "title": "New Conversation",
                        "assistant": body.assistant,
                        "notebook_id": resolved_notebook_id,
                    },
                )

            if body.deep_research:
                async for event_name, event_data in run_deep_research_stream(
                    topic=message_text,
                    model=body.model,
                    escalate=body.escalate,
                    notebook=notebook,
                    cancel_event=cancel_event,
                    request=request,
                    outcome=outcome,
                ):
                    if event_name == "meta":
                        meta_emitted = True
                    yield _emit(event_name, event_data)
            else:
                if rag_sources:
                    yield _emit("sources", {"sources": rag_sources})

                async for event_name, event_data in run_agentic_stream(
                    conversation_id=conv_id,
                    assistant=body.assistant,
                    prompt_messages=prompt,
                    model=selected_model,
                    model_candidates=model_candidates,
                    temperature=temperature,
                    cancel_event=cancel_event,
                    request=request,
                    outcome=outcome,
                    persist_tool_messages=True,
                    agent_mode=body.agent_mode,
                ):
                    if event_name == "meta":
                        meta_emitted = True
                        enriched = {
                            **event_data,
                            "mode": resolved_mode,
                            "auto_mode": is_auto_mode,
                            "mode_reason": mode_reason,
                            "routing_tier": routing_tier,
                            "escalated": body.escalate,
                        }
                        yield _emit("meta", enriched)
                    else:
                        yield _emit(event_name, event_data)

            if not meta_emitted:
                yield _emit(
                    "meta",
                    {
                        "routed_via": outcome.routed_via,
                        "mode": "research" if body.deep_research else resolved_mode,
                        "auto_mode": False if body.deep_research else is_auto_mode,
                        "mode_reason": "Deep Research Mode" if body.deep_research else mode_reason,
                        "routing_tier": routing_tier,
                        "escalated": body.escalate,
                    },
                )

        except asyncio.CancelledError:
            outcome.stopped = True
        except FreeLLMAPIError as exc:
            yield _emit("error", {"error": redact_text(str(exc))})
        except Exception as exc:
            logger.exception("Unexpected error in chat stream for %s: %s", conv_id, redact_text(str(exc)))
            yield _emit("error", {"error": "An internal error occurred while generating the response."})
        finally:
            active_remote_streams.unregister(stream_reg_id)
            finish_generation(conv_id)
            approval_broker.cancel_for_conversation(conv_id)

            if (outcome.final_text or outcome.captured_images) and get_conversation(conv_id) is not None:
                assistant_msg_id = add_message(
                    conv_id,
                    body.assistant,
                    "assistant",
                    outcome.final_text,
                    routed_via=outcome.routed_via,
                )
                if outcome.captured_images:
                    linked_assistant_images = await asyncio.to_thread(
                        link_message_images,
                        assistant_msg_id,
                        [img["file_id"] for img in outcome.captured_images],
                        conv_id,
                        resolved_notebook_id,
                    )

        # Auto-title whenever the conversation is still untitled after a completed reply
        if is_new_chat or _needs_auto_title(get_conversation(conv_id)):
            try:
                title_seed = _extract_first_user_seed(conv_id, fallback=message_text)
                title = await generate_title(title_seed, model=selected_model)
                update_title(conv_id, title)
                title_payload = {"conversation_id": conv_id, "title": title}
                yield _emit("conversation_title", title_payload)
                yield _emit("title", title_payload)
            except Exception:
                pass

        done_payload: dict[str, Any] = {
            "conversation_id": conv_id,
            "message_id": assistant_msg_id,
            "routed_via": outcome.routed_via,
            "mode": resolved_mode,
            "auto_mode": is_auto_mode,
            "stopped": outcome.stopped,
        }
        if linked_assistant_images:
            done_payload["images"] = linked_assistant_images
        yield _emit("done", done_payload)
        active_stream_registry.finish_stream(conv_id, cancelled=outcome.stopped)

    return StreamingResponse(
        _with_sse_keepalive(event_stream()),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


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
            if await request.is_disconnected():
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
    active_stream_registry.cancel_stream(body.conversation_id)
    return stop_generation(body.conversation_id)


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

    routing_decision = resolve_model_for_mode(
        resolved_mode,
        explicit_model=body.model,
        profile_model=profile.get("model"),
        escalate=body.escalate,
        has_images=has_images,
    )
    selected_model = routing_decision["model"]
    model_candidates = routing_decision["candidates"]
    routing_tier = routing_decision["tier"]
    temperature = float(profile.get("temperature", 0.4))

    async def regen_stream() -> AsyncIterator[str]:
        cancel_event = start_generation(body.conversation_id)
        stream_reg_id, _ = active_remote_streams.register(
            cancel_event=cancel_event,
            on_cancel=lambda cid=body.conversation_id: stop_generation(cid),
        )
        outcome = AgentLoopOutcome()
        new_assistant_msg_id: Optional[int] = None
        meta_emitted = False

        try:
            if rag_sources:
                yield _sse("sources", {"sources": rag_sources})

            async for event_name, event_data in run_agentic_stream(
                conversation_id=body.conversation_id,
                assistant=body.assistant,
                prompt_messages=prompt,
                model=selected_model,
                model_candidates=model_candidates,
                temperature=temperature,
                cancel_event=cancel_event,
                request=request,
                outcome=outcome,
                persist_tool_messages=False,
            ):
                if event_name == "meta":
                    meta_emitted = True
                    yield _sse(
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
                    yield _sse(event_name, event_data)

            if not meta_emitted:
                yield _sse(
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
            yield _sse("error", {"error": redact_text(str(exc))})
        except Exception as exc:
            logger.exception("Unexpected error in regen stream for %s: %s", body.conversation_id, redact_text(str(exc)))
            yield _sse("error", {"error": "An internal error occurred while regenerating the response."})
        finally:
            active_remote_streams.unregister(stream_reg_id)
            finish_generation(body.conversation_id)
            approval_broker.cancel_for_conversation(body.conversation_id)
            linked_regen_images: list[dict[str, Any]] = []
            conv_row = get_conversation(body.conversation_id)
            if (outcome.final_text or outcome.captured_images) and conv_row is not None:
                new_assistant_msg_id = add_message(
                    body.conversation_id,
                    body.assistant,
                    "assistant",
                    outcome.final_text,
                    routed_via=outcome.routed_via,
                    parent_id=branch_parent_id,
                )
                if outcome.captured_images:
                    linked_regen_images = await asyncio.to_thread(
                        link_message_images,
                        new_assistant_msg_id,
                        [img["file_id"] for img in outcome.captured_images],
                        body.conversation_id,
                        conv_row.get("notebook_id"),
                    )

        # Auto-title if this conversation is still untitled after regeneration
        if (outcome.final_text or outcome.captured_images) and _needs_auto_title(get_conversation(body.conversation_id)):
            try:
                title_seed = _extract_first_user_seed(body.conversation_id)
                title = await generate_title(title_seed, model=selected_model)
                update_title(body.conversation_id, title)
                title_payload = {"conversation_id": body.conversation_id, "title": title}
                yield _sse("conversation_title", title_payload)
                yield _sse("title", title_payload)
            except Exception:
                pass

        regen_done: dict[str, Any] = {
            "conversation_id": body.conversation_id,
            "message_id": new_assistant_msg_id if new_assistant_msg_id is not None else target["id"],
            "parent_id": branch_parent_id,
            "version": version,
            "routed_via": outcome.routed_via,
            "mode": resolved_mode,
            "auto_mode": is_auto_mode,
            "stopped": outcome.stopped,
        }
        if linked_regen_images:
            regen_done["images"] = linked_regen_images
        yield _sse("done", regen_done)

    return StreamingResponse(
        _with_sse_keepalive(regen_stream()),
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

    routing_decision = resolve_model_for_mode(
        resolved_mode,
        explicit_model=body.model,
        profile_model=profile.get("model"),
        escalate=body.escalate,
        has_images=has_images,
    )
    selected_model = routing_decision["model"]
    model_candidates = routing_decision["candidates"]
    routing_tier = routing_decision["tier"]
    temperature = float(profile.get("temperature", 0.4))

    async def edit_stream() -> AsyncIterator[str]:
        cancel_event = start_generation(body.conversation_id)
        stream_reg_id, _ = active_remote_streams.register(
            cancel_event=cancel_event,
            on_cancel=lambda cid=body.conversation_id: stop_generation(cid),
        )
        outcome = AgentLoopOutcome()
        assistant_msg_id: Optional[int] = None
        meta_emitted = False

        try:
            yield _sse(
                "conversation",
                {
                    "conversation_id": body.conversation_id,
                    "user_message_id": new_user_message_id,
                    "images": linked_images,
                },
            )

            if rag_sources:
                yield _sse("sources", {"sources": rag_sources})

            async for event_name, event_data in run_agentic_stream(
                conversation_id=body.conversation_id,
                assistant=body.assistant,
                prompt_messages=prompt,
                model=selected_model,
                model_candidates=model_candidates,
                temperature=temperature,
                cancel_event=cancel_event,
                request=request,
                outcome=outcome,
                persist_tool_messages=True,
            ):
                if event_name == "meta":
                    meta_emitted = True
                    yield _sse(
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
                    yield _sse(event_name, event_data)

            if not meta_emitted:
                yield _sse(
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
            yield _sse("error", {"error": redact_text(str(exc))})
        except Exception as exc:
            logger.exception("Unexpected error in edit stream for %s: %s", body.conversation_id, redact_text(str(exc)))
            yield _sse("error", {"error": "An internal error occurred while editing the message."})
        finally:
            active_remote_streams.unregister(stream_reg_id)
            finish_generation(body.conversation_id)
            approval_broker.cancel_for_conversation(body.conversation_id)
            linked_edit_images: list[dict[str, Any]] = []
            conv_row = get_conversation(body.conversation_id)
            if (outcome.final_text or outcome.captured_images) and conv_row is not None:
                assistant_msg_id = add_message(
                    body.conversation_id,
                    body.assistant,
                    "assistant",
                    outcome.final_text,
                    routed_via=outcome.routed_via,
                )
                if outcome.captured_images:
                    linked_edit_images = await asyncio.to_thread(
                        link_message_images,
                        assistant_msg_id,
                        [img["file_id"] for img in outcome.captured_images],
                        body.conversation_id,
                        conv_row.get("notebook_id"),
                    )

        # Auto-title if this conversation is still untitled after editing a message
        if (outcome.final_text or outcome.captured_images) and _needs_auto_title(get_conversation(body.conversation_id)):
            try:
                title_seed = _extract_first_user_seed(body.conversation_id, fallback=body.content)
                title = await generate_title(title_seed, model=selected_model)
                update_title(body.conversation_id, title)
                title_payload = {"conversation_id": body.conversation_id, "title": title}
                yield _sse("conversation_title", title_payload)
                yield _sse("title", title_payload)
            except Exception:
                pass

        edit_done: dict[str, Any] = {
            "conversation_id": body.conversation_id,
            "message_id": assistant_msg_id,
            "routed_via": outcome.routed_via,
            "mode": resolved_mode,
            "auto_mode": is_auto_mode,
            "stopped": outcome.stopped,
        }
        if linked_edit_images:
            edit_done["images"] = linked_edit_images
        yield _sse("done", edit_done)

    return StreamingResponse(
        _with_sse_keepalive(edit_stream()),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )
