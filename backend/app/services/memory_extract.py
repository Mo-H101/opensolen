"""
Phase 9: One-Click Memory Extraction Service (Conversation -> Basic Memory).

Reads a conversation transcript and prompts FreeLLMAPI to distill durable
personal facts, preferences, decisions, or project context into a structured
Markdown note proposal WITHOUT writing to disk. The user reviews and edits
the proposal in the UI, then saves via the path-safe Memory CRUD endpoint.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from app.core.config import settings
from app.services.chat.conversation import get_conversation, get_messages
from app.services.llm.freellmapi_client import FreeLLMAPIError, freellmapi_client
from app.services.mode_router import resolve_quick_model
from app.services.notebooks import get_notebook
from app.services.redaction import redact_text

_MAX_TRANSCRIPT_CHARS = 24_000

_EXTRACTION_SYSTEM_PROMPT = """You are OpenSolen's Memory Distillation Assistant.
Given a conversation transcript between a user and OpenSolen, extract ONLY durable, reusable knowledge worth saving to the user's personal Basic Memory vault:
- Personal preferences, workflows, tools, or constraints
- Project architecture decisions, requirements, or key facts
- People, goals, or recurring context mentioned by the user

Do NOT include trivial chatter, ephemeral debugging logs, or secrets/passwords/API keys.

Return ONLY a single valid JSON object (no surrounding commentary) with these exact keys:
{
  "title": "Short descriptive title (3-8 words)",
  "folder": "Target relative folder path without leading/trailing slashes",
  "tags": ["tag1", "tag2"],
  "content": "Clean Markdown note starting with `# <Title>` followed by concise bullet points and observations."
}
"""


class MemoryExtractionError(Exception):
    """Raised when memory extraction cannot produce a valid proposal."""


def _slugify(text: str, fallback: str = "memory-note") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "").strip().lower()).strip("-")
    return cleaned[:64] or fallback


def _resolve_unique_note_path_sync(folder: str, slug: str) -> tuple[str, bool]:
    """
    Resolve a collision-free relative `.md` path strictly inside BASIC_MEMORY_DIR.
    If `<folder>/<slug>.md` already exists, disambiguates with `-2.md`, `-3.md`, etc.
    Returns `(rel_posix_path, path_conflict_resolved)`.
    """
    from app.api.memories import _resolve_note_path

    base_candidate = f"{folder}/{slug}.md" if folder else f"{slug}.md"
    resolved, rel_posix = _resolve_note_path(base_candidate)
    if not resolved.exists():
        return rel_posix, False

    for suffix in range(2, 1000):
        candidate = f"{folder}/{slug}-{suffix}.md" if folder else f"{slug}-{suffix}.md"
        res_n, rel_n = _resolve_note_path(candidate)
        if not res_n.exists():
            return rel_n, True

    return rel_posix, False


def _sanitize_folder(raw_folder: Optional[str], default_folder: str) -> str:
    raw = (raw_folder or "").strip().replace("\\", "/").strip("/")
    if not raw:
        return default_folder
    safe_parts: list[str] = []
    for part in raw.split("/"):
        seg = part.strip()
        if not seg or seg in {".", ".."} or ":" in seg or "\x00" in seg:
            continue
        seg = re.sub(r"[^a-zA-Z0-9_\- ]+", "", seg).strip()
        if seg:
            safe_parts.append(seg)
    return "/".join(safe_parts) if safe_parts else default_folder


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from an LLM response, tolerating code fences or thinking tags."""
    cleaned = re.sub(r"<think(?:ing)?>[\s\S]*?</think(?:ing)?>", "", raw_text or "", flags=re.IGNORECASE).strip()
    if not cleaned:
        raise MemoryExtractionError("Model returned an empty response during memory extraction.")

    # Strip ```json ... ``` fences if present
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Fallback: locate outermost {...}
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    raise MemoryExtractionError(
        "Could not parse structured memory note from model output. Please try again."
    )


def _format_transcript(messages: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for msg in messages:
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        text = str(msg.get("content") or "").strip()
        if not text:
            continue
        speaker = "User" if role == "user" else "OpenSolen"
        lines.append(f"{speaker}: {text}")

    transcript = "\n\n".join(lines)
    if len(transcript) > _MAX_TRANSCRIPT_CHARS:
        transcript = transcript[-_MAX_TRANSCRIPT_CHARS:]
    return transcript


async def extract_memory_from_conversation(conversation_id: str) -> dict[str, Any]:
    """
    Generate a previewable Basic Memory note proposal from a conversation
    without writing anything to disk.
    """
    conv = await asyncio.to_thread(get_conversation, conversation_id)
    if conv is None:
        raise LookupError("Conversation not found.")

    messages = await asyncio.to_thread(get_messages, conversation_id)
    transcript = _format_transcript(messages)
    if not transcript:
        raise ValueError("Conversation has no messages to extract memory from.")

    notebook_slug: Optional[str] = None
    default_folder = "notes"
    if conv.get("notebook_id") is not None:
        nb = await asyncio.to_thread(get_notebook, int(conv["notebook_id"]))
        if nb and nb.get("slug"):
            notebook_slug = str(nb["slug"]).strip()
            default_folder = f"notebooks/{notebook_slug}"

    conv_title = str(conv.get("title") or "Conversation Summary").strip()
    user_prompt = (
        f"Conversation Title: {conv_title}\n"
        f"Default Target Folder: {default_folder}\n"
        f"Current Date: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}\n\n"
        f"Transcript:\n{transcript}\n\n"
        f"Return the JSON memory proposal using `{default_folder}` as the folder unless a clearly better subfolder under it applies."
    )

    quick_model = resolve_quick_model()["model"]
    payload = {
        "model": quick_model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": _EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }

    if freellmapi_client.is_under_rate_pressure():
        raise MemoryExtractionError(
            "Deferred memory extraction while the active provider is under temporary rate pressure."
        )

    try:
        response_json, _routed_via = await freellmapi_client.achat_messages(payload)
    except FreeLLMAPIError as exc:
        raise MemoryExtractionError(
            f"Memory extraction failed: {redact_text(str(exc))}"
        ) from exc
    except Exception as exc:
        raise MemoryExtractionError(
            f"Unexpected error during memory extraction: {redact_text(str(exc))}"
        ) from exc

    choices = response_json.get("choices") if isinstance(response_json, dict) else None
    if not choices or not isinstance(choices, list):
        raise MemoryExtractionError("Model returned no choices during memory extraction.")

    raw_content = str((choices[0].get("message") or {}).get("content") or "").strip()
    parsed = _extract_json_object(raw_content)

    title = str(parsed.get("title") or conv_title).strip() or conv_title
    # If the conversation belongs to a notebook, keep the default notebook scope
    raw_folder = str(parsed.get("folder") or "").strip()
    if notebook_slug:
        folder = default_folder
    else:
        folder = _sanitize_folder(raw_folder, default_folder)

    raw_tags = parsed.get("tags")
    tags: list[str] = []
    if isinstance(raw_tags, list):
        for t in raw_tags[:10]:
            cleaned_tag = re.sub(r"[^a-zA-Z0-9_\-]", "", str(t).strip().lower())
            if cleaned_tag and cleaned_tag not in tags:
                tags.append(cleaned_tag)

    content = str(parsed.get("content") or "").strip()
    if not content:
        raise MemoryExtractionError(
            "Model produced an empty memory note. Please try again."
        )

    slug = _slugify(title, fallback=f"note-{datetime.now(timezone.utc).strftime('%Y-%m-%d')}")
    suggested_path, path_conflict_resolved = await asyncio.to_thread(
        _resolve_unique_note_path_sync, folder, slug
    )

    return {
        "conversation_id": conversation_id,
        "title": title,
        "folder": folder,
        "suggested_path": suggested_path,
        "path_conflict_resolved": path_conflict_resolved,
        "tags": tags,
        "content": content,
        "notebook_slug": notebook_slug,
    }
