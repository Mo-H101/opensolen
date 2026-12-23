"""
Context manager for OpenSolen (ported from Relay's P9b context manager).

Handles token estimation, budget split, deterministic turn compaction,
and async chat-history compaction so long conversations compact older
turns into a verified summary while preserving recent turns verbatim.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import replace
from typing import Any, Callable, List, Optional, Tuple

from app.core.config import settings
from app.services.continuity.models import (
    CompactionMethod,
    CompactionReason,
    CompactionResult,
    SummaryBlock,
)
from app.services.continuity.summarizer import (
    allm_summarize_messages,
    extractive_summarize,
)
from app.services.llm.freellmapi_client import FreeLLMAPIHTTPError

logger = logging.getLogger(__name__)


class ContextOverflowSignal(Exception):
    """Marker for a context-overflow failure."""


_CONTEXT_OVERFLOW_MARKERS = (
    "context length",
    "context_length",
    "context window",
    "maximum context",
    "max context",
    "too many tokens",
    "token limit",
    "exceeded the prompt",
)

_TAIL_TRUNCATION_SUFFIX = "...(tail truncated)"


def _turn_cost(turn: dict) -> int:
    """Nominal token cost of one turn's metadata or message content."""
    try:
        cost = int(turn.get("tokens_in") or 0) + int(turn.get("tokens_out") or 0)
        if cost > 0:
            return cost
    except (TypeError, ValueError):
        pass
    content = str(turn.get("content") or "")
    ratio = max(1, int(settings.continuity_chars_per_token))
    return max(1, len(content) // ratio)


def _normalize_turns(turns: Any) -> List[dict]:
    if not isinstance(turns, (list, tuple)):
        return []

    out: List[dict] = []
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


class ContextManager:
    """Deterministic budget/compaction math for OpenSolen's continuity layer."""

    def __init__(
        self,
        *,
        char_token_ratio: Optional[int] = None,
        context_token_budget: Optional[int] = None,
        output_reserve_tokens: Optional[int] = None,
        summary_share: Optional[float] = None,
        summary_max_chars: Optional[int] = None,
        tail_max_items: Optional[int] = None,
        summarizer_model: Optional[str] = None,
    ) -> None:
        self.char_token_ratio = max(
            1,
            int(
                char_token_ratio
                if char_token_ratio is not None
                else settings.continuity_chars_per_token
            ),
        )
        self.context_token_budget = max(
            1,
            int(
                context_token_budget
                if context_token_budget is not None
                else settings.context_max_tokens
            ),
        )
        self.output_reserve_tokens = max(
            0,
            int(
                output_reserve_tokens
                if output_reserve_tokens is not None
                else settings.continuity_output_reserve_tokens
            ),
        )
        self.summary_share = float(
            summary_share
            if summary_share is not None
            else settings.continuity_summary_share
        )
        self.summary_max_chars = max(
            1,
            int(
                summary_max_chars
                if summary_max_chars is not None
                else settings.continuity_summary_max_chars
            ),
        )
        self.tail_max_items = max(
            1,
            int(
                tail_max_items
                if tail_max_items is not None
                else settings.continuity_tail_max_items
            ),
        )
        self.summarizer_model = (
            (summarizer_model or "").strip()
            if summarizer_model is not None
            else str(settings.continuity_summarizer_model or "").strip()
        )

    def estimate_tokens(self, text: Any) -> int:
        return max(1, len(str(text or "")) // self.char_token_ratio)

    def estimate_message_tokens(self, message: dict[str, Any]) -> int:
        total = 4  # per-message framing overhead
        content = message.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    if part.get("type") == "image_url":
                        total += 1000  # nominal vision token cost (never count base64 chars)
                    elif part.get("text"):
                        total += self.estimate_tokens(part["text"])
        elif content:
            total += self.estimate_tokens(content)
        tool_calls = message.get("tool_calls") or message.get("tool_calls_json")
        if tool_calls:
            if isinstance(tool_calls, str):
                total += self.estimate_tokens(tool_calls)
            else:
                total += self.estimate_tokens(json.dumps(tool_calls, ensure_ascii=False))
        return total

    def estimate_messages_tokens(self, messages: List[dict[str, Any]]) -> int:
        return sum(self.estimate_message_tokens(m) for m in messages)

    def budget_split(
        self,
        budget: Optional[int] = None,
        reserve: Optional[int] = None,
        summary_share: Optional[float] = None,
    ) -> Tuple[int, int]:
        budget = int(budget if budget is not None else self.context_token_budget)
        reserve = int(reserve if reserve is not None else self.output_reserve_tokens)
        share = float(summary_share if summary_share is not None else self.summary_share)

        usable = max(0, budget - reserve)
        summary_budget = int(usable * share)
        tail_budget = usable - summary_budget
        return summary_budget, tail_budget

    def default_params(self) -> dict:
        return {
            "char_token_ratio": self.char_token_ratio,
            "context_token_budget": self.context_token_budget,
            "output_reserve_tokens": self.output_reserve_tokens,
            "summary_share": self.summary_share,
            "summary_max_chars": self.summary_max_chars,
            "tail_max_items": self.tail_max_items,
            "summarizer_model": self.summarizer_model,
        }

    def compact(
        self,
        turns: List[dict],
        budget: Optional[int] = None,
        params: Optional[dict] = None,
        *,
        summarizer: Optional[Callable[[List[dict], int], Optional[SummaryBlock]]] = None,
        now: Optional[float] = None,
        reason: str = CompactionReason.PREFLIGHT.value,
    ) -> CompactionResult:
        merged = dict(self.default_params())
        if isinstance(params, dict):
            merged.update(params)

        normalized = _normalize_turns(turns)
        conversation_id = (
            normalized[0].get("conversation_id", "") if normalized else ""
        )
        at = float(now) if now is not None else time.time()

        if not normalized:
            return CompactionResult(
                conversation_id=conversation_id,
                up_to_seq=0,
                reason=reason,
                method=CompactionMethod.TAIL_ONLY.value,
                summary=None,
                tail=[],
                from_tokens=0,
                to_tokens=0,
                summary_tokens=0,
                tail_tokens=0,
                created_at=at,
            )

        effective_budget = int(
            budget if budget is not None else merged["context_token_budget"]
        )
        summary_budget, tail_budget = self.budget_split(
            effective_budget,
            merged["output_reserve_tokens"],
            merged["summary_share"],
        )
        tail_cap = max(0, int(merged["tail_max_items"]))

        tail: List[dict] = []
        tail_tokens = 0
        for turn in reversed(normalized):
            if len(tail) >= tail_cap:
                break
            cost = _turn_cost(turn)
            if tail_tokens + cost > tail_budget:
                break
            tail.append(turn)
            tail_tokens += cost
        tail.reverse()

        summarized = normalized[: len(normalized) - len(tail)]

        summary = None
        summary_tokens = 0
        if summarized:
            if summarizer is None:
                block = extractive_summarize(
                    list(summarized), summary_budget, params=merged, now=at
                )
            else:
                block = summarizer(list(summarized), summary_budget)
            if block is not None:
                summary = replace(block, created_at=at)
                summary_tokens = int(summary.tokens_out or 0)

        if summarized:
            up_to_seq = max(turn["seq"] for turn in summarized)
            method = CompactionMethod.SUMMARY_TAIL.value
        elif tail:
            up_to_seq = max(turn["seq"] for turn in tail)
            method = CompactionMethod.TAIL_ONLY.value
        else:
            up_to_seq = 0
            method = CompactionMethod.TAIL_ONLY.value

        return CompactionResult(
            conversation_id=conversation_id,
            up_to_seq=up_to_seq,
            reason=reason,
            method=method,
            summary=summary,
            tail=tail,
            from_tokens=sum(_turn_cost(turn) for turn in normalized),
            to_tokens=summary_tokens + tail_tokens,
            summary_tokens=summary_tokens,
            tail_tokens=tail_tokens,
            created_at=at,
        )

    def serialize_tail(self, tail: List[dict]) -> str:
        try:
            items = []
            for turn in _normalize_turns(tail):
                items.append(
                    {
                        key: turn[key]
                        for key in sorted(turn)
                        if turn.get(key) is not None
                    }
                )
            text = json.dumps(
                items, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
        except (TypeError, ValueError):
            return "[]"

        bound = max(1, self.summary_max_chars)
        if len(text) > bound:
            keep = max(1, bound - len(_TAIL_TRUNCATION_SUFFIX))
            text = text[:keep] + _TAIL_TRUNCATION_SUFFIX
        return text

    def should_retry_compacted(self, error: Any) -> bool:
        if isinstance(error, ContextOverflowSignal):
            return True

        message = ""
        if isinstance(error, FreeLLMAPIHTTPError):
            message = str(error.message or "")
        elif isinstance(error, Exception):
            message = str(error)

        lowered = (message or "").lower()
        return any(marker in lowered for marker in _CONTEXT_OVERFLOW_MARKERS)


context_manager = ContextManager()


async def compact_chat_history(
    prompt_messages: List[dict[str, Any]],
    *,
    conversation_id: str = "",
    model: Optional[str] = None,
    max_tokens: Optional[int] = None,
) -> List[dict[str, Any]]:
    """
    Inspect an assembled OpenAI-format message list right before sending to
    FreeLLMAPI. If estimated tokens exceed `settings.context_max_tokens`,
    compact older non-system turns into a verified summary while preserving
    system instructions and the most recent verbatim turns.
    """
    budget = int(max_tokens if max_tokens is not None else settings.context_max_tokens)
    total_tokens = context_manager.estimate_messages_tokens(prompt_messages)
    if total_tokens <= budget:
        return prompt_messages

    # Separate leading system messages from conversation messages
    system_msgs: List[dict[str, Any]] = []
    convo_msgs: List[dict[str, Any]] = []
    in_leading_system = True
    for msg in prompt_messages:
        if in_leading_system and msg.get("role") == "system":
            system_msgs.append(msg)
        else:
            in_leading_system = False
            convo_msgs.append(msg)

    if len(convo_msgs) <= 2:
        return prompt_messages

    system_tokens = context_manager.estimate_messages_tokens(system_msgs)
    available = max(512, budget - system_tokens)
    summary_budget, tail_budget = context_manager.budget_split(
        budget=available,
        reserve=min(context_manager.output_reserve_tokens, available // 4),
    )

    # Keep the newest messages verbatim within tail_budget (always keeping at least the last user message)
    tail: List[dict[str, Any]] = []
    tail_tokens = 0
    for msg in reversed(convo_msgs):
        cost = context_manager.estimate_message_tokens(msg)
        if tail and (
            len(tail) >= context_manager.tail_max_items
            or tail_tokens + cost > tail_budget
        ):
            break
        tail.append(msg)
        tail_tokens += cost
    tail.reverse()

    # Never start the verbatim tail on an orphan `tool` message
    while len(tail) > 1 and tail[0].get("role") == "tool":
        tail.pop(0)

    older = convo_msgs[: len(convo_msgs) - len(tail)]
    if not older:
        return prompt_messages

    logger.info(
        "Compacting conversation %s: %d est. tokens > %d budget (%d older msgs -> summary, %d tail msgs kept).",
        conversation_id or "<ephemeral>",
        total_tokens,
        budget,
        len(older),
        len(tail),
    )

    summary_block = await allm_summarize_messages(
        older,
        conversation_id=conversation_id,
        budget=max(256, summary_budget),
        model=model,
    )

    compacted: List[dict[str, Any]] = list(system_msgs)
    if summary_block and summary_block.content.strip():
        compacted.append(
            {
                "role": "system",
                "content": (
                    "Earlier Conversation Summary (compacted for context window)\n"
                    "============================================================\n"
                    f"{summary_block.content.strip()}"
                ),
            }
        )
    compacted.extend(tail)
    return compacted
