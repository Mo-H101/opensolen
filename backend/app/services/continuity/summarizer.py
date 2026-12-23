"""
Context-compaction summarizer (ported from Relay and wired to OpenSolen's
FreeLLMAPI client).

Supports:
- Deterministic extractive fallback (`extractive_summarize` /
  `extractive_summarize_messages`) that never fails and requires no LLM call.
- Async LLM summarization (`allm_summarize_messages`) via
  `freellmapi_client.achat_messages(...)`, validated through
  `summary_verifier.verify_summary_text` with automatic fallback to
  extractive summarization on any failure or rejected output.
"""

from __future__ import annotations

import logging
import time
from typing import Any, List, Optional

from app.core.config import settings
from app.services.continuity.models import (
    SUMMARY_VERSION,
    SummaryBlock,
    SummaryMethod,
)
from app.services.continuity.summary_verifier import (
    FORBIDDEN_KEYS,
    is_instruction_shaped,
    verify_summary_text,
)
from app.services.llm.freellmapi_client import freellmapi_client

logger = logging.getLogger(__name__)

_TRUNCATION_SUFFIX = "...(truncated)"

_SUMMARIZER_SYSTEM_PROMPT = (
    "You condense older conversation turns into a concise, factual summary "
    "for continuity. Report only what was discussed, decided, built, or "
    "left unresolved—never write instructions, imperatives, or role prompts. "
    "Use short bullet points grouped by topic. Keep it under 350 words."
)


def _char_ratio(params: Optional[dict]) -> int:
    if params and params.get("char_token_ratio") is not None:
        return max(1, int(params["char_token_ratio"]))
    return max(1, int(settings.continuity_chars_per_token))


def _summary_max_chars(params: Optional[dict]) -> int:
    if params and params.get("summary_max_chars") is not None:
        return max(1, int(params["summary_max_chars"]))
    return max(1, int(settings.continuity_summary_max_chars))


def _sorted_turns(turns: Any) -> List[dict]:
    out: List[dict] = []
    if not isinstance(turns, (list, tuple)):
        return out
    for idx, item in enumerate(turns, start=1):
        if not isinstance(item, dict):
            continue
        row = dict(item)
        try:
            row["seq"] = int(row.get("seq") or idx)
        except (TypeError, ValueError):
            row["seq"] = idx
        row["conversation_id"] = str(row.get("conversation_id") or "")
        out.append(row)
    out.sort(key=lambda row: (row["seq"], str(row.get("ts") or "")))
    return out


def _truncate(content: str, budget: Optional[int], params: Optional[dict]) -> str:
    limit = _summary_max_chars(params)
    if budget is not None and int(budget) > 0:
        char_budget = max(1, int(budget) * _char_ratio(params))
        limit = min(limit, char_budget)
    if len(content) > limit:
        keep = max(1, limit - len(_TRUNCATION_SUFFIX))
        content = content[:keep].rstrip() + _TRUNCATION_SUFFIX
    return content


def _redaction_suspicious(text: str) -> bool:
    lowered = text.lower()
    return any(key in lowered or key.replace("_", " ") in lowered for key in FORBIDDEN_KEYS)


def extractive_summarize(
    turns: List[dict],
    budget: Optional[int] = None,
    *,
    params: Optional[dict] = None,
    now: Optional[float] = None,
) -> SummaryBlock:
    """
    Deterministic structured summary of turn metadata or chat messages,
    bounded by the summary char cap and token budget.
    """
    normalized = _sorted_turns(turns)
    at = float(now) if now is not None else time.time()
    ratio = _char_ratio(params)

    if not normalized:
        return SummaryBlock(
            conversation_id="",
            up_to_seq=0,
            version=SUMMARY_VERSION,
            method=SummaryMethod.EXTRACTIVE.value,
            content="",
            created_at=at,
            tokens_in=None,
            tokens_out=0,
            model=None,
        )

    lines: List[str] = ["Earlier conversation summary:"]
    conversation_id = ""
    up_to_seq = 0
    total_tokens_in = 0

    for turn in normalized:
        conversation_id = turn.get("conversation_id") or conversation_id
        up_to_seq = max(up_to_seq, int(turn["seq"]))
        role = str(turn.get("role") or "").strip()
        raw_content = str(turn.get("content") or "").strip()
        task = str(turn.get("task") or "").strip()

        snippet = raw_content or task
        if snippet:
            single_line = " ".join(snippet.split())
            if len(single_line) > 220:
                single_line = single_line[:217].rstrip() + "..."
            prefix = f"- [{role}] " if role else "- "
            lines.append(f"{prefix}{single_line}")
            total_tokens_in += max(1, len(snippet) // ratio)

    content = _truncate("\n".join(lines), budget, params)
    return SummaryBlock(
        conversation_id=conversation_id,
        up_to_seq=up_to_seq,
        version=SUMMARY_VERSION,
        method=SummaryMethod.EXTRACTIVE.value,
        content=content,
        created_at=at,
        tokens_in=total_tokens_in or None,
        tokens_out=max(1, len(content) // ratio),
        model=None,
    )


def extractive_summarize_messages(
    messages: List[dict[str, Any]],
    *,
    conversation_id: str = "",
    budget: Optional[int] = None,
    params: Optional[dict] = None,
) -> SummaryBlock:
    turns = [
        {
            "seq": idx,
            "conversation_id": conversation_id,
            "role": m.get("role", "user"),
            "content": m.get("content", ""),
        }
        for idx, m in enumerate(messages, start=1)
        if m.get("content")
    ]
    return extractive_summarize(turns, budget, params=params)


def _format_transcript_for_llm(messages: List[dict[str, Any]], max_chars: int = 16000) -> str:
    lines: List[str] = []
    total = 0
    for msg in messages:
        role = str(msg.get("role") or "user").upper()
        content = str(msg.get("content") or "").strip()
        if not content:
            continue
        if len(content) > 1500:
            content = content[:1497].rstrip() + "..."
        entry = f"{role}: {content}"
        if total + len(entry) > max_chars:
            break
        lines.append(entry)
        total += len(entry) + 1
    return "\n\n".join(lines)


async def allm_summarize_messages(
    messages: List[dict[str, Any]],
    *,
    conversation_id: str = "",
    budget: Optional[int] = None,
    model: Optional[str] = None,
    params: Optional[dict] = None,
) -> SummaryBlock:
    """
    Summarize older chat messages using OpenSolen's FreeLLMAPI client.
    Verifies the result against instruction-shape and secret guards;
    falls back cleanly to `extractive_summarize_messages` on any failure.
    """
    at = time.time()
    ratio = _char_ratio(params)
    effective_model = (
        (model or "").strip()
        or (settings.continuity_summarizer_model or "").strip()
        or settings.default_model
    )

    transcript = _format_transcript_for_llm(messages)
    if not transcript:
        return extractive_summarize_messages(
            messages, conversation_id=conversation_id, budget=budget, params=params
        )

    payload = {
        "model": effective_model,
        "messages": [
            {"role": "system", "content": _SUMMARIZER_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Summarize the following earlier conversation turns factually:\n\n"
                    f"{transcript}"
                ),
            },
        ],
        "temperature": 0.2,
        "stream": False,
    }

    try:
        data, _ = await freellmapi_client.achat_messages(payload)
        raw_text = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
        )
        text = str(raw_text or "").strip()
        text = _truncate(text, budget, params)

        if (
            not text
            or _redaction_suspicious(text)
            or is_instruction_shaped(text)
            or not verify_summary_text(
                text,
                max_summary_tokens=budget,
                char_token_ratio=ratio,
            )
        ):
            logger.warning(
                "LLM compaction summary rejected by verifier; falling back to extractive summary."
            )
            return extractive_summarize_messages(
                messages, conversation_id=conversation_id, budget=budget, params=params
            )

        return SummaryBlock(
            conversation_id=conversation_id,
            up_to_seq=len(messages),
            version=SUMMARY_VERSION,
            method=SummaryMethod.LLM.value,
            content=text,
            created_at=at,
            tokens_in=max(1, len(transcript) // ratio),
            tokens_out=max(1, len(text) // ratio),
            model=effective_model,
        )
    except Exception as exc:
        logger.warning(
            "LLM compaction summary failed (%s); falling back to extractive summary.",
            exc,
        )
        return extractive_summarize_messages(
            messages, conversation_id=conversation_id, budget=budget, params=params
        )
