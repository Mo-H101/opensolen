import re
from typing import Optional

from app.core.config import settings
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
    r"^(?:thinking\s+process|thinking|reasoning\s+process|reasoning|thought\s+process|thought|analysis|chain\s+of\s+thought|internal\s+monologue)\s*[:\-]?\s*",
    re.IGNORECASE,
)
_REASONING_ONLY_RE = re.compile(
    r"^(?:thinking\s+process|thinking|reasoning\s+process|reasoning|thought\s+process|thought|analysis|"
    r"let'?s\b|let\s+us\b|first,\s+let'?s|step\s+1|okay[,!.]?\s|ok[,!.]?\s|"
    r"here\s+is\s+a\s+title|here'?s\s+a\s+title|i\s+need\s+to\b|i\s+should\b|i\s+will\b|"
    r"we\s+need\s+to\b|we\s+should\b|the\s+user\s+(?:says|said|wants|is\s+asking|is\s+saying|asked|greeted|just)\b|"
    r"user\s+(?:says|is\s+asking|wants|asked)\b|based\s+on\s+the\b|the\s+conversation\b)",
    re.IGNORECASE,
)
_META_REASONING_SUBSTR_RE = re.compile(
    r"\b(?:the\s+user\s+(?:says|said|is\s+asking|wants|asked)|here\s+is\s+a\s+title|generate\s+a\s+(?:short\s+)?title|conversation\s+title)\b",
    re.IGNORECASE,
)


def _fallback_title(message: str, max_len: int = 50) -> str:
    clean = " ".join((message or "").split()).strip()
    if not clean:
        return "New Conversation"
    if clean and clean[0].islower():
        clean = clean[0].upper() + clean[1:]
    if len(clean) <= max_len:
        return clean
    truncated = clean[:max_len]
    # Trim back to the last word boundary when reasonable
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

    # Inspect non-empty lines, skipping lines that are pure reasoning headers
    candidate = ""
    for line in text.splitlines():
        stripped = line.strip().strip("\"'`*#_ ")
        if not stripped:
            continue
        if _REASONING_ONLY_RE.match(stripped) or _META_REASONING_SUBSTR_RE.search(stripped):
            continue
        stripped = _REASONING_PREFIX_RE.sub("", stripped).strip()
        stripped = stripped.strip("\"'`*#_ ")
        if stripped:
            candidate = stripped
            break

    if not candidate:
        return ""

    # Reject if it still looks like a reasoning preamble, meta-commentary, or trailing label
    if (
        _REASONING_ONLY_RE.match(candidate)
        or _META_REASONING_SUBSTR_RE.search(candidate)
        or candidate.endswith(":")
    ):
        return ""

    candidate = " ".join(candidate.split()).strip("\"'` ")
    return candidate[:80]


async def generate_title(
    message: str,
    model: Optional[str] = None,
) -> str:
    """
    Generate a short (<= 5 words) conversation title via FreeLLMAPI.
    Strips reasoning blocks/prefixes and falls back cleanly to a
    capitalized word-boundary summary of the user prompt when needed.
    """
    selected_model = model or resolve_quick_model()["model"]
    payload = {
        "model": selected_model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Return ONLY a concise 2-5 word conversation title. "
                    "No quotes, no explanations, no reasoning."
                ),
            },
            {
                "role": "user",
                "content": message[:500],
            },
        ],
        "temperature": 0.2,
        "max_tokens": 64,
    }

    try:
        data, _ = await freellmapi_client.achat_messages(payload)
        # Intentionally read only `content` and ignore `reasoning_content`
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

    return _fallback_title(message)
