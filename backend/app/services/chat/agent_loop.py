"""
Agentic tool-calling loop for OpenSolen chat streaming.

Streams completions from FreeLLMAPI with active MCP tools attached. When the
model emits `tool_calls` (finish_reason == "tool_calls" or accumulated tool
calls at end of stream), persists the assistant tool-call turn, emits SSE
`tool_start` / `tool_result` events, executes the MCP tool(s), persists
`role="tool"` messages, and loops back to FreeLLMAPI up to
`settings.mcp_tool_max_rounds`.

Cleanly respects `cancel_event` and client disconnects at every step so
`POST /api/chat/stop` cancels both streaming text and in-flight tool loops.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import inspect
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Optional

from fastapi import Request

import logging

from app.core.config import settings
from app.services.browser_live import browser_live_broker
from app.services.chat.conversation import add_message
from app.services.continuity.context_manager import compact_chat_history
from app.services.files.exceptions import (
    FileTooLargeError,
    FileValidationError,
    InvalidExtensionError,
    InvalidMimeTypeError,
    UnsafeFilenameError,
)
from app.services.files.service import save_image_file
from app.services.llm.freellmapi_client import FreeLLMAPIError, freellmapi_client

logger = logging.getLogger(__name__)
from app.services.mcp.compactor import (
    compact_playwright_output,
    summarize_browser_tool_step,
)
from app.services.mcp.manager import (
    IMAGE_CAPTURED_PLACEHOLDER,
    mcp_manager,
    select_relevant_server_ids,
)
from app.services.chat.smart_intent import detect_smart_tool_groups
from app.services.mcp.policy import (
    approval_broker,
    describe_tool_action_plain_english,
    format_display_name,
    is_tool_denied,
    requires_approval,
)
from app.services.mcp.security import generate_turn_nonce, wrap_untrusted_tool_output
from app.services.memory_engine import (
    NATIVE_MEMORY_TOOL_SCHEMAS,
    execute_native_memory_tool,
    resolve_native_memory_tool_name,
)
from app.services.redaction import redact_text
from app.services.security.taint_guard import is_outbound_exfil_tool, taint_store
from app.services.terminal_tool import (
    TerminalPolicyError,
    OPENSOLEN_RUN_COMMAND_TOOL_NAME,
    OPENSOLEN_RUN_COMMAND_TOOL_SCHEMA,
    execute_terminal_command,
    get_terminal_isolation_status,
    resolve_jailed_cwd,
)

MAX_TOOL_OUTPUT_CHARS = 32_000

OPENSOLEN_UPDATE_PLAN_TOOL_NAME = "opensolen_update_plan"

VALID_PLAN_STATUSES: frozenset[str] = frozenset(
    {"pending", "in_progress", "completed", "failed"}
)

OPENSOLEN_UPDATE_PLAN_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": OPENSOLEN_UPDATE_PLAN_TOOL_NAME,
        "description": (
            "Publish or update your live multi-step execution plan and progress checklist. "
            "Call this at the beginning of an Agent Mode task and whenever a step changes status."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "description": "Ordered list of concise plan steps.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {
                                "type": "string",
                                "description": "Short step identifier (e.g. '1', '2').",
                            },
                            "title": {
                                "type": "string",
                                "description": "Concise action title for this step.",
                            },
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress", "completed", "failed"],
                            },
                        },
                        "required": ["id", "title", "status"],
                    },
                }
            },
            "required": ["steps"],
        },
    },
}


_MIME_TO_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _persist_tool_images(
    raw_images: list[dict[str, str]],
    tool_name: str,
) -> list[dict[str, Any]]:
    """
    Validate, decode, and store MCP tool-returned image blocks into OpenSolen's
    SHA-256 deduplicated File Vault. Malformed, disallowed, or oversized
    blocks are safely skipped without crashing the chat turn.
    """
    if not raw_images:
        return []

    safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", tool_name or "tool").strip("_")[:40] or "tool"
    saved: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, block in enumerate(raw_images, start=1):
        raw_b64 = str(block.get("data") or "").strip()
        mime_type = str(block.get("mime_type") or "").strip().lower()
        if not raw_b64:
            continue
        if raw_b64.startswith("data:") and "," in raw_b64:
            header, raw_b64 = raw_b64.split(",", 1)
            if not mime_type and ";" in header:
                mime_type = header[5:].split(";", 1)[0].strip().lower()

        try:
            raw_bytes = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            logger.warning("Skipping malformed base64 image from tool '%s': %s", tool_name, exc)
            continue

        ext = _MIME_TO_EXT.get(mime_type, ".png")
        filename = f"{safe_slug}-{idx}{ext}"
        try:
            stored = save_image_file(filename, raw_bytes, mime_type or None)
        except (
            FileTooLargeError,
            InvalidMimeTypeError,
            InvalidExtensionError,
            UnsafeFilenameError,
            FileValidationError,
            OSError,
        ) as exc:
            logger.warning("Skipping invalid/oversized image from tool '%s': %s", tool_name, exc)
            continue

        if stored.id in seen_ids:
            continue
        seen_ids.add(stored.id)
        saved.append(
            {
                "file_id": stored.id,
                "filename": stored.filename,
                "mime_type": stored.mime_type,
                "size": stored.size,
                "url": f"/api/files/{stored.id}/content",
            }
        )
    return saved


@dataclass
class AgentLoopOutcome:
    final_text: str = ""
    routed_via: Optional[str] = None
    served_provider: Optional[str] = None
    served_model: Optional[str] = None
    fallback_attempts: int = 0
    fallback_trail: Optional[str] = None
    fallback_trail_summary: Optional[str] = None
    stopped: bool = False
    error: Optional[str] = None
    rounds: int = 0
    tool_events: list[dict[str, Any]] = field(default_factory=list)
    plan_steps: list[dict[str, str]] = field(default_factory=list)
    captured_images: list[dict[str, Any]] = field(default_factory=list)
    incomplete: bool = False
    incomplete_reason: Optional[str] = None
    resume_available: bool = False
    accumulated_reasoning: str = ""
    model_switches: list[dict[str, Any]] = field(default_factory=list)
    captured_web_sources: list[dict[str, Any]] = field(default_factory=list)


def _normalize_plan_steps(raw_steps: Any) -> list[dict[str, str]]:
    if not isinstance(raw_steps, list):
        return []
    normalized: list[dict[str, str]] = []
    for idx, item in enumerate(raw_steps, start=1):
        if not isinstance(item, dict):
            continue
        step_id = str(item.get("id") or idx).strip() or str(idx)
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        status = str(item.get("status") or "pending").strip().lower()
        if status not in VALID_PLAN_STATUSES:
            status = "pending"
        normalized.append({"id": step_id, "title": title, "status": status})
    return normalized


async def _is_disconnected(request: Optional[Request]) -> bool:
    if request is None:
        return False
    return await request.is_disconnected()


async def _invoke_callback(cb: Optional[Callable[..., Any]], *args: Any) -> None:
    if cb is None:
        return
    result = cb(*args)
    if inspect.isawaitable(result):
        await result


def _summarize_tool_output(output: str, max_len: int = 240) -> str:
    compact = " ".join(str(output or "").split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 3].rstrip() + "..."


_INTERNAL_XML_TAG_RE = re.compile(r"</?(?:untrusted_web_sources|untrusted_tool_output)[^>]*>", re.IGNORECASE)
AGENT_MODE_MAX_HISTORY_TOKENS = 8000
PRIOR_MESSAGE_MAX_CHARS = 2400


def _bound_tool_output(output: str, max_chars: int = MAX_TOOL_OUTPUT_CHARS) -> str:
    text = str(output or "")
    if len(text) <= max_chars:
        return text
    omitted = len(text) - max_chars
    return f"{text[:max_chars]}\n[... truncated {omitted} characters to protect context window ...]"


def _compact_tool_schema(tool: dict[str, Any]) -> dict[str, Any]:
    """Compact OpenAI function tool schema descriptions to stay within free-tier TPM limits."""
    if not isinstance(tool, dict) or tool.get("type") != "function":
        return tool
    fn = tool.get("function")
    if not isinstance(fn, dict):
        return tool
    compact_fn: dict[str, Any] = {"name": fn.get("name", "")}
    desc = " ".join(str(fn.get("description") or "").split()).strip()
    if desc:
        compact_fn["description"] = desc[:140].rstrip() + ("..." if len(desc) > 140 else "")
    params = fn.get("parameters")
    if isinstance(params, dict):
        compact_params: dict[str, Any] = {"type": params.get("type", "object")}
        props = params.get("properties")
        if isinstance(props, dict):
            compact_props: dict[str, Any] = {}
            for pname, pspec in props.items():
                if not isinstance(pspec, dict):
                    compact_props[pname] = pspec
                    continue
                cp: dict[str, Any] = {}
                for keep_k in ("type", "enum", "items"):
                    if keep_k in pspec:
                        cp[keep_k] = pspec[keep_k]
                pdesc = " ".join(str(pspec.get("description") or "").split()).strip()
                if pdesc:
                    cp["description"] = pdesc[:80].rstrip() + ("..." if len(pdesc) > 80 else "")
                compact_props[pname] = cp
            compact_params["properties"] = compact_props
        if params.get("required"):
            compact_params["required"] = list(params["required"])
        compact_fn["parameters"] = compact_params
    return {"type": "function", "function": compact_fn}


def _compact_tool_schemas(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_compact_tool_schema(t) for t in tools]


def _truncate_oversized_history_messages(
    messages: list[dict[str, Any]],
    *,
    max_prior_chars: int = PRIOR_MESSAGE_MAX_CHARS,
) -> list[dict[str, Any]]:
    """
    Truncate huge prior assistant/tool messages (such as prior Deep Research reports)
    in conversation history so follow-up turns never exceed free-tier request-size limits.
    Always preserves leading system messages and the latest user message verbatim.
    """
    if len(messages) <= 2:
        return list(messages)
    last_user_idx = -1
    for idx in range(len(messages) - 1, -1, -1):
        if messages[idx].get("role") == "user":
            last_user_idx = idx
            break
    out: list[dict[str, Any]] = []
    for idx, msg in enumerate(messages):
        role = str(msg.get("role") or "")
        content = msg.get("content")
        if (
            role in ("assistant", "tool")
            and idx != last_user_idx
            and isinstance(content, str)
            and len(content) > max_prior_chars
        ):
            omitted = len(content) - max_prior_chars
            trimmed = (
                content[:max_prior_chars].rstrip()
                + f"\n[... earlier message condensed by {omitted} chars to fit context limits ...]"
            )
            out.append({**msg, "content": trimmed})
        else:
            out.append(msg)
    return out


def normalize_tool_call_signature(tool_name: str, parsed_args: Any) -> tuple[str, str]:
    """Canonical `(tool_name, sorted_json_args)` signature for duplicate-call detection."""
    name = str(tool_name or "").strip()
    try:
        norm_args = json.dumps(parsed_args if parsed_args is not None else {}, sort_keys=True, default=str, ensure_ascii=False)
    except Exception:
        norm_args = str(parsed_args)
    return (name, norm_args)


def prune_rolling_tool_history(
    messages: list[dict[str, Any]],
    *,
    max_old_non_browser_chars: int = 2_500,
) -> list[dict[str, Any]]:
    """
    Rolling historical tool-result pruner (Task AA):
    - Compacts EVERY older `playwright__browser_*` (or `playwright__*`) tool message
      (all except the single most recent browser tool message) into a crisp 1-line
      summary so multi-step browsing never compounds huge DOM snapshots.
    - Caps older non-browser tool messages (from earlier turns before the last user
      message) exceeding `max_old_non_browser_chars` (default 2,500 chars) to a
      concise summary.
    - Keeps the single most recent browser tool result completely intact.
    """
    if not messages:
        return []

    last_browser_tool_idx = -1
    last_user_idx = -1
    for idx, msg in enumerate(messages):
        role = str(msg.get("role") or "").lower()
        if role == "user":
            last_user_idx = idx
        elif role == "tool":
            tname = str(msg.get("name") or "").lower()
            if tname.startswith("playwright__"):
                last_browser_tool_idx = idx

    pruned: list[dict[str, Any]] = []
    for idx, msg in enumerate(messages):
        role = str(msg.get("role") or "").lower()
        if role != "tool":
            pruned.append(msg)
            continue
        tname = str(msg.get("name") or "")
        content = msg.get("content")
        if not isinstance(content, str):
            pruned.append(msg)
            continue
        if tname.lower().startswith("playwright__"):
            if idx != last_browser_tool_idx:
                if not content.startswith("[Earlier browser step compacted:"):
                    summary = summarize_browser_tool_step(tname, content)
                    pruned.append({**msg, "content": summary})
                else:
                    pruned.append(msg)
            else:
                pruned.append(msg)
        elif idx < last_user_idx and len(content) > max_old_non_browser_chars:
            omitted = len(content) - max_old_non_browser_chars
            condensed = (
                content[:max_old_non_browser_chars].rstrip()
                + f"\n[... earlier tool result compacted ({omitted} chars omitted) ...]"
            )
            pruned.append({**msg, "content": condensed})
        else:
            pruned.append(msg)
    return pruned


def _parse_tool_arguments(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if not raw_args or not str(raw_args).strip():
        return {}
    cleaned = str(raw_args).strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            cleaned = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
        return {"value": parsed}
    except json.JSONDecodeError:
        return {"raw": str(raw_args)}


def _merge_tool_call_delta(
    acc: dict[int, dict[str, Any]],
    delta_calls: list[dict[str, Any]],
) -> None:
    for pos, item in enumerate(delta_calls):
        if not isinstance(item, dict):
            continue
        idx = item.get("index")
        if not isinstance(idx, int):
            idx = pos
        slot = acc.setdefault(
            idx,
            {
                "id": "",
                "type": "function",
                "function": {"name": "", "arguments": ""},
            },
        )
        if item.get("id"):
            slot["id"] = str(item["id"])
        if item.get("type"):
            slot["type"] = str(item["type"])
        fn = item.get("function")
        if isinstance(fn, dict):
            if fn.get("name"):
                slot["function"]["name"] += str(fn["name"])
            if fn.get("arguments"):
                slot["function"]["arguments"] += str(fn["arguments"])


def _finalize_tool_calls(acc: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx in sorted(acc.keys()):
        slot = acc[idx]
        name = (slot["function"].get("name") or "").strip()
        if not name:
            continue
        call_id = (slot.get("id") or "").strip() or f"call_{uuid.uuid4().hex[:12]}"
        if call_id in seen_ids:
            call_id = f"{call_id}_{idx}_{uuid.uuid4().hex[:6]}"
        seen_ids.add(call_id)
        calls.append(
            {
                "id": call_id,
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": slot["function"].get("arguments") or "{}",
                },
            }
        )
    return calls


def _is_transient_rate_limit_error(err: Any) -> bool:
    """Detect transient HTTP 429 / provider rate-limit errors suitable for failover/backoff."""
    text = str(err or "").lower()
    if not text:
        return False
    return (
        "429" in text
        or "rate limit" in text
        or "rate_limit" in text
        or "too many requests" in text
        or "requests per minute" in text
        or "quota" in text
        or "cooldown" in text
        or "free limits" in text
    )


def _is_handoff_eligible_error(err: Any) -> bool:
    """Detect mid-stream or upstream errors eligible for seamless model handoff."""
    if _is_transient_rate_limit_error(err):
        return True
    text = str(err or "").lower()
    if not text:
        return False
    return any(
        marker in text
        for marker in (
            "timeout",
            "timed out",
            "502",
            "503",
            "504",
            "overloaded",
            "stream error",
            "connection",
            "dropped",
            "upstream",
            "provider",
            "temporarily unavailable",
            "no healthy provider",
        )
    )


def _strip_continuation_overlap(already_text: str, new_chunk: str) -> str:
    """
    If a handoff/continuation model accidentally echoes the tail of `already_text`
    at the start of `new_chunk`, strip that duplicated prefix cleanly.
    """
    if not already_text or not new_chunk:
        return new_chunk
    # Check exact suffix-prefix overlap up to 160 chars (at least 4 chars to avoid false trims)
    max_check = min(len(already_text), len(new_chunk), 160)
    for overlap_len in range(max_check, 3, -1):
        if already_text.endswith(new_chunk[:overlap_len]):
            return new_chunk[overlap_len:]
    # Also check whitespace-trimmed tail overlap
    tail = already_text.rstrip()
    lead = new_chunk.lstrip()
    if tail and lead:
        max_trimmed = min(len(tail), len(lead), 160)
        for overlap_len in range(max_trimmed, 5, -1):
            if tail.endswith(lead[:overlap_len]):
                remainder = lead[overlap_len:]
                if remainder and not already_text.endswith((" ", "\n")) and not remainder.startswith((" ", "\n", ".", ",", "!", "?", ":", ";")):
                    return " " + remainder
                return remainder
    return new_chunk


async def _stream_with_fallback(
    base_payload: dict[str, Any],
    candidates: list[str],
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """
    Stream from FreeLLMAPI across a bounded, configured-provider candidate model list.
    If a preferred model fails (FreeLLMAPIError or an initial error chunk)
    before emitting any delta/tool_calls, automatically fall back to the next
    candidate in the list (typically ending with 'auto').
    Yields `(active_model, chunk)` pairs.
    """
    from app.services.llm.freellmapi_client import filter_configured_candidates

    raw_ordered = [c for c in candidates if c] or [str(base_payload.get("model") or "auto")]
    ordered = filter_configured_candidates(raw_ordered, include_auto_fallback=("auto" in raw_ordered))
    last_exc: Optional[Exception] = None

    for idx, candidate in enumerate(ordered):
        has_more = idx < len(ordered) - 1
        payload = {**base_payload, "model": candidate}
        emitted_content = False
        pending_meta: Optional[dict[str, Any]] = None
        try:
            async for chunk in freellmapi_client.achat_stream_messages(payload):
                ctype = chunk.get("type")
                if ctype == "meta" and not emitted_content:
                    pending_meta = chunk
                    continue
                if ctype == "error" and not emitted_content and has_more:
                    logger.warning(
                        "Preferred model '%s' returned stream error before output; falling back to next candidate.",
                        candidate,
                    )
                    last_exc = FreeLLMAPIError(str(chunk.get("error") or "Stream error"))
                    break
                if pending_meta is not None:
                    yield candidate, pending_meta
                    pending_meta = None
                if ctype == "delta":
                    emitted_content = True
                yield candidate, chunk
            else:
                if pending_meta is not None:
                    yield candidate, pending_meta
                return
        except FreeLLMAPIError as exc:
            if emitted_content or not has_more:
                raise
            logger.warning(
                "Preferred model '%s' failed (%s); falling back to next candidate.",
                candidate,
                redact_text(str(exc)),
            )
            last_exc = exc
            continue

    if last_exc is not None:
        raise last_exc


async def achat_messages_with_fallback(
    base_payload: dict[str, Any],
    candidates: list[str],
) -> tuple[dict[str, Any], Optional[str]]:
    """Non-streaming FreeLLMAPI call with graceful ordered model fallback."""
    from app.services.llm.freellmapi_client import filter_configured_candidates

    raw_ordered = [c for c in candidates if c] or [str(base_payload.get("model") or "auto")]
    ordered = filter_configured_candidates(raw_ordered, include_auto_fallback=("auto" in raw_ordered))
    last_exc: Optional[Exception] = None
    for idx, candidate in enumerate(ordered):
        has_more = idx < len(ordered) - 1
        payload = {**base_payload, "model": candidate}
        try:
            return await freellmapi_client.achat_messages(payload)
        except FreeLLMAPIError as exc:
            if not has_more:
                raise
            logger.warning(
                "Preferred model '%s' failed (%s); falling back to next candidate.",
                candidate,
                redact_text(str(exc)),
            )
            last_exc = exc
            continue
    assert last_exc is not None
    raise last_exc


def _could_be_pseudo_tool_prefix(text: str) -> bool:
    stripped = (text or "").lstrip()
    if not stripped:
        return True
    if len(stripped) > 260 or "\n\n" in stripped:
        return False
    low = stripped.lower()
    return (
        low.startswith("<")
        or low.startswith("```")
        or low.startswith("web_search")
        or "web_search".startswith(low)
        or low.startswith("search(")
        or "search(".startswith(low)
    )


async def run_agentic_stream(
    *,
    conversation_id: str,
    assistant: str,
    prompt_messages: list[dict[str, Any]],
    model: str,
    model_candidates: Optional[list[str]] = None,
    temperature: float,
    cancel_event: asyncio.Event,
    request: Optional[Request] = None,
    outcome: AgentLoopOutcome,
    persist_tool_messages: bool = True,
    agent_mode: bool = False,
    on_plan_update: Optional[Callable[[list[dict[str, str]]], Any]] = None,
    on_approval_status: Optional[Callable[[bool, Optional[dict[str, Any]]], Any]] = None,
    task_id: Optional[str] = None,
    run_id: Optional[str] = None,
    task_title: Optional[str] = None,
    approval_timeout_seconds: Optional[float] = None,
    web_search_sources: Optional[list[dict[str, Any]]] = None,
    web_search_query: Optional[str] = None,
    browser_open: bool = False,
    browser_url: Optional[str] = None,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """
    Yield `(event_name, payload_dict)` pairs for SSE streaming while running
    up to `settings.mcp_tool_max_rounds` (or `settings.agent_max_rounds` in
    Agent Mode) of MCP and virtual tool execution.
    """
    from app.services.llm.freellmapi_client import filter_configured_candidates

    base_candidates = list(model_candidates) if model_candidates else [model]
    # Enrich candidate pool with live cached router models for mid-stream handoff,
    # filtered strictly to configured providers and capped to avoid 270-call storms.
    raw_pool: list[str] = []
    has_auto = False
    for c in base_candidates:
        if not c:
            continue
        if c == "auto":
            has_auto = True
        elif c not in raw_pool:
            raw_pool.append(c)
    for live_m in freellmapi_client.get_cached_model_ids():
        if live_m and live_m != "auto" and live_m not in raw_pool:
            raw_pool.append(live_m)
    if has_auto or not raw_pool:
        raw_pool.append("auto")
    candidates: list[str] = filter_configured_candidates(
        raw_pool,
        include_auto_fallback=has_auto or not raw_pool,
    )
    active_model = candidates[0]
    attempted_models: set[str] = set()
    handoff_count = 0
    max_handoffs_per_turn = 2

    bounded_prompt = _truncate_oversized_history_messages(prompt_messages)
    history_budget = (
        min(int(settings.context_max_tokens), AGENT_MODE_MAX_HISTORY_TOKENS)
        if agent_mode
        else int(settings.context_max_tokens)
    )
    working_messages = await compact_chat_history(
        bounded_prompt,
        conversation_id=conversation_id,
        model=active_model,
        max_tokens=history_budget,
    )
    from app.services.personal_intelligence import is_trivial_smalltalk
    from app.services.chat.smart_intent import _extract_text as _extract_clean_user_text

    latest_user_text = ""
    for _msg in reversed(working_messages):
        if str(_msg.get("role") or "").lower() == "user":
            latest_user_text = _extract_clean_user_text(_msg.get("content")).strip()
            break
    is_bare_greeting = bool(not agent_mode and latest_user_text and is_trivial_smalltalk(latest_user_text))

    smart_groups = detect_smart_tool_groups(
        working_messages,
        agent_mode=agent_mode,
        browser_open=browser_open,
    )
    if is_bare_greeting:
        active_tools = []
    elif "get_openai_tools" in mcp_manager.__dict__:
        active_tools = list(mcp_manager.get_openai_tools())
    elif agent_mode:
        active_tools = list(mcp_manager.get_openai_tools(server_ids=None))
    elif smart_groups["any_mcp"]:
        scoped_servers = select_relevant_server_ids(
            working_messages,
            agent_mode=False,
            browser_open=browser_open,
        )
        active_tools = list(mcp_manager.get_openai_tools(server_ids=scoped_servers))
    else:
        active_tools = []

    if (
        not is_bare_greeting
        and browser_open
        and browser_url
        and str(browser_url).strip()
        and (agent_mode or smart_groups["playwright"])
    ):
        safe_browser_url = str(browser_url).strip()[:500]
        working_messages = list(working_messages) + [
            {
                "role": "system",
                "content": (
                    f"Live embedded browser context: the user currently has the browser pane open at {safe_browser_url}. "
                    "Use Playwright tools directly if the user asks to inspect or interact with it."
                ),
            }
        ]

    existing_tool_names = {
        str((t.get("function") or {}).get("name") or "") for t in active_tools if isinstance(t, dict)
    }
    if not is_bare_greeting and (agent_mode or smart_groups["memory"]):
        for mem_schema in NATIVE_MEMORY_TOOL_SCHEMAS:
            mname = str((mem_schema.get("function") or {}).get("name") or "")
            if mname and mname not in existing_tool_names:
                active_tools.append(mem_schema)
                existing_tool_names.add(mname)
    if agent_mode:
        active_tools.append(OPENSOLEN_UPDATE_PLAN_TOOL_SCHEMA)
    if not is_bare_greeting and settings.terminal_tool_enabled and (agent_mode or smart_groups["terminal"]):
        active_tools.append(OPENSOLEN_RUN_COMMAND_TOOL_SCHEMA)
    if active_tools:
        active_tools = _compact_tool_schemas(active_tools)
    max_rounds = max(
        1,
        int(settings.agent_max_rounds if agent_mode else settings.mcp_tool_max_rounds),
    )

    pseudo_search_executed = False
    active_web_sources: list[dict[str, Any]] = list(web_search_sources or [])
    active_web_query = web_search_query or ""
    last_succeeded_tool_sig: Optional[tuple[str, str]] = None

    for round_idx in range(1, max_rounds + 1):
        if cancel_event.is_set() or await _is_disconnected(request):
            outcome.stopped = True
            return

        outcome.rounds = round_idx
        round_text_parts: list[str] = []
        buffered_pseudo_parts: list[str] = []
        holding_pseudo_buffer = True
        tool_call_acc: dict[int, dict[str, Any]] = {}
        finish_reason: Optional[str] = None

        max_429_retries = 2
        backoff_schedule = (2.0, 4.0)
        attempt = 0
        continuation_mode = False
        need_overlap_trim = False

        while True:
            emitted_any_in_attempt = False
            stream_err: Optional[str] = None
            stream_exc: Optional[Exception] = None
            attempted_models.add(active_model)

            pruned_working = prune_rolling_tool_history(working_messages)
            if continuation_mode and round_text_parts:
                already_so_far = "".join(round_text_parts)
                turn_messages = list(pruned_working) + [
                    {"role": "assistant", "content": already_so_far},
                    {
                        "role": "system",
                        "content": (
                            "Continue seamlessly from the exact point where the previous assistant "
                            "message stopped. Do NOT repeat text already written."
                        ),
                    },
                ]
            else:
                turn_messages = pruned_working

            payload: dict[str, Any] = {
                "model": active_model,
                "messages": turn_messages,
                "temperature": temperature,
                "stream": True,
            }
            if active_tools:
                payload["tools"] = active_tools

            remaining_candidates = [active_model] + [
                c for c in candidates if c != active_model and c not in attempted_models
            ]

            if conversation_id:
                payload["_session_id"] = conversation_id
            try:
                async for used_model, chunk in _stream_with_fallback(payload, remaining_candidates):
                    if used_model != active_model:
                        attempted_models.add(used_model)
                        active_model = used_model
                    if cancel_event.is_set() or await _is_disconnected(request):
                        outcome.final_text = "".join(round_text_parts)
                        outcome.stopped = True
                        return

                    chunk_type = chunk.get("type")
                    if chunk_type == "meta":
                        outcome.routed_via = chunk.get("routed_via")
                        outcome.served_provider = chunk.get("served_provider")
                        outcome.served_model = chunk.get("served_model")
                        outcome.fallback_attempts = int(chunk.get("fallback_attempts") or 0)
                        outcome.fallback_trail = chunk.get("fallback_trail")
                        outcome.fallback_trail_summary = chunk.get("fallback_trail_summary")
                        yield (
                            "meta",
                            {
                                "routed_via": outcome.routed_via,
                                "served_provider": outcome.served_provider,
                                "served_model": outcome.served_model,
                                "fallback_attempts": outcome.fallback_attempts,
                                "fallback_trail_summary": outcome.fallback_trail_summary,
                            },
                        )
                    elif chunk_type == "delta":
                        emitted_any_in_attempt = True
                        content = _INTERNAL_XML_TAG_RE.sub("", chunk.get("content") or "")
                        reasoning = chunk.get("reasoning")
                        delta_tool_calls = chunk.get("tool_calls")
                        raw_chunk = chunk.get("chunk") or {}
                        choices = raw_chunk.get("choices") or []
                        if choices and isinstance(choices[0], dict):
                            fr = choices[0].get("finish_reason")
                            if fr:
                                finish_reason = str(fr)

                        if delta_tool_calls and isinstance(delta_tool_calls, list):
                            _merge_tool_call_delta(tool_call_acc, delta_tool_calls)

                        emit_content = ""
                        if content:
                            if need_overlap_trim:
                                content = _strip_continuation_overlap("".join(round_text_parts), content)
                                need_overlap_trim = False
                            if content:
                                round_text_parts.append(content)
                                outcome.final_text = "".join(round_text_parts)
                                if holding_pseudo_buffer:
                                    buffered_pseudo_parts.append(content)
                                    buffered_str = "".join(buffered_pseudo_parts)
                                    if not _could_be_pseudo_tool_prefix(buffered_str):
                                        emit_content = buffered_str
                                        buffered_pseudo_parts.clear()
                                        holding_pseudo_buffer = False
                                else:
                                    emit_content = content
                        if reasoning:
                            outcome.accumulated_reasoning += str(reasoning)

                        delta_payload: dict[str, Any] = {}
                        if emit_content:
                            delta_payload["content"] = emit_content
                        if reasoning:
                            delta_payload["reasoning"] = reasoning
                        if delta_payload:
                            yield ("delta", delta_payload)
                    elif chunk_type == "usage":
                        yield ("usage", {"usage": chunk.get("usage")})
                    elif chunk_type == "error":
                        stream_err = str(chunk.get("error", "Stream error"))
                        break
            except asyncio.CancelledError:
                outcome.final_text = "".join(round_text_parts)
                outcome.stopped = True
                raise
            except FreeLLMAPIError as exc:
                if not emitted_any_in_attempt:
                    attempted_models.update(remaining_candidates)
                stream_err = str(exc)
                stream_exc = exc

            if stream_err is not None:
                has_partial_progress = bool("".join(round_text_parts).strip()) or round_idx > 1
                is_rate_limit = _is_transient_rate_limit_error(stream_err)
                next_candidate = next(
                    (c for c in candidates if c not in attempted_models),
                    None,
                )

                # 1. Seamless mid-stream (or post-tool) model handoff when another candidate exists
                if (
                    _is_handoff_eligible_error(stream_err)
                    and next_candidate is not None
                    and handoff_count < max_handoffs_per_turn
                ):
                    from_model = active_model
                    active_model = next_candidate
                    handoff_count += 1
                    reason_code = "rate_limit" if is_rate_limit else "provider_error"
                    total_attempts = max(2, min(len(candidates), max_handoffs_per_turn + 1))
                    step_num = min(handoff_count + 1, total_attempts)
                    status_msg = f"Switching to fallback model ({step_num}/{total_attempts})…"
                    switch_info = {
                        "from_model": from_model,
                        "to_model": active_model,
                        "reason": reason_code,
                        "attempt": step_num,
                        "max_attempts": total_attempts,
                        "message": status_msg,
                    }
                    outcome.model_switches.append(switch_info)
                    yield ("model_switch", switch_info)
                    yield (
                        "status",
                        {
                            "stage": "model_switch",
                            "message": status_msg,
                            "attempt": step_num,
                            "max_attempts": total_attempts,
                            "to_model": active_model,
                        },
                    )
                    if "".join(round_text_parts).strip():
                        continuation_mode = True
                        need_overlap_trim = True
                    finish_reason = None
                    continue

                # 2. Brief backoff retry if zero tokens emitted yet and retries remain.
                # When multiple distinct configured models were already tried and all
                # returned 429/cooldown, cap to 1 short backoff instead of repeating loops.
                effective_429_retries = 1 if len(candidates) > 1 else max_429_retries
                if (
                    not emitted_any_in_attempt
                    and not has_partial_progress
                    and attempt < effective_429_retries
                    and is_rate_limit
                ):
                    delay = backoff_schedule[min(attempt, len(backoff_schedule) - 1)]
                    attempt += 1
                    logger.warning(
                        "Transient 429/rate-limit on agent round %d (attempt %d/%d); retrying in %.1fs.",
                        round_idx,
                        attempt,
                        effective_429_retries + 1,
                        delay,
                    )
                    try:
                        await asyncio.wait_for(cancel_event.wait(), timeout=delay)
                        outcome.final_text = "".join(round_text_parts)
                        outcome.stopped = True
                        return
                    except asyncio.TimeoutError:
                        pass
                    if await _is_disconnected(request):
                        outcome.final_text = "".join(round_text_parts)
                        outcome.stopped = True
                        return
                    attempted_models.discard(active_model)
                    tool_call_acc.clear()
                    finish_reason = None
                    continue

                # 3. All models exhausted after partial progress -> preserve cleanly as incomplete!
                if has_partial_progress:
                    outcome.final_text = "".join(round_text_parts)
                    outcome.incomplete = True
                    outcome.incomplete_reason = "rate_limit" if is_rate_limit else "provider_error"
                    outcome.resume_available = True
                    return

                # 4. Zero progress made and no fallback left
                if stream_exc is not None:
                    raise stream_exc
                err_msg = redact_text(stream_err)
                outcome.error = err_msg
                yield ("error", {"error": err_msg})
                return
            break

        round_text = "".join(round_text_parts)
        tool_calls = _finalize_tool_calls(tool_call_acc)

        if not tool_calls:
            from app.services.research import (
                build_fast_web_search_context,
                extract_pseudo_tool_query,
                format_web_sources_payload,
                is_raw_pseudo_tool_reply,
                run_fast_web_search,
                synthesize_fallback_web_answer,
            )

            if is_raw_pseudo_tool_reply(round_text):
                extracted_q = extract_pseudo_tool_query(round_text) or active_web_query
                if not active_web_sources and not pseudo_search_executed and extracted_q:
                    pseudo_search_executed = True
                    yield (
                        "status",
                        {
                            "stage": "web_search",
                            "message": "Searching the web…",
                            "auto_web_search": True,
                        },
                    )
                    try:
                        fetched_sources, _ws_warn = await run_fast_web_search(
                            extracted_q,
                            cancel_event=cancel_event,
                        )
                        formatted_sources = format_web_sources_payload(fetched_sources, used=True)
                        active_web_sources = formatted_sources
                        active_web_query = extracted_q
                        outcome.captured_web_sources = formatted_sources
                        yield (
                            "status",
                            {
                                "stage": "web_search_done",
                                "message": "Searched the web",
                                "auto_web_search": True,
                                "source_count": len(formatted_sources),
                            },
                        )
                        if formatted_sources:
                            yield (
                                "sources",
                                {
                                    "sources": [],
                                    "web_sources": formatted_sources,
                                },
                            )
                        ws_ctx = build_fast_web_search_context(extracted_q, fetched_sources)
                        working_messages.append({"role": "system", "content": ws_ctx})
                        buffered_pseudo_parts.clear()
                        continue
                    except Exception:
                        logger.warning("Auto-intercepted pseudo-tool web search failed.", exc_info=True)

                synthesized = synthesize_fallback_web_answer(
                    extracted_q or active_web_query or "",
                    active_web_sources,
                )
                outcome.final_text = synthesized
                yield ("delta", {"content": synthesized})
                return
            if buffered_pseudo_parts:
                yield ("delta", {"content": "".join(buffered_pseudo_parts)})
                buffered_pseudo_parts.clear()
            outcome.final_text = round_text
            return

        # Persist assistant tool-call message
        tool_calls_json = json.dumps(tool_calls, ensure_ascii=False)
        if persist_tool_messages:
            add_message(
                conversation_id,
                assistant,
                "assistant",
                round_text,
                routed_via=outcome.routed_via,
                tool_calls_json=tool_calls_json,
            )

        working_messages.append(
            {
                "role": "assistant",
                "content": round_text or None,
                "tool_calls": tool_calls,
            }
        )

        turn_nonce = generate_turn_nonce()

        # Execute each requested MCP tool call sequentially while honoring policy & cancellation
        for call in tool_calls:
            if cancel_event.is_set() or await _is_disconnected(request):
                outcome.stopped = True
                return

            call_id = call["id"]
            tool_name = call["function"]["name"]
            raw_args = call["function"]["arguments"]
            parsed_args = _parse_tool_arguments(raw_args)

            # 0. Built-in virtual tool: opensolen_update_plan (never forwarded to external MCP servers)
            if (
                tool_name == OPENSOLEN_UPDATE_PLAN_TOOL_NAME
                or tool_name.endswith(f"__{OPENSOLEN_UPDATE_PLAN_TOOL_NAME}")
            ):
                steps = _normalize_plan_steps(parsed_args.get("steps"))
                outcome.plan_steps = steps
                await _invoke_callback(on_plan_update, steps)
                yield ("plan_update", {"steps": steps})
                plan_ack = "Plan updated."
                if persist_tool_messages:
                    add_message(
                        conversation_id,
                        assistant,
                        "tool",
                        plan_ack,
                        tool_call_id=call_id,
                        name=OPENSOLEN_UPDATE_PLAN_TOOL_NAME,
                    )
                working_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": OPENSOLEN_UPDATE_PLAN_TOOL_NAME,
                        "content": plan_ack,
                    }
                )
                continue

            # 0a. Built-in native memory tools (policy-gated via policy.py / ApprovalBroker)
            canonical_mem_tool = resolve_native_memory_tool_name(tool_name)
            if canonical_mem_tool is not None:
                is_background_task = bool(task_id or run_id)
                mem_cfg = {
                    "auto_approve_writes": (
                        False if is_background_task else bool(settings.memory_auto_approve_writes)
                    )
                }
                mem_denied, mem_deny_reason = is_tool_denied("memory", canonical_mem_tool, mem_cfg)
                if mem_denied:
                    output_text = mem_deny_reason or "Memory tool blocked by OpenSolen security policy."
                    safe_preview = redact_text(output_text)[:400]
                    yield (
                        "tool_result",
                        {
                            "id": call_id,
                            "name": canonical_mem_tool,
                            "summary": safe_preview,
                            "result_preview": safe_preview,
                            "error_message": safe_preview,
                            "denied": True,
                            "ok": False,
                        },
                    )
                    if persist_tool_messages:
                        add_message(
                            conversation_id,
                            assistant,
                            "tool",
                            output_text,
                            tool_call_id=call_id,
                            name=canonical_mem_tool,
                        )
                    working_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "name": canonical_mem_tool,
                            "content": output_text,
                        }
                    )
                    continue

                mem_needs_approval, mem_reason = requires_approval("memory", canonical_mem_tool, mem_cfg)
                if mem_needs_approval:
                    pending = approval_broker.create_request(
                        conversation_id=conversation_id,
                        server_id="memory",
                        tool_name=canonical_mem_tool,
                        arguments=parsed_args,
                        reason=mem_reason,
                        tool_call_id=call_id,
                        task_id=task_id,
                        run_id=run_id,
                        task_title=task_title,
                    )
                    yield (
                        "tool_approval_required",
                        {
                            "approval_id": pending.approval_id,
                            "tool_call_id": call_id,
                            "server_id": "memory",
                            "tool_name": canonical_mem_tool,
                            "display_name": format_display_name("memory", canonical_mem_tool),
                            "arguments": parsed_args,
                            "reason": mem_reason,
                            "summary": describe_tool_action_plain_english("memory", canonical_mem_tool, parsed_args),
                            "task_id": task_id,
                            "run_id": run_id,
                            "task_title": task_title,
                        },
                    )
                    await _invoke_callback(on_approval_status, True, pending.to_dict())
                    try:
                        approved, decision_status = await approval_broker.await_decision(
                            pending.approval_id,
                            cancel_event=cancel_event,
                            timeout_seconds=approval_timeout_seconds,
                        )
                    finally:
                        await _invoke_callback(on_approval_status, False, None)

                    if (
                        decision_status == "cancelled"
                        or cancel_event.is_set()
                        or await _is_disconnected(request)
                    ):
                        outcome.stopped = True
                        return

                    if not approved:
                        deny_summary = (
                            "Denied by user"
                            if decision_status != "timeout"
                            else "Denied by user (timed out)"
                        )
                        deny_model_msg = "Memory write was denied by the user."
                        yield (
                            "tool_result",
                            {
                                "id": call_id,
                                "name": canonical_mem_tool,
                                "summary": deny_summary,
                                "ok": False,
                            },
                        )
                        if persist_tool_messages:
                            add_message(
                                conversation_id,
                                assistant,
                                "tool",
                                deny_model_msg,
                                tool_call_id=call_id,
                                name=canonical_mem_tool,
                            )
                        working_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call_id,
                                "name": canonical_mem_tool,
                                "content": deny_model_msg,
                            }
                        )
                        continue

                yield (
                    "tool_start",
                    {
                        "id": call_id,
                        "name": canonical_mem_tool,
                        "arguments": parsed_args,
                    },
                )
                try:
                    mem_result = await execute_native_memory_tool(canonical_mem_tool, parsed_args)
                    output_text = _bound_tool_output(json.dumps(mem_result, ensure_ascii=False))
                    ok = not bool(mem_result.get("error"))
                    taint_store.record_tool_result(conversation_id, "memory", canonical_mem_tool)
                except Exception as exc:
                    output_text = f"Memory tool execution failed: {redact_text(str(exc))}"
                    ok = False

                yield (
                    "tool_result",
                    {
                        "id": call_id,
                        "name": canonical_mem_tool,
                        "summary": _summarize_tool_output(output_text),
                        "ok": ok,
                    },
                )
                if ok and canonical_mem_tool in ("memory_write", "write_note", "edit_note"):
                    mem_title = (
                        str(parsed_args.get("title") or parsed_args.get("key") or parsed_args.get("path") or "").strip()
                        or _summarize_tool_output(output_text, max_chars=80)
                    )
                    yield (
                        "memory_updated",
                        {
                            "conversation_id": conversation_id,
                            "tool": canonical_mem_tool,
                            "title": mem_title,
                            "summary": _summarize_tool_output(output_text, max_chars=160),
                        },
                    )
                if persist_tool_messages:
                    add_message(
                        conversation_id,
                        assistant,
                        "tool",
                        output_text,
                        tool_call_id=call_id,
                        name=canonical_mem_tool,
                    )
                working_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": canonical_mem_tool,
                        "content": output_text,
                    }
                )
                continue

            # 0b. Built-in virtual tool: opensolen_run_command (ALWAYS policy-gated via ApprovalBroker)
            if (
                tool_name == OPENSOLEN_RUN_COMMAND_TOOL_NAME
                or tool_name.endswith(f"__{OPENSOLEN_RUN_COMMAND_TOOL_NAME}")
            ):
                if not settings.terminal_tool_enabled:
                    disabled_msg = "Sandboxed terminal tool is disabled by server configuration."
                    yield (
                        "tool_result",
                        {"id": call_id, "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME, "summary": disabled_msg, "ok": False},
                    )
                    if persist_tool_messages:
                        add_message(
                            conversation_id,
                            assistant,
                            "tool",
                            disabled_msg,
                            tool_call_id=call_id,
                            name=OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                        )
                    working_messages.append(
                        {"role": "tool", "tool_call_id": call_id, "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME, "content": disabled_msg}
                    )
                    continue

                req_exe = str(parsed_args.get("executable") or "").strip()
                raw_cmd_args = parsed_args.get("args")
                req_args = [str(a) for a in raw_cmd_args] if isinstance(raw_cmd_args, list) else []
                req_cwd = parsed_args.get("cwd")
                req_timeout = parsed_args.get("timeout_seconds")

                try:
                    resolved_cwd_str = str(resolve_jailed_cwd(req_cwd))
                except TerminalPolicyError as exc:
                    err_text = str(exc)
                    yield (
                        "tool_result",
                        {"id": call_id, "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME, "summary": err_text, "ok": False},
                    )
                    if persist_tool_messages:
                        add_message(
                            conversation_id,
                            assistant,
                            "tool",
                            err_text,
                            tool_call_id=call_id,
                            name=OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                        )
                    working_messages.append(
                        {"role": "tool", "tool_call_id": call_id, "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME, "content": err_text}
                    )
                    continue

                iso_status = await get_terminal_isolation_status()
                iso_backend = str(iso_status.get("effective_mode") or "local")
                iso_docker_net = (
                    str(iso_status.get("docker_network") or "none")
                    if iso_backend == "docker"
                    else None
                )
                display_args = {
                    "executable": req_exe,
                    "args": req_args,
                    "cwd": resolved_cwd_str,
                    "timeout_seconds": req_timeout if req_timeout is not None else settings.terminal_timeout_seconds,
                }
                _needs_approval, term_reason = requires_approval(
                    "terminal", OPENSOLEN_RUN_COMMAND_TOOL_NAME, None
                )
                if iso_backend == "docker":
                    net_label = "bridge network" if iso_docker_net == "bridge" else "no network"
                    term_reason = (
                        f"Executes a terminal command inside an isolated Docker container ({net_label}, "
                        "workspace mounted at /workspace). Explicit user approval is always required."
                    )
                elif iso_backend == "wsl":
                    term_reason = (
                        "Executes a terminal command inside a WSL2 Linux sandbox (workspace-scoped). "
                        "Explicit user approval is always required."
                    )
                elif iso_backend == "unavailable":
                    term_reason = (
                        str(iso_status.get("reason") or "Requested terminal isolation backend is unavailable.")
                        + " Explicit user approval is always required."
                    )
                # Terminal execution ALWAYS requires explicit user approval
                pending = approval_broker.create_request(
                    conversation_id=conversation_id,
                    server_id="terminal",
                    tool_name=OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                    arguments=display_args,
                    reason=term_reason,
                    tool_call_id=call_id,
                    task_id=task_id,
                    run_id=run_id,
                    task_title=task_title,
                    isolation_backend=iso_backend,
                    docker_network=iso_docker_net,
                )
                approval_payload: dict[str, Any] = {
                    "approval_id": pending.approval_id,
                    "tool_call_id": call_id,
                    "server_id": "terminal",
                    "tool_name": OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                    "display_name": "Run Terminal Command",
                    "arguments": display_args,
                    "reason": term_reason,
                    "summary": describe_tool_action_plain_english("terminal", OPENSOLEN_RUN_COMMAND_TOOL_NAME, display_args),
                    "task_id": task_id,
                    "run_id": run_id,
                    "task_title": task_title,
                    "isolation_backend": iso_backend,
                }
                if iso_docker_net is not None:
                    approval_payload["docker_network"] = iso_docker_net
                yield ("tool_approval_required", approval_payload)

                await _invoke_callback(on_approval_status, True, pending.to_dict())
                try:
                    approved, decision_status = await approval_broker.await_decision(
                        pending.approval_id,
                        cancel_event=cancel_event,
                        timeout_seconds=approval_timeout_seconds,
                    )
                finally:
                    await _invoke_callback(on_approval_status, False, None)

                if (
                    decision_status == "cancelled"
                    or cancel_event.is_set()
                    or await _is_disconnected(request)
                ):
                    outcome.stopped = True
                    return

                if not approved:
                    deny_summary = (
                        "Denied by user"
                        if decision_status != "timeout"
                        else "Denied by user (timed out)"
                    )
                    deny_model_msg = "Terminal command was denied by the user."
                    yield (
                        "tool_result",
                        {
                            "id": call_id,
                            "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                            "summary": deny_summary,
                            "ok": False,
                        },
                    )
                    if persist_tool_messages:
                        add_message(
                            conversation_id,
                            assistant,
                            "tool",
                            deny_model_msg,
                            tool_call_id=call_id,
                            name=OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                        )
                    working_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                            "content": deny_model_msg,
                        }
                    )
                    continue

                yield (
                    "tool_start",
                    {
                        "id": call_id,
                        "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                        "arguments": display_args,
                    },
                )
                try:
                    cmd_result = await execute_terminal_command(
                        executable=req_exe,
                        args=req_args,
                        cwd=req_cwd,
                        timeout_seconds=int(req_timeout) if req_timeout is not None else None,
                        cancel_event=cancel_event,
                    )
                    output_text = _bound_tool_output(
                        json.dumps(cmd_result, ensure_ascii=False)
                    )
                    ok = bool(cmd_result.get("ok"))
                    taint_store.record_tool_result(conversation_id, "terminal", OPENSOLEN_RUN_COMMAND_TOOL_NAME)
                except asyncio.CancelledError:
                    outcome.stopped = True
                    return
                except TerminalPolicyError as exc:
                    output_text = str(exc)
                    ok = False
                except Exception as exc:
                    output_text = f"Terminal execution failed: {redact_text(str(exc))}"
                    ok = False

                yield (
                    "tool_result",
                    {
                        "id": call_id,
                        "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                        "summary": _summarize_tool_output(output_text),
                        "ok": ok,
                    },
                )
                if persist_tool_messages:
                    add_message(
                        conversation_id,
                        assistant,
                        "tool",
                        output_text,
                        tool_call_id=call_id,
                        name=OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                    )
                working_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME,
                        "content": output_text,
                    }
                )
                continue

            server_id, raw_tool_name, server_cfg = mcp_manager.resolve_tool(tool_name)

            # 1. Hard denylist check
            denied, deny_reason = is_tool_denied(server_id, raw_tool_name, server_cfg)
            if denied:
                output_text = deny_reason or "Tool execution blocked by OpenSolen security policy."
                safe_preview = redact_text(output_text)[:400]
                yield (
                    "tool_result",
                    {
                        "id": call_id,
                        "name": tool_name,
                        "summary": safe_preview,
                        "result_preview": safe_preview,
                        "error_message": safe_preview,
                        "denied": True,
                        "ok": False,
                    },
                )
                if persist_tool_messages:
                    add_message(
                        conversation_id,
                        assistant,
                        "tool",
                        output_text,
                        tool_call_id=call_id,
                        name=tool_name,
                    )
                working_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": tool_name,
                        "content": output_text,
                    }
                )
                continue

            # 2. Human-in-the-loop approval gate for mutating/sensitive tools & cross-boundary taint guard
            needs_approval, approval_reason = requires_approval(
                server_id, raw_tool_name, server_cfg
            )
            taint_approval, taint_reason = taint_store.check_outbound_approval(
                conversation_id, server_id, raw_tool_name
            )
            if taint_approval:
                needs_approval = True
                approval_reason = taint_reason
            if needs_approval:
                pending = approval_broker.create_request(
                    conversation_id=conversation_id,
                    server_id=server_id,
                    tool_name=raw_tool_name,
                    arguments=parsed_args,
                    reason=approval_reason,
                    tool_call_id=call_id,
                    task_id=task_id,
                    run_id=run_id,
                    task_title=task_title,
                )
                yield (
                    "tool_approval_required",
                    {
                        "approval_id": pending.approval_id,
                        "tool_call_id": call_id,
                        "server_id": server_id,
                        "tool_name": raw_tool_name,
                        "display_name": format_display_name(server_id, raw_tool_name),
                        "arguments": parsed_args,
                        "reason": approval_reason,
                        "summary": describe_tool_action_plain_english(server_id, raw_tool_name, parsed_args),
                        "task_id": task_id,
                        "run_id": run_id,
                        "task_title": task_title,
                    },
                )

                await _invoke_callback(on_approval_status, True, pending.to_dict())
                try:
                    approved, decision_status = await approval_broker.await_decision(
                        pending.approval_id,
                        cancel_event=cancel_event,
                        timeout_seconds=approval_timeout_seconds,
                    )
                finally:
                    await _invoke_callback(on_approval_status, False, None)

                if (
                    decision_status == "cancelled"
                    or cancel_event.is_set()
                    or await _is_disconnected(request)
                ):
                    outcome.stopped = True
                    return

                if not approved:
                    deny_summary = (
                        "Denied by user"
                        if decision_status != "timeout"
                        else "Denied by user (timed out)"
                    )
                    deny_model_msg = "Tool call was denied by the user."
                    yield (
                        "tool_result",
                        {
                            "id": call_id,
                            "name": tool_name,
                            "summary": deny_summary,
                            "result_preview": deny_summary,
                            "error_message": deny_summary,
                            "denied": True,
                            "ok": False,
                        },
                    )
                    if persist_tool_messages:
                        add_message(
                            conversation_id,
                            assistant,
                            "tool",
                            deny_model_msg,
                            tool_call_id=call_id,
                            name=tool_name,
                        )
                    working_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "name": tool_name,
                            "content": deny_model_msg,
                        }
                    )
                    continue

            # 2a. Consecutive duplicate tool-call guard (Task AA): short-circuit identical back-to-back calls
            call_sig = normalize_tool_call_signature(tool_name, parsed_args)
            if last_succeeded_tool_sig is not None and call_sig == last_succeeded_tool_sig:
                dup_hint = (
                    f"[Duplicate tool call skipped: '{tool_name}' with identical arguments just succeeded above. "
                    "Use the result already in context and proceed to the next step or answer the user.]"
                )
                yield (
                    "tool_result",
                    {
                        "id": call_id,
                        "name": tool_name,
                        "summary": "Skipped duplicate consecutive tool call",
                        "result_preview": dup_hint,
                        "ok": True,
                    },
                )
                working_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": tool_name,
                        "content": dup_hint,
                    }
                )
                continue

            # 2b. Live Browser control handoff: ensure desktop embedded browser is open & visible, and pause cleanly if user took control
            browser_handback_note: Optional[str] = None
            if server_id == "playwright":
                if browser_live_broker.has_desktop_cdp:
                    initial_url = (
                        str(parsed_args.get("url") or "").strip()
                        if isinstance(parsed_args, dict)
                        else ""
                    )
                    browser_live_broker.publish_frame(
                        conversation_id,
                        url=initial_url or None,
                        status_text="Agent browsing…",
                        activate=True,
                        status="browsing",
                        agent_browsing=True,
                    )
                    yield (
                        "browser_state",
                        browser_live_broker.get_state(conversation_id, include_frame=False),
                    )
                if browser_live_broker.is_user_controlled(conversation_id):
                    yield (
                        "status",
                        {
                            "stage": "browser_paused",
                            "message": "Paused — waiting for you to hand back browser control",
                        },
                    )
                    proceed, browser_handback_note = await browser_live_broker.wait_for_agent_control(
                        conversation_id,
                        cancel_event=cancel_event,
                    )
                    if not proceed or cancel_event.is_set() or await _is_disconnected(request):
                        outcome.stopped = True
                        return
                else:
                    browser_handback_note = browser_live_broker.consume_handback_note(conversation_id)
                if browser_handback_note:
                    working_messages.append(
                        {
                            "role": "system",
                            "content": browser_handback_note,
                        }
                    )

            # 3. Approved or read-only tool: execute via MCPManager
            args_preview = redact_text(
                json.dumps(parsed_args, default=str, ensure_ascii=False)
            )[:300]
            yield (
                "tool_start",
                {
                    "id": call_id,
                    "name": tool_name,
                    "arguments": parsed_args,
                    "args_preview": args_preview,
                },
            )

            use_direct_call = "call_tool" in mcp_manager.__dict__
            tool_coro = (
                mcp_manager.call_tool(tool_name, parsed_args)
                if use_direct_call
                else mcp_manager.call_tool_with_media(tool_name, parsed_args)
            )
            tool_task = asyncio.create_task(tool_coro)
            cancel_waiter = asyncio.create_task(cancel_event.wait())
            raw_tool_images: list[dict[str, str]] = []
            try:
                done, _pending = await asyncio.wait(
                    {tool_task, cancel_waiter},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if cancel_waiter in done and not tool_task.done():
                    tool_task.cancel()
                    try:
                        await tool_task
                    except asyncio.CancelledError:
                        pass
                    outcome.stopped = True
                    return
                tool_res = await tool_task
                if isinstance(tool_res, tuple) and len(tool_res) == 3:
                    raw_output_text, ok, raw_tool_images = tool_res
                else:
                    raw_output_text, ok = tool_res
                output_text = (
                    compact_playwright_output(raw_output_text, tool_name=tool_name)
                    if server_id == "playwright"
                    else _bound_tool_output(raw_output_text)
                )
                last_succeeded_tool_sig = call_sig if ok else None
            finally:
                if not cancel_waiter.done():
                    cancel_waiter.cancel()

            saved_tool_images: list[dict[str, Any]] = []
            if raw_tool_images:
                saved_tool_images = await asyncio.to_thread(
                    _persist_tool_images,
                    raw_tool_images,
                    tool_name,
                )
                if saved_tool_images:
                    existing_ids = {img["file_id"] for img in outcome.captured_images}
                    for img in saved_tool_images:
                        if img["file_id"] not in existing_ids:
                            outcome.captured_images.append(img)
                            existing_ids.add(img["file_id"])
                else:
                    output_text = output_text.replace(
                        IMAGE_CAPTURED_PLACEHOLDER,
                        "[Tool returned an invalid or unsupported image that could not be displayed]",
                    )

            summary = _summarize_tool_output(output_text)
            result_preview = redact_text(output_text).strip()[:400]
            tool_result_payload: dict[str, Any] = {
                "id": call_id,
                "name": tool_name,
                "summary": summary,
                "result_preview": result_preview,
                "ok": ok,
            }
            if not ok:
                tool_result_payload["error_message"] = result_preview or "Tool execution failed."
            if saved_tool_images:
                tool_result_payload["images"] = saved_tool_images
            yield ("tool_result", tool_result_payload)

            # 3b. Live Browser frame capture & auto-open broadcast for Playwright actions
            if server_id == "playwright":
                page_url, page_title = browser_live_broker.extract_page_metadata(
                    raw_tool_name,
                    parsed_args,
                    raw_output_text,
                )
                if raw_tool_images:
                    last_frame = raw_tool_images[-1]
                    browser_live_broker.publish_frame(
                        conversation_id,
                        frame_b64=last_frame.get("data"),
                        frame_mime=last_frame.get("mime_type") or "image/png",
                        url=page_url,
                        title=page_title,
                        status_text="Agent browsing…",
                        activate=True,
                        status="browsing",
                        agent_browsing=True,
                    )
                elif browser_live_broker.has_desktop_cdp:
                    browser_live_broker.publish_frame(
                        conversation_id,
                        url=page_url,
                        title=page_title,
                        status_text="Agent browsing…",
                        activate=True,
                        status="browsing",
                        agent_browsing=True,
                    )
                else:
                    await browser_live_broker.capture_live_frame(
                        conversation_id,
                        timeout_seconds=4.0,
                        fallback_url=page_url,
                        fallback_title=page_title,
                        status_text="Agent browsing…",
                        broadcast=True,
                    )
                    browser_live_broker.publish_frame(
                        conversation_id,
                        url=page_url,
                        title=page_title,
                        status_text="Agent browsing…",
                        activate=True,
                        status="browsing",
                        agent_browsing=True,
                    )
                persisted_browser: Optional[dict[str, Any]] = None
                if ok and page_url:
                    try:
                        from app.services.chat.browser_state_store import record_navigation

                        persisted_browser = await asyncio.to_thread(
                            record_navigation,
                            conversation_id,
                            url=page_url,
                            title=page_title or "",
                            source="agent",
                            is_open=True,
                        )
                    except Exception:
                        logger.debug("Failed to persist agent browser navigation.", exc_info=True)
                emitted_browser_state = browser_live_broker.get_state(conversation_id, include_frame=False)
                if persisted_browser:
                    emitted_browser_state = {
                        **emitted_browser_state,
                        "history": persisted_browser.get("history", []),
                        "history_index": persisted_browser.get("history_index", -1),
                        "is_open": persisted_browser.get("is_open", True),
                    }
                yield (
                    "browser_state",
                    emitted_browser_state,
                )

            taint_store.record_tool_result(conversation_id, server_id, raw_tool_name)
            model_tool_content = (
                wrap_untrusted_tool_output(
                    output_text,
                    source=f"{server_id}__{raw_tool_name}",
                    nonce=turn_nonce,
                )
                if is_outbound_exfil_tool(server_id, raw_tool_name)
                else output_text
            )

            if persist_tool_messages:
                add_message(
                    conversation_id,
                    assistant,
                    "tool",
                    output_text,
                    tool_call_id=call_id,
                    name=tool_name,
                )

            working_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": tool_name,
                    "content": model_tool_content,
                }
            )

        # Emit explicit post-tool synthesis status so the user sees live progress
        if tool_calls:
            last_raw_name = str(tool_calls[-1].get("function", {}).get("name") or "tool")
            short_tool = last_raw_name.split("__", 1)[-1].replace("_", " ").strip().title() or "Tool"
            yield (
                "status",
                {
                    "stage": "tool_synthesis",
                    "message": f"Generating answer after {short_tool}…",
                },
            )

        # Re-compact if tool outputs pushed the working context over budget
        working_messages = await compact_chat_history(
            working_messages,
            conversation_id=conversation_id,
            model=active_model,
        )

    # If max rounds reached without a final text response, do one final answer pass without tools
    if not cancel_event.is_set() and not await _is_disconnected(request):
        final_parts: list[str] = []
        final_payload: dict[str, Any] = {
            "model": active_model,
            "messages": prune_rolling_tool_history(working_messages),
            "temperature": temperature,
            "stream": True,
        }
        if conversation_id:
            final_payload["_session_id"] = conversation_id
        async for _used_model, chunk in _stream_with_fallback(
            final_payload,
            candidates,
        ):
            if cancel_event.is_set() or await _is_disconnected(request):
                outcome.stopped = True
                return
            chunk_type = chunk.get("type")
            if chunk_type == "meta":
                outcome.routed_via = chunk.get("routed_via")
                outcome.served_provider = chunk.get("served_provider")
                outcome.served_model = chunk.get("served_model")
                outcome.fallback_attempts = int(chunk.get("fallback_attempts") or 0)
                outcome.fallback_trail = chunk.get("fallback_trail")
                outcome.fallback_trail_summary = chunk.get("fallback_trail_summary")
                yield (
                    "meta",
                    {
                        "routed_via": outcome.routed_via,
                        "served_provider": outcome.served_provider,
                        "served_model": outcome.served_model,
                        "fallback_attempts": outcome.fallback_attempts,
                        "fallback_trail_summary": outcome.fallback_trail_summary,
                    },
                )
            elif chunk_type == "delta":
                content = chunk.get("content") or ""
                reasoning = chunk.get("reasoning")
                if content:
                    final_parts.append(content)
                delta_payload = {}
                if content:
                    delta_payload["content"] = content
                if reasoning:
                    delta_payload["reasoning"] = reasoning
                if delta_payload:
                    yield ("delta", delta_payload)
            elif chunk_type == "error":
                outcome.error = redact_text(str(chunk.get("error", "Stream error")))
                yield ("error", {"error": outcome.error})
                return
        outcome.final_text = "".join(final_parts)
