from typing import Any, Optional

from app.services.chat.agent_loop import achat_messages_with_fallback
from app.services.chat.conversation import (
    add_message,
    copy_message_images,
    get_conversation,
    get_message,
    get_messages,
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


async def prepare_edit_message(
    *,
    conversation_id: str,
    message_id: int,
    new_content: str,
    assistant: str = "auto",
    deep_think: bool = False,
    knowledge_source_ids: Optional[list[str]] = None,
    search_all_documents: bool = False,
) -> tuple[
    int,
    list[dict[str, Any]],
    dict[str, Any],
    list[dict[str, Any]],
    str,
    bool,
    str,
    bool,
    list[dict[str, Any]],
]:
    """
    Non-destructively branch from a user message by inserting a new sibling
    sharing `original.parent_id`, preserving any `message_images` links (without
    duplicating disk blobs), switching `active_leaf_id` to the new branch, and
    preparing the prompt + resolved mode for streaming or non-streaming generation.
    """
    message = get_message(message_id)
    if message is None or message["conversation_id"] != conversation_id:
        raise ValueError("Message not found.")

    conv = get_conversation(conversation_id)
    notebook_id = conv.get("notebook_id") if conv else None
    notebook = get_notebook(notebook_id) if notebook_id is not None else None

    parent_id = message.get("parent_id")
    existing_history = get_messages(conversation_id)
    last_msg = existing_history[-1] if existing_history else None
    if (
        last_msg is not None
        and last_msg.get("role") == "user"
        and last_msg.get("parent_id") == parent_id
        and str(last_msg.get("content") or "").strip() == new_content.strip()
    ):
        new_user_message_id = int(last_msg["id"])
        linked_images = list(last_msg.get("images") or [])
    else:
        new_user_message_id = add_message(
            conversation_id,
            assistant,
            "user",
            new_content,
            parent_id=parent_id,
        )
        linked_images = copy_message_images(
            message_id,
            new_user_message_id,
            conversation_id,
            notebook_id=notebook_id,
        )

    merged_source_ids = _merge_source_ids(knowledge_source_ids, notebook_id)
    knowledge_context = ""
    rag_sources: list[dict[str, Any]] = []
    if merged_source_ids or search_all_documents:
        rag_result = await abuild_rag_context(
            new_content,
            source_ids=merged_source_ids if merged_source_ids else None,
        )
        knowledge_context = rag_result.get("context") or ""
        rag_sources = rag_result.get("sources") or []

    history = get_messages(conversation_id)
    history_multimodal_map = await abuild_history_multimodal_map(history)
    has_images = bool(history_multimodal_map)

    profile, resolved_mode, is_auto_mode, mode_reason = resolve_mode_and_profile(
        assistant,
        message=new_content,
        recent_messages=history[:-1] if history else [],
        has_attachments=bool(rag_sources or merged_source_ids or search_all_documents or has_images),
    )

    prompt = build_messages(
        messages=history,
        message=None,
        profile=profile,
        knowledge_context=knowledge_context,
        deep_think=deep_think,
        memory_connected=True,
        notebook=notebook,
        history_multimodal_map=history_multimodal_map,
    )
    return (
        new_user_message_id,
        prompt,
        profile,
        rag_sources,
        resolved_mode,
        is_auto_mode,
        mode_reason,
        has_images,
        linked_images,
    )


async def edit_message(
    conversation_id: str,
    message_id: int,
    new_content: str,
    assistant: str = "auto",
    model: Optional[str] = None,
    deep_think: bool = False,
    escalate: bool = False,
    knowledge_source_ids: Optional[list[str]] = None,
    search_all_documents: bool = False,
) -> dict[str, Any]:
    """
    Create a new sibling branch for an edited user message (preserving prior
    branches and images) and generate a new assistant response persisted to SQLite.
    """
    (
        new_user_message_id,
        prompt,
        profile,
        _rag_sources,
        resolved_mode,
        is_auto_mode,
        _mode_reason,
        has_images,
        _linked_images,
    ) = await prepare_edit_message(
        conversation_id=conversation_id,
        message_id=message_id,
        new_content=new_content,
        assistant=assistant,
        deep_think=deep_think,
        knowledge_source_ids=knowledge_source_ids,
        search_all_documents=search_all_documents,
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

    assistant_content = (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
    )
    assistant_msg_id = add_message(
        conversation_id,
        assistant,
        "assistant",
        assistant_content,
        routed_via=routed_via,
        parent_id=new_user_message_id,
    )

    return {
        "user_message_id": new_user_message_id,
        "message_id": assistant_msg_id,
        "content": assistant_content,
        "routed_via": routed_via,
        "mode": resolved_mode,
        "auto_mode": is_auto_mode,
    }
