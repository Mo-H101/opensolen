"""
Fast, deterministic auto-adaptive mode router for OpenSolen.

Classifies the user's message (plus lightweight recent-turn context and
attachment presence) into one of:
- `coding`
- `tutor`
- `research`
- `general`

Runs locally with zero extra LLM latency so OpenSolen adapts seamlessly while
keeping `core_voice.md` constant across FreeLLMAPI model rotations.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from app.core.config import settings

VALID_MODES = ("general", "coding", "research", "tutor")
ROUTABLE_MODES = ("general", "coding", "research", "tutor", "agent")

# High-signal coding patterns
_CODE_FENCE_RE = re.compile(r"```")
_STACK_TRACE_RE = re.compile(
    r"(traceback \(most recent call last\)|syntaxerror|typeerror|referenceerror|"
    r"attributeerror|keyerror|valueerror|importerror|modulenotfounderror|"
    r"nullpointerexception|segmentation fault|exit code \d+|enoent|econnrefused|"
    r"cors error|http 4\d\d|http 5\d\d|stack trace)",
    re.IGNORECASE,
)
_FILE_EXT_RE = re.compile(
    r"\b[\w\-/\\]+\.(?:py|ts|tsx|js|jsx|sql|rs|go|java|kt|cpp|c|h|cs|rb|php|css|scss|html|json|ya?ml|toml|ps1|sh|dockerfile)\b",
    re.IGNORECASE,
)
_CODE_SYNTAX_RE = re.compile(
    r"(\bdef\s+\w+\s*\(|\bclass\s+\w+|\basync\s+def\b|\bimport\s+[\w.]+|"
    r"\bfrom\s+[\w.]+\s+import\b|\bconst\s+\w+\s*=|\bfunction\s+\w+\s*\(|"
    r"\bselect\s+.+\s+from\b|\bcreate\s+table\b|\balter\s+table\b|=>|::|\$\{)",
    re.IGNORECASE,
)
_CODING_KEYWORDS_RE = re.compile(
    r"\b(debug|debugging|refactor|refactoring|bug|fix this code|write a script|"
    r"write a function|implement|fastapi|pydantic|sqlite|postgres|postgresql|"
    r"chromadb|react|typescript|javascript|python|pytest|unittest|regex|regexp|"
    r"docker|dockerfile|kubernetes|git|commit|rebase|merge conflict|endpoint|"
    r"api route|rest api|graphql|webhook|migration|schema|sql query|css|tailwind|"
    r"vite|webpack|npm|pip|venv|powershell|bash|cli|compile|compiler|linter|"
    r"typecheck|tsc|async|await|deadlock|race condition|memory leak|algorithm|"
    r"data structure|big-o|json schema|curl|oauth|jwt)\b",
    re.IGNORECASE,
)

# Tutor / learning patterns
_TUTOR_STRONG_RE = re.compile(
    r"\b(explain like i'?m \d+|eli5|teach me|quiz me|test me on|walk me through|"
    r"help me understand|tutor me|coach me|study guide|flashcards?|"
    r"practice problems?|homework|step[- ]by[- ]step explanation|"
    r"intuition behind|for a beginner|i'?m new to|from scratch|analogy for)\b",
    re.IGNORECASE,
)
_TUTOR_MEDIUM_RE = re.compile(
    r"\b(how does .+ work|why does .+ happen|what is the intuition|"
    r"break down .+ for me|can you explain|explain the concept|concept of|"
    r"difference between .+ in simple terms|mental model)\b",
    re.IGNORECASE,
)

# Research / analysis / comparison patterns
_RESEARCH_STRONG_RE = re.compile(
    r"\b(compare|comparison|versus|pros and cons|trade-?offs?|deep dive|"
    r"literature review|synthesize|synthesis|market analysis|competitive analysis|"
    r"architecture decision|benchmark|evaluate options|decision matrix|"
    r"state of the art|comprehensive analysis|research report|survey of|"
    r"second-order effects|risk analysis)\b",
    re.IGNORECASE,
)
_RESEARCH_MEDIUM_RE = re.compile(
    r"(\bvs\.?\b|\banalyze\b|\banalysis\b|\bweigh the\b|\bwhich is better\b|"
    r"\bshould i choose\b|\bshould we use\b|\bstrategic\b|\bevidence\b|"
    r"\bmulti-source\b|\bsummarize these documents\b|\bcross-reference\b)",
    re.IGNORECASE,
)


def _score_text(text: str, has_attachments: bool = False) -> tuple[dict[str, int], dict[str, list[str]]]:
    scores = {"coding": 0, "tutor": 0, "research": 0}
    reasons: dict[str, list[str]] = {"coding": [], "tutor": [], "research": []}

    if not text or not text.strip():
        return scores, reasons

    # Coding signals
    if _CODE_FENCE_RE.search(text):
        scores["coding"] += 4
        reasons["coding"].append("code block")
    if _STACK_TRACE_RE.search(text):
        scores["coding"] += 4
        reasons["coding"].append("error/stack trace")
    if _CODE_SYNTAX_RE.search(text):
        scores["coding"] += 3
        reasons["coding"].append("code syntax")
    if _FILE_EXT_RE.search(text):
        scores["coding"] += 2
        reasons["coding"].append("source file reference")
    coding_hits = _CODING_KEYWORDS_RE.findall(text)
    if coding_hits:
        unique_hits = len({h.lower() for h in coding_hits})
        scores["coding"] += min(4, unique_hits * 2)
        reasons["coding"].append("software/dev terminology")

    # Tutor signals
    tutor_strong = _TUTOR_STRONG_RE.findall(text)
    if tutor_strong:
        scores["tutor"] += 4 + min(2, len(tutor_strong) - 1)
        reasons["tutor"].append("explicit learning/teaching request")
    if _TUTOR_MEDIUM_RE.search(text):
        scores["tutor"] += 3
        reasons["tutor"].append("conceptual explanation request")

    # Research signals
    research_strong = _RESEARCH_STRONG_RE.findall(text)
    if research_strong:
        scores["research"] += 4 + min(2, len(research_strong) - 1)
        reasons["research"].append("comparison/trade-off/analysis request")
    research_medium = _RESEARCH_MEDIUM_RE.findall(text)
    if research_medium:
        scores["research"] += min(3, len(research_medium) * 2)
        reasons["research"].append("evaluative/analytical phrasing")
    if has_attachments and (scores["research"] > 0 or re.search(r"\b(summar|analy|compar|extract|review|synthes)\w*", text, re.IGNORECASE)):
        scores["research"] += 2
        reasons["research"].append("document synthesis")

    return scores, reasons


def route_mode(
    message: str,
    recent_messages: Optional[list[dict[str, Any]]] = None,
    has_attachments: bool = False,
) -> dict[str, str]:
    """
    Classify the user's message into `coding`, `tutor`, `research`, or `general`.
    Returns `{"mode": <mode>, "reason": <short human-readable reason>}`.
    """
    text = (message or "").strip()
    scores, reasons = _score_text(text, has_attachments=has_attachments)

    best_mode = max(scores, key=lambda k: scores[k])
    best_score = scores[best_mode]

    # If latest message is a short follow-up with weak signal, peek at previous user turn
    if best_score < 2 and len(text.split()) <= 10 and recent_messages:
        for msg in reversed(recent_messages):
            if msg.get("role") == "user" and msg.get("content"):
                prev_scores, prev_reasons = _score_text(str(msg["content"]), has_attachments=has_attachments)
                prev_best = max(prev_scores, key=lambda k: prev_scores[k])
                if prev_scores[prev_best] >= 3:
                    return {
                        "mode": prev_best,
                        "reason": f"continued from recent turn ({', '.join(prev_reasons[prev_best][:2])})",
                    }
                break

    if best_score < 2:
        return {"mode": "general", "reason": "general assistance"}

    # Deterministic tie-breaking: tutor > coding > research when tied
    # (e.g. "explain like I'm 5 how Python async/await works" -> tutor if tied)
    top_modes = [m for m, s in scores.items() if s == best_score]
    if len(top_modes) > 1:
        for preferred in ("tutor", "coding", "research"):
            if preferred in top_modes:
                best_mode = preferred
                break

    reason_text = ", ".join(reasons[best_mode][:2]) or f"{best_mode} signals"
    return {"mode": best_mode, "reason": reason_text}


def parse_model_list(raw: str | None) -> list[str]:
    """Parse a comma-separated list of model IDs into a deduplicated ordered list."""
    if not raw:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for part in str(raw).split(","):
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _raw_route_for_tier(tier: str) -> str:
    mapping = {
        "general": settings.model_route_general,
        "coding": settings.model_route_coding,
        "research": settings.model_route_research,
        "tutor": settings.model_route_tutor,
        "agent": settings.model_route_agent,
        "heavy": settings.model_route_heavy,
        "vision": settings.model_route_vision,
        "vision_heavy": settings.model_route_vision_heavy,
    }
    return mapping.get(tier, settings.model_route_general)


def resolve_model_for_mode(
    mode: str,
    *,
    explicit_model: Optional[str] = None,
    profile_model: Optional[str] = None,
    agent_mode: bool = False,
    escalate: bool = False,
    has_images: bool = False,
    available_models: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Resolve the primary FreeLLMAPI model and ordered fallback candidate list
    for a given mode, respecting manual user overrides, Heavy/Escalate mode,
    and multimodal vision payloads.

    Precedence:
    1. Explicit manual user model (when non-empty and not "auto"): honored first,
       with standard FreeLLMAPI pool fallback (`settings.default_model`) appended
       for resilience if the pinned model fails.
    2. If `settings.model_routing_enabled` is False: use `profile_model` or
       `settings.default_model`.
    3. Multimodal Vision (`has_images=True`):
       - When `escalate=True`: use `MODEL_ROUTE_VISION_HEAVY` -> `MODEL_ROUTE_VISION` -> `auto`
         (never falling through text-only heavy candidates).
       - When `escalate=False`: use `MODEL_ROUTE_VISION` -> `auto`.
    4. Heavy / Escalate (`escalate=True`, text-only): use `MODEL_ROUTE_HEAVY`.
    5. Agent Mode (`agent_mode=True` or `mode == "agent"`): use `MODEL_ROUTE_AGENT`.
    6. Mode-specific list (`general`, `coding`, `research`, `tutor`).

    When `available_models` is supplied (non-empty), preferred models are filtered
    against available FreeLLMAPI models, always keeping `settings.default_model`
    ("auto") as the guaranteed fallback.
    """
    fallback_pool = (settings.default_model or "auto").strip() or "auto"
    manual = (explicit_model or "").strip()

    if manual and manual.lower() != "auto":
        candidates = [manual]
        if fallback_pool not in candidates:
            candidates.append(fallback_pool)
        return {
            "model": candidates[0],
            "candidates": candidates,
            "tier": "manual",
            "escalated": bool(escalate),
        }

    if not settings.model_routing_enabled:
        base = (profile_model or fallback_pool).strip() or fallback_pool
        candidates = [base]
        if fallback_pool not in candidates:
            candidates.append(fallback_pool)
        return {
            "model": candidates[0],
            "candidates": candidates,
            "tier": "default",
            "escalated": bool(escalate),
        }

    normalized_mode = (mode or "general").strip().lower()
    if has_images and escalate:
        tier = "vision_heavy"
        merged = [
            m
            for m in (
                parse_model_list(_raw_route_for_tier("vision_heavy"))
                + parse_model_list(_raw_route_for_tier("vision"))
            )
            if m.lower() != fallback_pool.lower()
        ]
        configured = list(dict.fromkeys(merged)) + [fallback_pool]
    elif has_images:
        tier = "vision"
        configured = parse_model_list(_raw_route_for_tier("vision"))
    elif escalate:
        tier = "heavy"
        configured = parse_model_list(_raw_route_for_tier("heavy"))
    elif agent_mode or normalized_mode == "agent":
        tier = "agent"
        configured = parse_model_list(_raw_route_for_tier("agent"))
    elif normalized_mode in VALID_MODES:
        tier = normalized_mode
        configured = parse_model_list(_raw_route_for_tier(tier))
    else:
        tier = "general"
        configured = parse_model_list(_raw_route_for_tier("general"))

    effective_available = available_models
    if effective_available is None:
        from app.services.llm.freellmapi_client import freellmapi_client

        cached = freellmapi_client.get_cached_model_ids()
        if cached:
            effective_available = cached

    if effective_available:
        avail_set = {m.strip() for m in effective_available if str(m).strip()}
        filtered = [
            m for m in configured if m.lower() == "auto" or m in avail_set
        ]
        candidates = list(dict.fromkeys(filtered))
    else:
        candidates = list(dict.fromkeys(configured))

    if fallback_pool not in candidates:
        candidates.append(fallback_pool)

    return {
        "model": candidates[0],
        "candidates": candidates,
        "tier": tier,
        "escalated": bool(escalate),
    }


QUICK_MODEL_PREFERENCES: tuple[str, ...] = (
    "groq/llama-3.1-8b-instant",
    "gemini/gemini-2.0-flash-lite",
    "google/gemini-2.5-flash-lite",
    "gemini/gemini-2.0-flash",
    "gemini/gemini-2.5-flash",
    "google/gemini-2.5-flash",
    "groq/llama-3.3-70b-versatile",
    "cerebras/llama3.1-8b",
    "openrouter/google/gemini-2.0-flash-exp:free",
    "deepseek/deepseek-chat",
    "gpt-4o-mini",
    "llama3.2:3b",
    "qwen2.5:3b",
    "phi3:mini",
)

_LIGHTWEIGHT_MODEL_MARKERS: tuple[str, ...] = (
    "8b",
    "3b",
    "7b",
    "mini",
    "flash-lite",
    "flash",
    "instant",
    "haiku",
    "nano",
    "small",
)

_REASONING_MODEL_MARKERS: tuple[str, ...] = (
    "gpt-oss",
    "deepseek-r1",
    "/r1",
    "-r1",
    "qwq",
    "/o1",
    "/o3",
    "/o4",
    "thinking",
    "reasoner",
)


def is_reasoning_model(model_id: str | None) -> bool:
    """Return True if a model ID looks like a reasoning/CoT-heavy model."""
    low = (model_id or "").strip().lower()
    if not low:
        return False
    return any(marker in low for marker in _REASONING_MODEL_MARKERS)


def resolve_quick_model(
    *,
    available_models: Optional[list[str]] = None,
    explicit_override: Optional[str] = None,
) -> dict[str, Any]:
    """
    Resolve the dedicated lightweight Quick Model role (Milestone 4.1) used for
    automatic chat title generation and memory extraction to conserve primary quotas.

    Precedence:
    1. Explicit override argument or `settings.quick_model` (when non-empty and not "auto").
    2. Fastest preferred non-reasoning lightweight model present in `available_models` (or live catalog cache).
    3. Any available non-reasoning model matching lightweight markers (`8b`, `mini`, `flash-lite`, `instant`, etc.).
    4. Any available non-reasoning model before falling back to `settings.default_model` ("auto").
    """
    fallback = (settings.default_model or "auto").strip() or "auto"

    override = (explicit_override or getattr(settings, "quick_model", "") or "").strip()
    if override and override.lower() != "auto":
        return {
            "model": override,
            "source": "override",
            "candidates": [override, fallback] if override != fallback else [override],
        }

    effective_available = available_models
    if effective_available is None:
        from app.services.llm.freellmapi_client import freellmapi_client

        cached = freellmapi_client.get_cached_model_ids()
        if cached:
            effective_available = cached

    if effective_available:
        from app.services.llm.freellmapi_client import filter_configured_candidates

        cleaned = [
            m
            for m in filter_configured_candidates(
                [str(x).strip() for x in effective_available if str(x).strip()],
                max_concrete=20,
                include_auto_fallback=False,
            )
            if m.lower() != "auto"
        ]
        avail_set = set(cleaned)

        preferred_matches = [
            m for m in QUICK_MODEL_PREFERENCES if m in avail_set and not is_reasoning_model(m)
        ]
        if preferred_matches:
            candidates = list(dict.fromkeys([*preferred_matches, fallback]))
            return {
                "model": candidates[0],
                "source": "auto_detected",
                "candidates": candidates,
            }

        marker_matches = [
            m
            for m in cleaned
            if not is_reasoning_model(m)
            and any(marker in m.lower() for marker in _LIGHTWEIGHT_MODEL_MARKERS)
        ]
        if marker_matches:
            candidates = list(dict.fromkeys([*marker_matches, fallback]))
            return {
                "model": candidates[0],
                "source": "auto_detected",
                "candidates": candidates,
            }

        non_reasoning = [m for m in cleaned if not is_reasoning_model(m)]
        if non_reasoning:
            candidates = list(dict.fromkeys([*non_reasoning, fallback]))
            return {
                "model": candidates[0],
                "source": "auto_detected",
                "candidates": candidates,
            }

    return {
        "model": fallback,
        "source": "fallback",
        "candidates": [fallback],
    }
