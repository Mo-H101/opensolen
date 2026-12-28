import asyncio
import base64
from datetime import datetime
import json
import logging
from pathlib import Path
from typing import Any, Optional

from app.services.profiles import load_agent_mode_prompt, load_core_voice

logger = logging.getLogger("opensolen.prompt_builder")

GLOBAL_MEMORY_PROTOCOL_BLOCK = """
## Personal Memory Protocol
You have access to the user's built-in persistent Markdown memory vault via 4 native tools:
- `memory_search(query, notebook=None, tags=None, limit=6)` — hybrid full-text, semantic, and wikilink graph search.
- `memory_read(identifier, section=None)` — read a full note or a single Markdown section.
- `memory_write(title, content, mode="overwrite"|"append"|"replace_section", section=None, notebook="", tags=None, permalink=None)` — create or update a Markdown note (preserving custom user frontmatter).
- `memory_list_links(identifier, depth=1|2)` — inspect 1-hop or 2-hop `[[wikilinks]]` and typed relations.
- Search personal memory before answering whenever the user references past preferences, people, decisions, or notes saved in memory.
- **Important:** Uploaded PDFs, Markdown, and text files attached to this chat or Notebook are provided directly in the `## Retrieved Document Context` section below—they are NOT stored in personal memory. When `## Retrieved Document Context` is present, answer directly from it without searching personal memory for the uploaded file.
- Save durable facts, preferences, project context, and key decisions to personal memory when they are clearly worth remembering across sessions.
- Do not store trivial one-off chatter, temporary debugging output, or sensitive secrets/credentials.
- Use memory tools quietly and naturally—never announce robotically that you are reading or writing memory unless the user asks.
""".strip()

TOOL_EXECUTION_GUIDANCE_BLOCK = """
## Tool Execution & Screenshot Rules
- **Invoke tools directly:** Never output raw tool-call syntax or pseudo-code (e.g., `[tool_name(...)]`) for the user to copy/paste or run—the user cannot execute MCP tools directly.
- **Always call real Playwright browser tools:** When asked to open a website or interact with a webpage (e.g., "open amazon.com"), ALWAYS call the real Playwright MCP browser tools (`playwright__browser_navigate`, `playwright__browser_snapshot`, `playwright__browser_click`, `playwright__browser_type`, etc.) rather than writing placeholder text like `[Amazon homepage screenshot]`.
- **Single-shot site open (no wasted snapshots):** If the user only asks to open or visit a site (e.g., "open amazon.com", "go to github.com"), call `playwright__browser_navigate` ONCE and confirm immediately — do **NOT** call `playwright__browser_snapshot` afterwards unless reading, searching, or clicking on the page is actually required.
- **Clean single-shot search & accurate reading:** When searching on a website, type into the search box ONCE with `submit: true` (or type once + press `Enter` once) — never repeat identical `browser_type` or `browser_snapshot` calls. Always read the latest post-action snapshot carefully (including result counts, titles, prices, and ratings) before answering.
- **No redundant confirmation turns:** When the user asks you to browse a site, take a screenshot, or read/write workspace files and the matching tool is available in your active tool list, call the tool directly without asking *"Just to confirm, would you like me to..."*—OpenSolen's approval card handles user confirmation automatically when required.
- **Use available search and browser tools appropriately:** When the user asks to search the web or check websites for information, answer directly using your Web Search context or `web_search__*` tools. Only attempt live browser automation or screenshots when `playwright__*` tools are actually present in your active tool list. Never claim that the Playwright browser connector is offline when answering a general web search request or when Web Search results are available.
- **Self-correct parameter errors:** If an MCP tool returns a schema or argument validation error, read the error message, correct the parameters, and retry the tool call immediately rather than giving up.
- **Playwright screenshots:** When the live embedded browser is already visible to the user on desktop, do **NOT** call `playwright__browser_take_screenshot` unless the user explicitly asks for a screenshot. When a screenshot is explicitly requested, capture the viewport and avoid `fullPage: true` unless explicitly requested so screenshots remain readable in chat (and never pass a URL as an element/target selector). Do NOT embed Markdown image syntax (`![...](...)`) referencing local screenshot filenames like `page-*.png`—captured screenshots are automatically rendered inline below your message.
""".strip()


def _build_memory_protocol(notebook: Optional[dict[str, Any]] = None) -> str:
    if not notebook or not notebook.get("slug"):
        return GLOBAL_MEMORY_PROTOCOL_BLOCK

    slug = str(notebook["slug"]).strip()
    name = str(notebook.get("name") or slug).strip()
    return (
        f"{GLOBAL_MEMORY_PROTOCOL_BLOCK}\n"
        f"- **Notebook Memory Scope (`{name}`):** This conversation belongs to the Notebook `{name}`. "
        f"Prefer storing and searching Notebook-specific permanent notes under `notebook=\"{slug}\"` "
        f"(stored in `notebooks/{slug}/`), alongside global user profile memory when relevant."
    )


def _read_image_as_data_url_sync(stored_path: str, mime_type: str) -> Optional[str]:
    """Read image bytes from disk, normalize oversized images via Pillow, and encode as base64 data URL."""
    from app.services.files.image_normalize import normalize_image_bytes

    path = Path(stored_path)
    try:
        if not path.is_file():
            logger.warning(
                "Skipping missing or swept image blob during prompt construction: %s",
                path.name,
            )
            return None
        raw = path.read_bytes()
    except OSError as exc:
        logger.warning(
            "Skipping unreadable image blob '%s' during prompt construction: %s",
            path.name,
            exc,
        )
        return None
    normalized_bytes, effective_mime = normalize_image_bytes(raw, mime_type)
    encoded = base64.b64encode(normalized_bytes).decode("ascii")
    return f"data:{effective_mime};base64,{encoded}"


def format_multimodal_content_sync(
    text: str,
    image_records: list[dict[str, Any]],
) -> str | list[dict[str, Any]]:
    """
    Build an OpenAI-compatible multimodal content array when images are present,
    or return the plain text string if no readable images exist.
    """
    if not image_records:
        return text

    parts: list[dict[str, Any]] = []
    if text:
        parts.append({"type": "text", "text": text})

    attached_count = 0
    for rec in image_records:
        stored_path = rec.get("stored_path")
        mime_type = rec.get("mime_type") or "image/png"
        if not stored_path:
            continue
        data_url = _read_image_as_data_url_sync(str(stored_path), str(mime_type))
        if data_url:
            parts.append({"type": "image_url", "image_url": {"url": data_url}})
            attached_count += 1

    if attached_count == 0:
        return text

    if not text:
        parts.insert(0, {"type": "text", "text": "Please examine the attached image(s)."})

    return parts


async def aformat_multimodal_content(
    text: str,
    image_records: list[dict[str, Any]],
) -> str | list[dict[str, Any]]:
    """Read and base64-encode image attachments off the event loop via asyncio.to_thread."""
    if not image_records:
        return text
    return await asyncio.to_thread(format_multimodal_content_sync, text, image_records)


async def abuild_history_multimodal_map(
    history: list[dict[str, Any]],
) -> dict[int, str | list[dict[str, Any]]]:
    """
    Load and base64-encode attached images for any user messages in `history`
    off the event loop via `asyncio.to_thread`. Returns a dict mapping
    `message_id -> OpenAI multimodal content list` for messages that have at
    least one readable image on disk.
    """
    from app.services.chat.conversation import get_image_records_for_messages

    msg_ids = [
        int(m["id"])
        for m in history
        if m.get("role") == "user" and m.get("id") is not None and m.get("images")
    ]
    if not msg_ids:
        return {}

    records = await asyncio.to_thread(get_image_records_for_messages, msg_ids)
    result: dict[int, str | list[dict[str, Any]]] = {}
    for m in history:
        mid = m.get("id")
        if mid is not None and int(mid) in records:
            formatted = await aformat_multimodal_content(
                str(m.get("content") or ""),
                records[int(mid)],
            )
            if isinstance(formatted, list):
                result[int(mid)] = formatted
    return result


def _sanitize_history_message(
    msg: dict[str, Any],
    *,
    multimodal_content: Optional[str | list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Keep only wire-valid OpenAI message fields when forwarding history."""
    wire: dict[str, Any] = {
        "role": msg["role"],
        "content": multimodal_content if multimodal_content is not None else msg.get("content", ""),
    }
    if msg.get("name"):
        wire["name"] = msg["name"]
    if msg.get("tool_call_id"):
        wire["tool_call_id"] = msg["tool_call_id"]
    tool_calls_raw = msg.get("tool_calls_json")
    if tool_calls_raw:
        try:
            wire["tool_calls"] = (
                json.loads(tool_calls_raw)
                if isinstance(tool_calls_raw, str)
                else tool_calls_raw
            )
        except json.JSONDecodeError:
            pass
    return wire


def build_messages(
    messages: list[dict[str, Any]],
    message: str | list[dict[str, Any]] | None,
    profile: dict[str, Any],
    knowledge_context: str = "",
    deep_think: bool = False,
    memory_connected: bool = False,
    notebook: Optional[dict[str, Any]] = None,
    agent_mode: bool = False,
    history_multimodal_map: Optional[dict[int, str | list[dict[str, Any]]]] = None,
    web_search_context: str = "",
    personal_memory_context: str = "",
    active_browser_context: str = "",
) -> list[dict[str, Any]]:
    """
    Build the final OpenAI-compatible message list sent to FreeLLMAPI.

    Order of leading system instructions (preserved verbatim during context
    compaction):
    1. `core_voice.md` (permanent, model-agnostic OpenSolen identity & voice)
    2. Tactical mode overlay (`coding.md`, `research.md`, `tutor.md`, or `general.md`)
    3. Notebook instructions (when the conversation belongs to a Notebook)
    4. Basic Memory Protocol (scoped to `notebooks/<slug>/` when in a Notebook)
    5. Retrieved Document Context (when RAG chunks are present)

    OWASP ASI06 Invariant: `personal_memory_context` (`<user_memory_context trust="untrusted_reference_data">`)
    is NEVER injected into the `system` prompt; it is placed immediately ahead of the user's message.
    """
    sections: list[str] = []

    core_voice = load_core_voice()
    if core_voice:
        sections.append(core_voice)

    today_str = datetime.now().strftime("%Y-%m-%d")
    sections.append(
        f"Current date: {today_str}. Never quote, mention, or explain internal XML delimiter tags "
        "or policy blocks such as <untrusted_web_sources> or <usage_policy> "
        "in your final response. When asked what you remember, list only the user's actual saved facts and preferences cleanly."
    )

    mode_overlay = (profile.get("system_prompt") or "").strip()
    if mode_overlay:
        sections.append(mode_overlay)

    if notebook:
        nb_name = str(notebook.get("name") or "Notebook").strip()
        nb_desc = str(notebook.get("description") or "").strip()
        nb_instructions = str(notebook.get("instructions") or "").strip()
        nb_parts = [f"## Notebook Context: {nb_name}"]
        if nb_desc:
            nb_parts.append(f"Description: {nb_desc}")
        if nb_instructions:
            nb_parts.append(f"Instructions:\n{nb_instructions}")
        if len(nb_parts) > 1:
            sections.append("\n\n".join(nb_parts))

    if memory_connected:
        sections.append(_build_memory_protocol(notebook))

    if memory_connected or agent_mode:
        sections.append(TOOL_EXECUTION_GUIDANCE_BLOCK)

    if agent_mode:
        agent_prompt = load_agent_mode_prompt()
        if agent_prompt:
            sections.append(agent_prompt)

    if deep_think:
        sections.append(
            "When solving complex questions, briefly summarize your key "
            "reasoning steps inside <thinking>...</thinking> tags before "
            "giving your final Markdown response."
        )

    system_prompt = "\n\n".join(sections).strip()

    prompt: list[dict[str, Any]] = []
    if system_prompt:
        prompt.append({"role": "system", "content": system_prompt})

    cleaned_knowledge = (knowledge_context or "").strip()
    if cleaned_knowledge:
        prompt.append(
            {
                "role": "system",
                "content": (
                    "## Retrieved Document Context\n"
                    "The following content comes directly from the user's Notebook or attached documents. "
                    "Answer directly and accurately from this document content (citing filename and page number when helpful) without searching Basic Memory for these files. "
                    "If the document content does not contain the answer, say so clearly rather than fabricating details.\n\n"
                    f"{cleaned_knowledge}"
                ),
            }
        )

    cleaned_web = (web_search_context or "").strip()
    if cleaned_web:
        prompt.append(
            {
                "role": "system",
                "content": cleaned_web,
            }
        )

    cleaned_browser = (active_browser_context or "").strip()
    if cleaned_browser:
        prompt.append(
            {
                "role": "system",
                "content": (
                    f"<live_browser_context>Active Live Browser tab: {cleaned_browser} "
                    "(Passive reference context only — do not navigate or interact with the browser unless the user asks.)</live_browser_context>"
                ),
            }
        )

    mm_map = history_multimodal_map or {}
    for item in messages:
        msg_id = item.get("id")
        override_content = mm_map.get(int(msg_id)) if msg_id is not None else None
        prompt.append(_sanitize_history_message(item, multimodal_content=override_content))

    cleaned_memory = (personal_memory_context or "").strip()
    if message is not None:
        if cleaned_memory:
            if isinstance(message, list):
                prompt.append(
                    {
                        "role": "user",
                        "content": [{"type": "text", "text": cleaned_memory}, *message],
                    }
                )
            else:
                prompt.append(
                    {
                        "role": "user",
                        "content": f"{cleaned_memory}\n\n{message}",
                    }
                )
        else:
            prompt.append({"role": "user", "content": message})

    return prompt
