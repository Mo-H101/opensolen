from typing import Any, Optional

from app.core.config import settings
from app.services.chat.conversation import (
    get_last_assistant_message,
    get_messages,
    update_message,
)
from app.services.generation.generation_manager import (
    finish_generation,
    start_generation,
)
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.profiles import load_profile
from app.services.prompt_builder import build_messages


async def continue_generation(
    conversation_id: str,
    assistant: str = "general",
    model: Optional[str] = None,
) -> dict[str, Any]:
    """
    Continue the last assistant message in place using FreeLLMAPI.
    """
    profile = load_profile(assistant)
    history = get_messages(conversation_id)
    last_message = get_last_assistant_message(conversation_id)

    if last_message is None:
        raise ValueError("No assistant message found.")

    continuation_prompt = (
        "Continue writing the assistant response below.\n\n"
        "IMPORTANT RULES:\n"
        "- Continue from the exact point where the response ended.\n"
        "- Do NOT restart the answer.\n"
        "- Do NOT repeat previous sentences.\n"
        "- Do NOT greet the user or explain that you are continuing.\n"
        "- Output ONLY the continuation.\n\n"
        "Assistant response:\n\n"
        f"{last_message['content']}"
    )

    prompt = build_messages(
        messages=history[:-1],
        message=continuation_prompt,
        profile=profile,
    )
    payload = {
        "model": model or profile.get("model") or settings.default_model,
        "messages": prompt,
        "temperature": profile.get("temperature", 0.4),
    }

    start_generation(conversation_id)
    try:
        data, routed_via = await freellmapi_client.achat_messages(payload)
    finally:
        finish_generation(conversation_id)

    continuation = (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
    )
    updated_content = (
        last_message["content"].rstrip()
        + "\n\n"
        + continuation.lstrip()
    )

    update_message(
        last_message["id"],
        updated_content,
        routed_via=routed_via or last_message.get("routed_via"),
    )

    return {
        "message_id": last_message["id"],
        "content": updated_content,
        "routed_via": routed_via or last_message.get("routed_via"),
    }
