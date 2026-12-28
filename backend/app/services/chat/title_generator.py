from pathlib import Path
import re
from typing import Optional

from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mode_router import resolve_quick_model

_THINK_BLOCK_RE = re.compile(
    r"<(?:think|thinking)>[\s\S]*?</(?:think|thinking)>",
    re.IGNORECASE,
)
_UNCLOSED_THINK_RE = re.compile(
    r"<(?:think|thinking)>[\s\S]*$",
    re.IGNORECASE,
)
_REASONING_PREFIX_RE = re.compile(
    r"^(?:title|conversation\s+title|thinking\s+process|thinking|reasoning\s+process|"
    r"reasoning|thought\s+process|thought|analysis|chain\s+of\s+thought|internal\s+monologue)\s*[:\-]\s*",
    re.IGNORECASE,
)
_REASONING_ONLY_RE = re.compile(
    r"^(?:thinking\s+process|thinking|reasoning\s+process|reasoning|thought\s+process|thought|analysis|"
    r"let'?s\b|let\s+us\b|let\s+me\b|first,\s+let'?s|step\s+1|okay[,!.\s]|ok[,!.\s]|"
    r"wait[,!.\s]|hmm+[,!.\s]|sure[,!.\s]|certainly[,!.\s]|"
    r"here\s+is\b|here'?s\b|i\s+need\s+to\b|i\s+should\b|i\s+will\b|"
    r"we\s+have\s+a\s+conflict\b|we\s+need\s+to\b|we\s+should\b|they\s+didn'?t\b|"
    r"the\s+user\s+(?:says|said|wants|is\s+asking|is\s+saying|asked|greeted|just|didn'?t|uploaded|attached)\b|"
    r"user\s+(?:says|is\s+asking|wants|asked|didn'?t)\b|based\s+on\s+the\b|the\s+conversation\b)",
    re.IGNORECASE,
)
_META_REASONING_SUBSTR_RE = re.compile(
    r"\b(?:we\s+have\s+a\s+conflict|they\s+didn'?t|we\s+need\s+to|user\s+wants|"
    r"the\s+user\s+(?:says|said|is\s+asking|wants|asked|didn'?t)|based\s+on\b|"
    r"let\s+me\b|let'?s\b|i\s+should\b|i\s+will\b|i\s+need\s+to\b|"
    r"here\s+is\s+(?:a\s+)?title|here'?s\s+(?:a\s+)?title|"
    r"generate\s+a\s+(?:short\s+)?title|conversation\s+title|identifying\s+unknown\s+objects?)\b",
    re.IGNORECASE,
)
_COLON_SENTENCE_RE = re.compile(r":\s+\S+\s+\S+\s+\S+")

_FILLER_PREFIX_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+|would\s+you\s+)?"
    r"(?:write\s+(?:me\s+)?(?:a|an)\s+(?:short\s+|detailed\s+|long\s+)?|"
    r"tell\s+me\s+about\s+|explain\s+(?:to\s+me\s+)?|help\s+me\s+(?:with\s+)?|"
    r"how'?s\s+the\s+|how\s+is\s+the\s+|what'?s\s+the\s+|what\s+is\s+(?:the\s+)?|"
    r"give\s+me\s+(?:a|an)\s+|create\s+(?:a|an)\s+|make\s+(?:a|an)\s+|"
    r"summarize\s+(?:this|the)\s+|do\s+a\s+)",
    re.IGNORECASE,
)

_VAGUE_PROMPT_RE = re.compile(
    r"^\s*(?:what\s+is\s+this|what'?s\s+this|summarize\s+this|explain\s+this|"
    r"analyze\s+this|read\s+this|help|tell\s+me\s+about\s+this|"
    r"summarize\s+and\s+explain\s+the\s+key\s+contents\s+of\s+the\s+attached\s+file\(?s?\)?)\s*[?!.]*\s*$",
    re.IGNORECASE,
)

_SMALL_WORDS: frozenset[str] = frozenset(
    {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}
)
_DANGLING_TAIL_WORDS: frozenset[str] = frozenset(
    {"a", "an", "and", "as", "at", "about", "but", "by", "for", "from", "in", "into", "of", "on", "or", "the", "to", "with", "&"}
)
_KEEP_UPPER_WORDS: frozenset[str] = frozenset(
    {"ai", "api", "cpu", "css", "db", "gpu", "html", "http", "https", "ios", "json", "llm", "mcp", "nyc", "os", "pdf", "rag", "rtl", "sql", "tts", "ui", "uk", "url", "us", "usa", "ux"}
)


def _smart_title_case(text: str) -> str:
    words = [w for w in re.split(r"\s+", (text or "").strip()) if w]
    if not words:
        return ""
    out: list[str] = []
    for idx, word in enumerate(words):
        clean_low = re.sub(r"[^a-z0-9]", "", word.lower())
        if clean_low in _KEEP_UPPER_WORDS:
            out.append(word.upper())
        elif any(ch.isupper() for ch in word[1:]):
            # Preserve CamelCase / mixed-case technical identifiers (WebView2, OpenSolen, PyTorch)
            out.append(word)
        elif idx > 0 and clean_low in _SMALL_WORDS:
            out.append(word.lower())
        else:
            out.append(word[:1].upper() + word[1:].lower())
    return " ".join(out)


def _extract_heading_title(assistant_reply: str) -> str:
    if not assistant_reply:
        return ""
    for match in re.finditer(r"^#{1,3}\s+(.+)$", assistant_reply, flags=re.MULTILINE):
        raw = match.group(1).strip().strip("*_`\"'#: ")
        raw = re.sub(r"^\d+[\.\)]\s+", "", raw).strip()
        # Strip subtitle after colon if heading is long
        if ":" in raw and len(raw) > 36:
            raw = raw.split(":", 1)[0].strip()
        words = raw.split()
        if 2 <= len(words) <= 6 and len(raw) <= 52:
            if not _REASONING_ONLY_RE.match(raw) and not _META_REASONING_SUBSTR_RE.search(raw):
                return _smart_title_case(raw)
    return ""


def _extract_filename_title(attached_filenames: Optional[list[str]]) -> str:
    if not attached_filenames:
        return ""
    for name in attached_filenames:
        stem = Path(str(name or "").strip()).stem
        stem = re.sub(r"[_\-]+", " ", stem).strip()
        words = stem.split()
        if words:
            trimmed = " ".join(words[:5])
            return _smart_title_case(trimmed)[:50]
    return ""


def _fallback_title(
    message: str,
    max_len: int = 50,
    *,
    assistant_reply: str = "",
    attached_filenames: Optional[list[str]] = None,
) -> str:
    # 1. Prefer a clean Markdown heading from the assistant's completed reply
    heading_title = _extract_heading_title(assistant_reply)
    if heading_title:
        return heading_title[:max_len]

    clean = " ".join((message or "").split()).strip()

    # 2. If prompt is empty or vague ("what is this?"), use attached filename stem
    if (not clean or _VAGUE_PROMPT_RE.match(clean)) and attached_filenames:
        file_title = _extract_filename_title(attached_filenames)
        if file_title:
            return file_title[:max_len]

    if not clean:
        file_title = _extract_filename_title(attached_filenames)
        return file_title[:max_len] if file_title else "New Conversation"

    # 3. Handle common structured patterns cleanly
    weather_match = re.search(
        r"\bweather\s+(?:in|for)\s+([A-Za-z][A-Za-z\s'\-]{1,30}?)(?:\s+(?:now|today|tonight|tomorrow|right\s+now))?\s*[?!.]*$",
        clean,
        re.IGNORECASE,
    )
    if weather_match:
        loc = _smart_title_case(weather_match.group(1).strip())
        return f"{loc} Weather Forecast"[:max_len]

    essay_match = re.match(
        r"^\s*(?:please\s+)?(?:write\s+(?:an?\s+)?)?essay\s+(?:about|on)\s+(.+?)\s*[?!.]*$",
        clean,
        re.IGNORECASE,
    )
    if essay_match:
        subj = _smart_title_case(" ".join(essay_match.group(1).split()[:4]))
        if subj:
            return f"{subj} Essay"[:max_len]

    # 4. Strip conversational filler prefixes and extract crisp 2-5 word topic
    stripped = _FILLER_PREFIX_RE.sub("", clean).strip(" ?!.,;:")
    stripped = re.sub(r"\b(?:right\s+now|please|thanks|thank\s+you)\b", "", stripped, flags=re.IGNORECASE).strip(" ?!.,;:")
    words = [w for w in stripped.split() if w]
    if words:
        short = " ".join(words[:5])
        titled = _smart_title_case(short)
        if len(titled) <= max_len:
            return titled
        return titled[:max_len].rstrip(" ,;:-")

    if clean and clean[0].islower():
        clean = clean[0].upper() + clean[1:]
    if len(clean) <= max_len:
        return clean
    truncated = clean[:max_len]
    if " " in truncated:
        word_cut = truncated.rsplit(" ", 1)[0].rstrip(" ,;:-")
        if len(word_cut) >= max_len // 2:
            truncated = word_cut
    return truncated.rstrip() + "..."


def _clean_generated_title(raw: str) -> str:
    if not raw:
        return ""

    # Remove complete and truncated <think>/<thinking> blocks
    text = _THINK_BLOCK_RE.sub("", raw)
    text = _UNCLOSED_THINK_RE.sub("", text).strip()

    if not text:
        return ""

    candidate = ""
    for line in text.splitlines():
        stripped = line.strip().strip("\"'`*#_ ")
        if not stripped:
            continue
        # Strip leading "Title:" / "Conversation Title:" prefix before rejecting
        stripped = _REASONING_PREFIX_RE.sub("", stripped).strip().strip("\"'`*#_ ")
        if not stripped:
            continue
        if (
            _REASONING_ONLY_RE.match(stripped)
            or _META_REASONING_SUBSTR_RE.search(stripped)
            or _COLON_SENTENCE_RE.search(stripped)
        ):
            continue
        candidate = stripped
        break

    if not candidate:
        return ""

    if (
        _REASONING_ONLY_RE.match(candidate)
        or _META_REASONING_SUBSTR_RE.search(candidate)
        or _COLON_SENTENCE_RE.search(candidate)
        or candidate.endswith(":")
    ):
        return ""

    candidate = " ".join(candidate.split()).strip("\"'` .,:;-")
    words = candidate.split()
    if not words or len(words) > 8:
        return ""

    # Reject or cleanly trim truncated fragments ending on a dangling conjunction/preposition
    # (e.g. "Greeting and" from reasoning-model token cutoff).
    if words[-1].lower().strip(".,:;-") in _DANGLING_TAIL_WORDS:
        while words and words[-1].lower().strip(".,:;-") in _DANGLING_TAIL_WORDS:
            words.pop()
        if len(words) < 2:
            return ""
        candidate = " ".join(words)

    return candidate[:80]


async def generate_title(
    message: str,
    model: Optional[str] = None,
    *,
    assistant_reply: str = "",
    attached_filenames: Optional[list[str]] = None,
) -> str:
    """
    Generate a concise (2-5 words) Title Case conversation title using BOTH
    the user's first message (+ attached filenames) and the assistant's reply.
    Prefers the fast quick model, strictly rejects reasoning leaks, and falls
    back deterministically to headings / filenames / cleaned keywords.
    """
    quick = resolve_quick_model()["model"]
    selected_model = quick or model or "auto"

    user_parts: list[str] = []
    if message and message.strip():
        user_parts.append(f"User: {message.strip()[:300]}")
    if attached_filenames:
        user_parts.append("Attached files: " + ", ".join(str(f) for f in attached_filenames[:3]))
    if assistant_reply and assistant_reply.strip():
        user_parts.append(f"Assistant reply excerpt: {assistant_reply.strip()[:600]}")

    context_block = "\n".join(user_parts) or "New conversation"

    payload = {
        "model": selected_model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Output ONLY a 2-5 word topic title in Title Case. "
                    "No reasoning, no explanation, no quotes, no colon prefixes."
                ),
            },
            {
                "role": "user",
                "content": context_block,
            },
        ],
        "temperature": 0.2,
        # Safe floor (>= 256) so even if routed via "auto" to a reasoning model
        # (e.g. gpt-oss-120b), it never exhausts tokens on CoT before emitting content.
        "max_tokens": 256,
    }

    if freellmapi_client.is_under_rate_pressure():
        return _fallback_title(
            message,
            assistant_reply=assistant_reply,
            attached_filenames=attached_filenames,
        )

    try:
        data, _ = await freellmapi_client.achat_messages(payload)
        raw = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content")
            or ""
        )
        title = _clean_generated_title(str(raw))
        if title:
            return title
    except Exception:
        pass

    return _fallback_title(
        message,
        assistant_reply=assistant_reply,
        attached_filenames=attached_filenames,
    )
