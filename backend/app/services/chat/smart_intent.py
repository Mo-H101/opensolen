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
    r"(?:https?://\S+|\b(?:search\s+(?:the\s+web|online|for\b|google|(?:a\s+few|some|multiple|several)\s+(?:websites?|sites?|sources?))|"
    r"do\s+a\s+(?:web\s+)?search(?:\s+on\s+(?:a\s+few|some|multiple|several)\s+(?:websites?|sites?)|\s+online|\s+for\b)?|"
    r"try\s+(?:a\s+)?web\s+search|"
    r"look\s+(?:it|that|this)\s+up(?:\s+online)?|"
    r"look\s+up(?:\s+online)?|check\s+online|find\s+online|google\s+(?:for\s+)?|"
    r"browse\s+the\s+web|web\s+search)\b)",
    re.IGNORECASE,
)

# Live / real-time / freshness signals
_LIVE_FRESHNESS_RE = re.compile(
    r"\b(?:weather\s+(?:in|for|today|tomorrow|forecast|right\s+now|report|update|outlook|conditions?|and\b)|"
    r"weather\s*\+|"
    r"(?:give\s+me|what'?s|what\s+is|how'?s|how\s+is|check|get|show|tell\s+me)\s+(?:the\s+)?(?:[a-zA-Z0-9.\-']+\s+){0,4}weather\b|"
    r"(?:nyc|new\s+york(?:\s+city)?|la|los\s+angeles|sf|san\s+francisco|london|tokyo|paris|berlin|chicago|seattle|boston|miami|austin|toronto|tehran)\s+(?:current\s+|live\s+|today'?s\s+)?weather\b|"
    r"\d+\s*-?\s*day\s+(?:weather\s+)?forecast|"
    r"(?:current|today'?s|tomorrow'?s|live|local|weekly|weekend|hourly)\s+(?:weather|forecast)|"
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

_BROWSER_DOMAIN_TOKEN = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:com|org|net|io|dev|ai|co|edu|gov|app|gg|tv|me|us|uk|de|fr|ca|au|jp|in|info|biz|shop|store|news|xyz)"

_BROWSER_KNOWN_SITES = (
    r"(?:amazon|youtube|github|reddit|google|twitter|wikipedia|ebay|linkedin|gmail|"
    r"netflix|spotify|twitch|stackoverflow|hacker\s+news|walmart|target|best\s+buy|"
    r"etsy|craigslist|instagram|facebook|tiktok|pinterest|yelp|airbnb|expedia|booking|"
    r"duckduckgo|bing|yahoo|cnn|bbc|nytimes|espn)"
)

_BROWSER_NAV_VERB_RE = re.compile(
    rf"\b(?:open|go\s+to|visit|browse\s+to|navigate\s+to|load|launch|head\s+to|pull\s+up)\s+"
    rf"(?:https?://\S+|{_BROWSER_DOMAIN_TOKEN}(?:/\S*)?|(?:the\s+)?(?:{_BROWSER_KNOWN_SITES}|website|webpage|url|site|browser)\b)",
    re.IGNORECASE,
)

_BROWSER_SITE_INTERACTION_RE = re.compile(
    rf"\b(?:search\s+(?:on\s+)?(?:{_BROWSER_DOMAIN_TOKEN}|{_BROWSER_KNOWN_SITES})\s+for\b|"
    rf"(?:log\s*in|sign\s*in)\s+(?:to\s+)?(?:https?://\S+|{_BROWSER_DOMAIN_TOKEN}|{_BROWSER_KNOWN_SITES}|the\s+(?:site|page|website))\b|"
    rf"(?:click|tap)\s+(?:on\s+)?(?:the\s+)?[^\n]{{1,60}}\b(?:on\s+(?:{_BROWSER_DOMAIN_TOKEN}|{_BROWSER_KNOWN_SITES}|the\s+page)|button|link|tab|menu)\b|"
    rf"fill\s+(?:out|in)\s+(?:the\s+)?(?:form|field|input|checkout|login|search)|"
    rf"type\s+[^\n]{{1,80}}\binto\s+(?:the\s+)?(?:search|box|field|input|bar|form)|"
    rf"(?:take\s+a\s+|capture\s+a\s+)?screenshot|playwright|headless\s+browser)",
    re.IGNORECASE,
)

_BROWSER_OPEN_PAGE_REF_RE = re.compile(
    r"\b(?:click\s+(?:on\s+)?|scroll\s+(?:down|up|to\s+)|fill\s+(?:out|in)\b|"
    r"type\s+.+\binto\b|press\s+(?:enter|tab|escape)|"
    r"(?:check|read|inspect|summarize|what'?s\s+on|look\s+at)\s+(?:the\s+|this\s+)?(?:page|screen|tab|site|browser|webpage)|"
    r"on\s+(?:the|this)\s+(?:current\s+)?(?:page|site|tab|browser)|"
    r"go\s+(?:back|forward)|reload\s+(?:the\s+)?page|refresh\s+(?:the\s+)?page)",
    re.IGNORECASE,
)

_BROWSER_INTENT_RE = re.compile(
    r"(?:https?://\S+|\b(?:open\s+(?:the\s+)?(?:website|webpage|page|url|site|browser)|"
    r"visit\s+(?:the\s+)?(?:website|url|site|page)|"
    r"(?:take\s+a\s+|capture\s+a\s+)?screenshot|playwright|headless\s+browser|"
    r"click\s+(?:on\s+)?the\s+button\s+on)\b)",
    re.IGNORECASE,
)

_NEGATIVE_PLAYWRIGHT_RE = re.compile(
    r"\b(?:doesn'?t|does\s+not|don'?t|do\s+not|no|without|skip)\s+(?:really\s+)?(?:need|use|want|require)\s+playwright\b",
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

# Meta-search follow-ups that do not name a concrete topic on their own
_META_SEARCH_FOLLOWUP_RE = re.compile(
    r"\b(?:try\s+(?:a\s+)?web\s+search|do\s+a\s+(?:web\s+)?search(?:\s+on\s+(?:a\s+few|some|multiple|several)\s+(?:websites?|sites?))?|"
    r"search\s+(?:a\s+few|some|multiple|several)\s+(?:websites?|sites?|sources?)|"
    r"search\s+(?:online|the\s+web)(?:\s+for\s+(?:it|that|this))?|"
    r"look\s+(?:it|that|this)\s+up)\b",
    re.IGNORECASE,
)

_META_STOPWORDS: frozenset[str] = frozenset(
    {
        "try", "a", "an", "the", "web", "search", "do", "on", "few", "some", "multiple",
        "several", "website", "websites", "site", "sites", "source", "sources", "and",
        "return", "with", "results", "result", "it", "that", "this", "doesnt", "doesn't",
        "does", "not", "really", "need", "playwright", "but", "if", "you", "think", "thats",
        "that's", "best", "then", "go", "online", "look", "up", "please", "can", "could",
        "just", "use", "for", "me", "about", "topic", "to", "of", "in", "is", "are",
        "write", "essay", "article", "report", "explain", "tell", "give",
    }
)


# Short retry/typo follow-ups that MUST resolve back to the prior substantive user question
_RETRY_FOLLOWUP_RE = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"try\s+aga(?:in)?|"
    r"retry(?:\s+(?:that|it|this|the\s+search|searching|please))?|"
    r"again|"
    r"redo(?:\s+(?:that|it|this))?|"
    r"do\s+(?:it|that|this)\s+again|"
    r"search\s+again|"
    r"run\s+(?:it|that|this)\s+again|"
    r"one\s+more\s+time"
    r")[\s!?.~,]*$",
    re.IGNORECASE,
)

# Short contextual follow-ups that inherit live/weather search intent from the preceding turn
_CONTEXTUAL_FOLLOWUP_RE = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"tell\s+me\s+more(?:\s+about\s+(?:it|that|this))?|"
    r"(?:give\s+me\s+|show\s+me\s+|can\s+you\s+give\s+)?more\s+(?:details?|info|information|specifics)(?:\s+(?:about|on)\s+(?:it|that|this))?|"
    r"elaborate(?:\s+on\s+(?:it|that|this))?|"
    r"expand\s+on\s+(?:it|that|this)|"
    r"details?\s+please|"
    r"any\s+(?:more\s+)?(?:details?|updates?|forecast)|"
    r"(?:what|how)\s+about\s+(?:tomorrow|tonight|this\s+week|this\s+weekend|the\s+next\s+\d+\s+days|the\s+rest\s+of\s+the\s+week)"
    r")[\s!?.]*$",
    re.IGNORECASE,
)

_LIVE_ASSISTANT_HINT_RE = re.compile(
    r"(?:open-meteo\.com|live\s+weather|current\s+weather\s+in|\b\d+(?:\.\d+)?\s*°\s*[FC]\b|<\s*(?:web_search|search)\b)",
    re.IGNORECASE,
)


def is_retry_followup(prompt: str) -> bool:
    """Return True when the user wrote a short retry/redo prompt like 'try again' or 'try aga'."""
    return bool(_RETRY_FOLLOWUP_RE.match((prompt or "").strip()))


def _recent_turn_was_live_web(recent_messages: list[dict[str, Any]] | None) -> bool:
    if not recent_messages:
        return False
    checked_user = 0
    checked_assistant = 0
    for msg in reversed(recent_messages):
        role = str(msg.get("role") or "").lower()
        txt = _extract_text(msg.get("content")).strip()
        if role == "user":
            if not txt or _RETRY_FOLLOWUP_RE.match(txt):
                continue
            checked_user += 1
            if _EXPLICIT_WEB_SEARCH_RE.search(txt) or _LIVE_FRESHNESS_RE.search(txt):
                return True
            if checked_user >= 2:
                break
        elif role == "assistant":
            checked_assistant += 1
            meta = msg.get("metadata") if isinstance(msg.get("metadata"), dict) else {}
            if meta.get("web_sources") or meta.get("sources"):
                return True
            if txt and _LIVE_ASSISTANT_HINT_RE.search(txt):
                return True
            if checked_assistant >= 2 and checked_user >= 1:
                break
    return False


def needs_auto_web_search(
    prompt: str,
    recent_messages: list[dict[str, Any]] | None = None,
) -> bool:
    """
    Fast, deterministic heuristic deciding whether a default-mode prompt needs
    automatic web search for live/current information (including short contextual
    or retry follow-ups immediately after a weather or live-web turn).
    """
    text = (prompt or "").strip()
    if not text or len(text) < 4:
        return False

    if _CASUAL_GREETING_RE.match(text):
        return False

    # Short retry/typo follow-ups ("try again", "try aga", "retry", "redo") inherit live search intent
    if _RETRY_FOLLOWUP_RE.match(text):
        return _recent_turn_was_live_web(recent_messages)

    # Explicit search/URL requests always qualify
    if _EXPLICIT_WEB_SEARCH_RE.search(text):
        return True

    # Live/freshness signals qualify unless the prompt is clearly pure local coding/math
    if _LIVE_FRESHNESS_RE.search(text):
        return True

    if _PURE_CODING_OR_MATH_RE.search(text):
        return False

    # Short contextual follow-ups (e.g. "tell me more about it", "more details")
    # immediately after a weather or live-web turn inherit live search intent.
    if _CONTEXTUAL_FOLLOWUP_RE.match(text) and _recent_turn_was_live_web(recent_messages):
        return True

    return False


_INJECTED_CONTEXT_BLOCK_RE = re.compile(
    r"<(?:user_memory_context|live_browser_context)[^>]*>[\s\S]*?</(?:user_memory_context|live_browser_context)>",
    re.IGNORECASE,
)


def _strip_injected_context_blocks(text: str) -> str:
    if not text:
        return ""
    return _INJECTED_CONTEXT_BLOCK_RE.sub("", text).strip()


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return _strip_injected_context_blocks(content)
    if isinstance(content, list):
        joined = " ".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
        return _strip_injected_context_blocks(joined)
    return ""


def _extract_substantive_keywords(text: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-']{1,32}", text or "")
    out: list[str] = []
    seen: set[str] = set()
    for w in words:
        low = w.lower().strip("'")
        if len(low) < 2 or low in _META_STOPWORDS or low in seen:
            continue
        seen.add(low)
        out.append(w.strip("'"))
    return out


def build_contextual_search_query(
    prompt: str,
    recent_messages: list[dict[str, Any]] | None = None,
) -> str:
    """
    Build a clean, topic-focused web search query.
    When the user writes a retry/typo follow-up ("try again", "try aga", "retry"),
    a meta-follow-up ("try a web search it doesn't really need playwright"), or a
    short contextual follow-up ("tell me more about it" / "more details"),
    automatically derive the actual subject from preceding turns.
    """
    raw = " ".join((prompt or "").split()).strip()
    if not raw:
        return ""

    is_retry = bool(_RETRY_FOLLOWUP_RE.match(raw))
    is_contextual_followup = bool(_CONTEXTUAL_FOLLOWUP_RE.match(raw)) or is_retry
    is_meta_followup = bool(_META_SEARCH_FOLLOWUP_RE.search(raw)) or is_contextual_followup
    own_keywords = _extract_substantive_keywords(raw)

    # If the user already specified a concrete multi-word topic (not just meta/contextual/retry follow-up words),
    # clean conversational prefixes/contractions and return it.
    if not is_meta_followup or (not is_contextual_followup and len(own_keywords) >= 2):
        cleaned = re.sub(
            r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
            r"(?:try\s+(?:a\s+)?web\s+search(?:\s+for|\s+about)?|"
            r"do\s+a\s+(?:web\s+)?search(?:\s+on\s+(?:a\s+few|some)\s+websites?)?(?:\s+for|\s+about)?|"
            r"search\s+(?:the\s+web|online)(?:\s+for|\s+about)?|"
            r"look\s+up)\s+",
            "",
            raw,
            flags=re.IGNORECASE,
        ).strip(" ?!.,;:")
        return (cleaned or raw)[:200]

    # Meta, retry, or contextual follow-up without an explicit topic -> prefer the most recent
    # substantive user message first, preserving weather/live phrasing intact so
    # Open-Meteo location extraction still matches (e.g. "NYC weather + 3-day forecast").
    if recent_messages:
        for msg in reversed(recent_messages):
            if str(msg.get("role") or "").lower() != "user":
                continue
            txt = " ".join(_extract_text(msg.get("content")).split()).strip()
            if not txt:
                continue
            if _RETRY_FOLLOWUP_RE.match(txt) or _CONTEXTUAL_FOLLOWUP_RE.match(txt):
                continue
            if _META_SEARCH_FOLLOWUP_RE.search(txt) and len(_extract_substantive_keywords(txt)) < 2:
                continue
            if _LIVE_FRESHNESS_RE.search(txt):
                return txt.strip(" ?!.,;:")[:200]
            kws = _extract_substantive_keywords(txt)
            if kws:
                if is_retry:
                    return txt.strip(" ?!.,;:")[:200]
                topic = " ".join(kws[:6])
                return f"{topic} trends 2026" if len(kws) <= 2 else topic[:200]

        for msg in reversed(recent_messages):
            if str(msg.get("role") or "").lower() != "assistant":
                continue
            txt = _extract_text(msg.get("content")).strip()
            if not txt:
                continue
            heading_match = re.search(r"^#{1,3}\s+(.+)$", txt, flags=re.MULTILINE)
            if heading_match:
                heading_kws = _extract_substantive_keywords(heading_match.group(1))
                if heading_kws:
                    return " ".join(heading_kws[:6])[:200]

    return raw[:200]


def needs_live_browser(message: str, browser_open: bool = False) -> bool:
    """
    Fast, deterministic detector for interactive live-browser intent in Chat / Mode: Auto.

    Returns True for direct navigation verbs ("open amazon.com", "go to github.com",
    "visit reddit.com", "open youtube", "load https://...") and page interactions
    ("search on amazon for ...", "click ...", "fill out ...", "type ... into ...",
    "log in to ...", or page-relative commands when `browser_open=True`).

    Returns False for casual greetings, general info queries ("What is the NYC weather?",
    "Who won the game?", "Summarize React 19"), local file intents, or explicit
    negative Playwright hints.
    """
    from app.services.personal_intelligence import is_trivial_smalltalk

    text = _strip_injected_context_blocks(message or "")
    if not text or len(text) < 3:
        return False
    if _CASUAL_GREETING_RE.match(text) or is_trivial_smalltalk(text):
        return False
    if _NEGATIVE_PLAYWRIGHT_RE.search(text):
        return False
    # Do not confuse local workspace file commands ("open my pdf", "open the file") with web browsing
    if _FILESYSTEM_INTENT_RE.search(text) and not re.search(
        rf"(?:https?://\S+|{_BROWSER_DOMAIN_TOKEN}|{_BROWSER_KNOWN_SITES})", text, re.IGNORECASE
    ):
        return False
    if _BROWSER_NAV_VERB_RE.search(text):
        return True
    if _BROWSER_SITE_INTERACTION_RE.search(text):
        return True
    if _BROWSER_INTENT_RE.search(text):
        return True
    if browser_open and _BROWSER_OPEN_PAGE_REF_RE.search(text):
        return True
    return False


def detect_smart_tool_groups(
    messages: list[dict[str, Any]],
    *,
    agent_mode: bool = False,
    browser_open: bool = False,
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

    from app.services.personal_intelligence import is_trivial_smalltalk

    latest_text = recent_user_texts[-1] if recent_user_texts else ""
    if not latest_text or _CASUAL_GREETING_RE.match(latest_text) or is_trivial_smalltalk(latest_text):
        return {
            "filesystem": False,
            "playwright": False,
            "terminal": False,
            "memory": False,
            "web_search": False,
            "any_mcp": False,
        }

    # Check latest user prompt (and up to 2 recent turns for multi-turn continuity)
    window_text = "\n".join(recent_user_texts[-2:])

    if _FILESYSTEM_INTENT_RE.search(window_text):
        groups["filesystem"] = True
        groups["any_mcp"] = True
    if needs_live_browser(latest_text, browser_open=browser_open):
        groups["playwright"] = True
        groups["any_mcp"] = True
    if _TERMINAL_INTENT_RE.search(window_text):
        groups["terminal"] = True
    if _MEMORY_INTENT_RE.search(window_text):
        groups["memory"] = True

    return groups
