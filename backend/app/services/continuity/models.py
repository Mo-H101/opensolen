"""
Versioned data records for OpenSolen's context-compaction continuity layer
(ported from Relay's continuity models).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Optional

MODEL_VERSION = 1
SUMMARY_VERSION = 1


class ConversationStatus(str, Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class TurnOutcome(str, Enum):
    OK = "ok"
    FAILED = "failed"
    DENIED = "denied"


class CompactionReason(str, Enum):
    PREFLIGHT = "preflight"
    OVERFLOW = "overflow"
    MANUAL = "manual"


class CompactionMethod(str, Enum):
    SUMMARY_TAIL = "summary+tail"
    TAIL_ONLY = "tail-only"


class SummaryMethod(str, Enum):
    EXTRACTIVE = "extractive"
    LLM = "llm"


@dataclass(frozen=True)
class SummaryBlock:
    """
    A derived, bounded compaction summary produced by the summarizer.
    """

    conversation_id: str
    up_to_seq: int
    version: int
    method: str
    content: str
    created_at: float
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    model: Optional[str] = None
    summary_id: Optional[int] = None

    def to_dict(self) -> dict:
        return {
            "summary_id": self.summary_id,
            "conversation_id": self.conversation_id,
            "up_to_seq": self.up_to_seq,
            "version": self.version,
            "method": self.method,
            "summary_text": self.content,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "model": self.model,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class CompactionRecord:
    """Audit record of a compaction event."""

    conversation_id: str
    at: float
    reason: str
    method: str
    from_tokens: Optional[int] = None
    to_tokens: Optional[int] = None
    summary_id: Optional[int] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class CompactionResult:
    """
    The outcome of one context compaction: a derived summary block,
    the verbatim tail kept for the next request, and token accounting.
    """

    conversation_id: str
    up_to_seq: int
    reason: str
    method: str
    summary: Optional[SummaryBlock]
    tail: list
    from_tokens: int
    to_tokens: int
    summary_tokens: int
    tail_tokens: int
    created_at: float

    def to_dict(self) -> dict:
        return {
            "conversation_id": self.conversation_id,
            "up_to_seq": self.up_to_seq,
            "reason": self.reason,
            "method": self.method,
            "summary": self.summary.to_dict() if self.summary else None,
            "tail": [dict(turn) for turn in self.tail],
            "from_tokens": self.from_tokens,
            "to_tokens": self.to_tokens,
            "summary_tokens": self.summary_tokens,
            "tail_tokens": self.tail_tokens,
            "created_at": self.created_at,
        }


__all__ = [
    "MODEL_VERSION",
    "SUMMARY_VERSION",
    "ConversationStatus",
    "TurnOutcome",
    "CompactionReason",
    "CompactionMethod",
    "SummaryMethod",
    "SummaryBlock",
    "CompactionRecord",
    "CompactionResult",
]
