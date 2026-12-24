"""
Fast, deterministic, zero-LLM-call intent detectors for OpenSolen default Auto mode:
1. `needs_auto_web_search(prompt)` — detects live/freshness queries (weather, live prices,
   latest news, sports scores, current year events, explicit search requests, or URLs)
   while avoiding false positives on greetings, pure coding, math, or creative writing.
2. `detect_smart_tool_groups(messages, agent_mode=False)` — detects when a prompt
   naturally asks for workspace files, browser actions, terminal execution, or memory
   so only the matching compacted tool group is attached in default Auto mode.
"""

from __future__ import annotations

import re
from typing import Any

# Casual greetings / acknowledgments that should NEVER trigger auto-web-search or tools
_CASUAL_GREETING_RE = re.compile(
    r"^\s*(?:hi|hello|hey|yo|sup|hiya|howdy|good\s+(?:morning|afternoon|evening|night)|"
    r"thanks|thank\s+you|thx|ok|okay|cool|great|awesome|bye|goodbye|see\s+ya|cheers|"
    r"how\s+are\s+you|what'?s\s+up|who\s+are\s+you|help|ping|test)\b[\s!?.~,]*$",
    re.IGNORECASE,
)

# Pure coding / math / creative writing negative guards (unless overridden by strong live/search signal)
_PURE_CODING_OR_MATH_RE = re.compile(
    r"\b(?:write\s+(?:a\s+)?(?:python|javascript|typescript|rust|go|java|c\+\+|sql|bash|shell)?\s*"
    r"(?:function|script|class|program|snippet|algorithm|query|regex)|"
    r"explain\s+(?:recursion|closures?|async|pointers?|big[- ]o|oop|polymorphism|monads?|sorting)|"
    r"fibonacci|factorial|binary\s+search|linked\s+list|bubble\s+sort|quicksort|merge\s+sort|"
    r"refactor\s+this|debug\s+this|fix\s+this\s+(?:code|bug|error)|"
    r"solve\s+for\s+x|derivative\s+of|integral\s+of|write\s+a\s+(?:poem|story|haiku|essay|song))\b",
    re.IGNORECASE,
)

# Strong explicit search / URL signals (always trigger web search)
_EXPLICIT_WEB_SEARCH_RE = re.compile(
    r"(?:https?://\S+|\b(?:search\s+(?:the\s+web|online|for\b|google)|"
    r"look\s+up(?:\s+online)?|check\s+online|find\s+online|google\s+(?:for\s+)?|"
    r"browse\s+the\s+web|web\s+search)\b)",
    re.IGNORECASE,
)

# Live / real-time / freshness signals
_LIVE_FRESHNESS_RE = re.compile(
    r"\b(?:weather\s+(?:in|for|today|tomorrow|forecast|right\s+now)|"
    r"temperature\s+in|forecast\s+(?:in|for)|"
    r"(?:bitcoin|btc|ethereum|eth|solana|sol|crypto|stock|share|gold|oil|usd|eur)\s+(?:price|value|rate)|"
    r"(?:price|stock|market\s+cap|exchange\s+rate)\s+(?:of\s+\w+\s+)?(?:today|right\s+now|now|currently)|"
    r"(?:current|live|today'?s|latest|recent|breaking|newest)\s+"
    r"(?:news|release|releases|version|updates?|price|prices|score|scores|standings|events?|headlines?|weather|status|ceo|president|prime\s+minister)|"
    r"(?:release|version)\s+news|"
    r"what\s+happened\s+(?:today|this\s+week|recently|yesterday)|"
    r"who\s+won\s+(?:the\s+)?(?:game|match|election|championship|super\s+bowl|world\s+cup)|"
    r"(?:right\s+now|as\s+of\s+today|this\s+week'?s\s+news|in\s+202[5-9]|202[5-9]\s+(?:release|news|events?|election|update)))\b",
    re.IGNORECASE,
)

# Smart tool group patterns (used in default Auto mode without manual Agent toggle)
_FILESYSTEM_INTENT_RE = re.compile(
    r"\b(?:(?:create|read|write|edit|delete|remove|move|rename|list|open|save|inspect|check)\s+"
    r"(?:a\s+|the\s+|my\s+)?(?:file|files|folder|folders|directory|directories|workspace|csv|json|txt|md|pdf)|"
    r"(?:in|from|to)\s+(?:my\s+|the\s+)?workspace|"
    r"list\s+(?:the\s+)?(?:directory|folder|files))\b",
    re.IGNORECASE,
)

_BROWSER_INTENT_RE = re.compile(
    r"(?:https?://\S+|\b(?:open\s+(?:the\s+)?(?:website|webpage|page|url|site|browser)|"
    r"visit\s+(?:the\s+)?(?:website|url|site|page)|"
    r"(?:take\s+a\s+|capture\s+a\s+)?screenshot|playwright|headless\s+browser|"
    r"click\s+(?:on\s+)?the\s+button\s+on)\b)",
    re.IGNORECASE,
)

_TERMINAL_INTENT_RE = re.compile(
    r"\b(?:run\s+(?:a\s+|the\s+|this\s+)?(?:python|node|npm|pip|pytest|bash|powershell|shell|script|command|test|tests|build)|"
    r"execute\s+(?:a\s+|the\s+|this\s+)?(?:script|command|code|python|shell)|"
    r"in\s+(?:the\s+)?(?:terminal|shell|cli|console)|"
    r"run\s+`[^`]+`)\b",
    re.IGNORECASE,
)

_MEMORY_INTENT_RE = re.compile(
    r"\b(?:remember\s+(?:that|this|my)|save\s+(?:this\s+)?to\s+(?:my\s+)?memory|"
    r"what\s+do\s+you\s+remember|do\s+you\s+remember|recall\s+(?:my|what)|"
    r"in\s+my\s+memory|forget\s+(?:that|my)|my\s+saved\s+(?:notes?|preferences?|memory))\b",
    re.IGNORECASE,
)


def needs_auto_web_search(prompt: str) -> bool:
    """
    Fast, deterministic heuristic deciding whether a default-mode prompt needs
    automatic web search for live/current information.
    """
    text = (prompt or "").strip()
    if not text or len(text) < 4:
        return False

    if _CASUAL_GREETING_RE.match(text):
        return False

    # Explicit search/URL requests always qualify
    if _EXPLICIT_WEB_SEARCH_RE.search(text):
        return True

    # Live/freshness signals qualify unless the prompt is clearly pure local coding/math
    if _LIVE_FRESHNESS_RE.search(text):
        return True

    if _PURE_CODING_OR_MATH_RE.search(text):
        return False

    return False


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


def detect_smart_tool_groups(
    messages: list[dict[str, Any]],
    *,
    agent_mode: bool = False,
) -> dict[str, bool]:
    """
    Determine which tool groups should be attached for the current turn.
    In Agent Mode, all groups are enabled. In default Auto mode, only groups
    matching the user's natural intent (or already used earlier in the thread)
    are attached, keeping casual chat at 0 tool overhead.
    """
    if agent_mode:
        return {
            "filesystem": True,
            "playwright": True,
            "terminal": True,
            "memory": True,
            "web_search": True,
            "any_mcp": True,
        }

    groups = {
        "filesystem": False,
        "playwright": False,
        "terminal": False,
        "memory": False,
        "web_search": False,
        "any_mcp": False,
    }

    recent_user_texts: list[str] = []
    for msg in messages:
        role = str(msg.get("role") or "").lower()
        if role == "tool":
            tname = str(msg.get("name") or "").lower()
            if "run_command" in tname or tname.startswith("terminal__"):
                groups["terminal"] = True
            elif "memory" in tname or tname.endswith("_note"):
                groups["memory"] = True
            elif tname.startswith("filesystem__"):
                groups["filesystem"] = True
                groups["any_mcp"] = True
            elif tname.startswith("playwright__"):
                groups["playwright"] = True
                groups["any_mcp"] = True
            elif "__" in tname:
                groups["any_mcp"] = True
        elif role == "user":
            txt = _extract_text(msg.get("content")).strip()
            if txt:
                recent_user_texts.append(txt)

    latest_text = recent_user_texts[-1] if recent_user_texts else ""
    if not latest_text or _CASUAL_GREETING_RE.match(latest_text):
        return groups

    # Check latest user prompt (and up to 2 recent turns for multi-turn continuity)
    window_text = "\n".join(recent_user_texts[-2:])

    if _FILESYSTEM_INTENT_RE.search(window_text):
        groups["filesystem"] = True
        groups["any_mcp"] = True
    if _BROWSER_INTENT_RE.search(window_text):
        groups["playwright"] = True
        groups["any_mcp"] = True
    if _TERMINAL_INTENT_RE.search(window_text):
        groups["terminal"] = True
    if _MEMORY_INTENT_RE.search(window_text):
        groups["memory"] = True

    return groups
