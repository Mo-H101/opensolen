from typing import Any, Optional

from app.services.chat.agent_loop import achat_messages_with_fallback
from app.services.chat.conversation import (
    add_message,
    get_conversation,
    get_last_assistant_message,
    get_messages,
    get_next_regeneration_version,
    save_regeneration,
)
from app.services.continuity.context_manager import compact_chat_history
from app.services.generation.generation_manager import (
    finish_generation,
    start_generation,
)
from app.services.knowledge.rag import abuild_rag_context
from app.services.knowledge.repository import list_sources_by_notebook
from app.services.mcp.manager import mcp_manager
from app.services.mode_router import resolve_model_for_mode
from app.services.notebooks import get_notebook
from app.services.profiles import resolve_mode_and_profile
from app.services.prompt_builder import abuild_history_multimodal_map, build_messages


def _last_user_query(messages: list[dict[str, Any]]) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "user" and msg.get("content"):
            return str(msg["content"])
    return ""


def _merge_source_ids(
    explicit_ids: Optional[list[str]],
    notebook_id: Optional[int],
) -> list[str]:
    merged = list(explicit_ids or [])
    seen = set(merged)
    if notebook_id is not None:
        for src in list_sources_by_notebook(notebook_id):
            sid = str(src["id"])
            if sid not in seen:
                merged.append(sid)
                seen.add(sid)
    return merged


def _resolve_prior_context_and_parent(
    history: list[dict[str, Any]],
    target: dict[str, Any],
) -> tuple[list[dict[str, Any]], Optional[int]]:
    """
    Find the prompt messages preceding `target` and the `parent_id` for the new
    regenerated assistant sibling. If `target` was preceded by intermediate
    tool-calling turns (`assistant(tool_calls)` / `tool`), back up to the
    preceding `user` message so the regenerated branch attaches cleanly under it.
    """
    idx = next(
        (i for i, m in enumerate(history) if m["id"] == target["id"]),
        len(history) - 1,
    )
    user_idx: Optional[int] = None
    for i in range(idx - 1, -1, -1):
        if history[i].get("role") == "user":
            user_idx = i
            break
    if user_idx is not None:
        return history[: user_idx + 1], int(history[user_idx]["id"])
    prior = history[:idx]
    parent_id = int(prior[-1]["id"]) if prior else target.get("parent_id")
    return prior, parent_id


async def regenerate_response(
    conversation_id: str,
    assistant: str = "auto",
    model: Optional[str] = None,
    deep_think: bool = False,
    escalate: bool = False,
    knowledge_source_ids: Optional[list[str]] = None,
    search_all_documents: bool = False,
) -> dict[str, Any]:
    """
    Non-destructively regenerate an assistant reply by creating a new sibling
    branch under the preceding user message while keeping prior branches intact.
    """
    history = get_messages(conversation_id)
    last_message = get_last_assistant_message(conversation_id)

    if last_message is None:
        raise ValueError("No assistant message found.")

    prior_messages, branch_parent_id = _resolve_prior_context_and_parent(
        history, last_message
    )
    if not prior_messages:
        raise ValueError("No preceding prompt found to regenerate.")

    version = get_next_regeneration_version(last_message["id"])
    save_regeneration(last_message["id"], version, last_message["content"])

    conv = get_conversation(conversation_id)
    notebook_id = conv.get("notebook_id") if conv else None
    notebook = get_notebook(notebook_id) if notebook_id is not None else None

    query = _last_user_query(prior_messages)
    merged_source_ids = _merge_source_ids(knowledge_source_ids, notebook_id)
    knowledge_context = ""
    if (merged_source_ids or search_all_documents) and query:
        rag_result = await abuild_rag_context(
            query,
            source_ids=merged_source_ids if merged_source_ids else None,
        )
        knowledge_context = rag_result.get("context") or ""

    history_multimodal_map = await abuild_history_multimodal_map(prior_messages)
    has_images = bool(history_multimodal_map)

    profile, resolved_mode, is_auto_mode, _reason = resolve_mode_and_profile(
        assistant,
        message=query,
        recent_messages=prior_messages[:-1],
        has_attachments=bool(merged_source_ids or search_all_documents or has_images),
    )

    routing_decision = resolve_model_for_mode(
        resolved_mode,
        explicit_model=model,
        profile_model=profile.get("model"),
        escalate=escalate,
        has_images=has_images,
    )
    selected_model = routing_decision["model"]
    model_candidates = routing_decision["candidates"]
    prompt = build_messages(
        messages=prior_messages,
        message=None,
        profile=profile,
        knowledge_context=knowledge_context,
        deep_think=deep_think,
        memory_connected=True,
        notebook=notebook,
        history_multimodal_map=history_multimodal_map,
    )
    prompt = await compact_chat_history(
        prompt,
        conversation_id=conversation_id,
        model=selected_model,
    )
    payload = {
        "model": selected_model,
        "messages": prompt,
        "temperature": profile.get("temperature", 0.4),
    }

    start_generation(conversation_id)
    try:
        data, routed_via = await achat_messages_with_fallback(payload, model_candidates)
    finally:
        finish_generation(conversation_id)

    new_content = (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
    )
    new_message_id = add_message(
        conversation_id,
        assistant,
        "assistant",
        new_content,
        routed_via=routed_via,
        parent_id=branch_parent_id,
    )

    return {
        "message_id": new_message_id,
        "parent_id": branch_parent_id,
        "version": version,
        "content": new_content,
        "routed_via": routed_via,
        "mode": resolved_mode,
        "auto_mode": is_auto_mode,
    }


async def prepare_regeneration(
    conversation_id: str,
    assistant: str = "auto",
    message_id: Optional[int] = None,
    deep_think: bool = False,
    knowledge_source_ids: Optional[list[str]] = None,
    search_all_documents: bool = False,
) -> tuple[
    dict[str, Any],
    Optional[int],
    list[dict[str, Any]],
    int,
    dict[str, Any],
    list[dict[str, Any]],
    str,
    bool,
    str,
    bool,
]:
    """
    Validate and prepare a non-destructive streaming regeneration sibling for
    the target assistant message.
    Returns (target_message, branch_parent_id, prompt_messages, version, profile,
    rag_sources, resolved_mode, is_auto_mode, mode_reason, has_images).
    """
    history = get_messages(conversation_id)

    target = None
    if message_id is not None:
        target = next(
            (m for m in history if m["id"] == message_id and m["role"] == "assistant"),
            None,
        )
    if target is None:
        target = get_last_assistant_message(conversation_id)

    if target is None:
        raise ValueError("No assistant message found.")

    prior_messages, branch_parent_id = _resolve_prior_context_and_parent(
        history, target
    )
    if not prior_messages:
        raise ValueError("No preceding prompt found to regenerate.")

    version = get_next_regeneration_version(target["id"])
    save_regeneration(target["id"], version, target["content"])

    conv = get_conversation(conversation_id)
    notebook_id = conv.get("notebook_id") if conv else None
    notebook = get_notebook(notebook_id) if notebook_id is not None else None

    query = _last_user_query(prior_messages)
    merged_source_ids = _merge_source_ids(knowledge_source_ids, notebook_id)
    knowledge_context = ""
    rag_sources: list[dict[str, Any]] = []
    if (merged_source_ids or search_all_documents) and query:
        rag_result = await abuild_rag_context(
            query,
            source_ids=merged_source_ids if merged_source_ids else None,
        )
        knowledge_context = rag_result.get("context") or ""
        rag_sources = rag_result.get("sources") or []

    history_multimodal_map = await abuild_history_multimodal_map(prior_messages)
    has_images = bool(history_multimodal_map)

    profile, resolved_mode, is_auto_mode, mode_reason = resolve_mode_and_profile(
        assistant,
        message=query,
        recent_messages=prior_messages[:-1],
        has_attachments=bool(rag_sources or merged_source_ids or search_all_documents or has_images),
    )

    prompt = build_messages(
        messages=prior_messages,
        message=None,
        profile=profile,
        knowledge_context=knowledge_context,
        deep_think=deep_think,
        memory_connected=True,
        notebook=notebook,
        history_multimodal_map=history_multimodal_map,
    )
    return (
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
    )
