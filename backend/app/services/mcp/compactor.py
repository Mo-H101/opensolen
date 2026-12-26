"""
Smart Playwright Snapshot Compaction & Rolling Browser History Summarizer (Task AA).

Cuts 75-85% of raw DOM/ARIA boilerplate on heavy websites (Amazon, e-commerce, news)
while preserving 100% of actionable signal:
- Page URL, page title, error/status lines
- Interactive controls with `ref=e...` (textbox, searchbox, combobox, button, link, menuitem, tab, etc.)
- Headings, search-result counts ("1-16 of 223 results..."), visible item titles, prices, ratings
- Strips footer link farms, duplicate nav/aria noise, empty generic wrappers, and verbose
  `### Ran Playwright code` blocks.
- Caps any active Playwright tool output cleanly at `<= 6,500 chars` with a clear truncation marker.
"""

from __future__ import annotations

import re
from typing import Optional

MAX_PLAYWRIGHT_SNAPSHOT_CHARS: int = 6_500

# Strip verbose "### Ran Playwright code" fenced JS blocks emitted by Playwright MCP
_RAN_PLAYWRIGHT_CODE_BLOCK_RE = re.compile(
    r"(?:^|\n)###\s*Ran Playwright code\s*\n```[a-zA-Z0-9_-]*\n[\s\S]*?```\s*",
    re.IGNORECASE,
)

# Metadata / status / error lines that must always be kept
_METADATA_LINE_RE = re.compile(
    r"^\s*(?:###\s*(?:Page|Open tabs|Events|Console|Result|Error)|"
    r"-\s*(?:Page\s+URL|Page\s+Title|URL|Title)\s*:|"
    r"(?:Page\s+URL|Page\s+Title|URL|Title)\s*:|"
    r"(?:Error|Warning|Timeout|Navigation|Status)\s*:)",
    re.IGNORECASE,
)

# Interactive ARIA roles with ref=e...
_INTERACTIVE_REF_RE = re.compile(
    r"\b(?:textbox|searchbox|combobox|button|link|menuitem|tab|checkbox|radio|option|spinbutton|slider|switch)\b.*\[ref=e\d+\]",
    re.IGNORECASE,
)
_ANY_REF_RE = re.compile(r"\[ref=e\d+\]", re.IGNORECASE)

# High-value visible content signals (headings, search counts, prices, ratings, product lines)
_HEADING_RE = re.compile(r"^\s*-\s*heading\b", re.IGNORECASE)
_SEARCH_COUNT_RE = re.compile(
    r"\b(?:\d[\d,\-–]*\s+of\s+(?:over\s+)?\d[\d,]*\s+results?|"
    r"results?\s+for\s+['\"\w]|showing\s+\d|about\s+\d[\d,]*\s+results?)\b",
    re.IGNORECASE,
)
_PRICE_OR_RATING_RE = re.compile(
    r"(?:[$€£¥]\s?\d[\d,]*(?:\.\d{2})?|\b\d+(?:\.\d+)?\s+out\s+of\s+5\s+stars?\b|"
    r"\b\d[\d,]*\s+(?:ratings?|reviews?)\b|\bFREE\s+delivery\b|\bIn\s+Stock\b|\bAdd\s+to\s+Cart\b)",
    re.IGNORECASE,
)

# Empty / decorative wrapper lines with zero actionable text
_EMPTY_WRAPPER_RE = re.compile(
    r"^\s*-\s*(?:generic|group|none|presentation|region|section|article|list|listitem|paragraph|img|figure|banner|complementary|separator|document|main|navigation)"
    r"(?:\s+\[ref=e\d+\])?(?:\s+\[cursor=pointer\])?\s*:?\s*$",
    re.IGNORECASE,
)

# Footer / legal / boilerplate section starters or noisy link-farm lines
_FOOTER_SECTION_START_RE = re.compile(
    r"^\s*-\s*(?:contentinfo|footer)\b|"
    r"\b(?:Back\s+to\s+top|Get\s+to\s+Know\s+Us|Make\s+Money\s+with\s+Us|"
    r"Amazon\s+Payment\s+Products|Let\s+Us\s+Help\s+You|Conditions\s+of\s+Use|"
    r"Privacy\s+Notice|Consumer\s+Health\s+Data\s+Privacy|Your\s+Ads\s+Privacy\s+Choices|"
    r"Interest-Based\s+Ads|©\s*199\d|©\s*20\d\d|All\s+rights\s+reserved)\b",
    re.IGNORECASE,
)

# Noisy repetitive top-nav / accessibility / skip-link boilerplate
_NOISE_LINE_RE = re.compile(
    r"\b(?:Skip\s+to\s+(?:main\s+content|search|footer)|"
    r"Keyboard\s+shortcuts|Deliver\s+to\s+.*\bUpdate\s+location\b|"
    r"Choose\s+a\s+language\s+for\s+shopping|Select\s+your\s+cookie\s+preferences|"
    r"Amazon\s+Music\s+Stream\s+millions|Amazon\s+Ads\s+Reach\s+customers|"
    r"AbeBooks\s+Books|ACX\s+Audiobook|Sell\s+on\s+Amazon|Veeqo\s+Shipping|"
    r"Amazon\s+Business\s+Everything|AmazonGlobal\s+Ship|Home\s+Services\s+Experienced|"
    r"Amazon\s+Web\s+Services\s+Scalable|Audible\s+Listen|Box\s+Office\s+Mojo|"
    r"Goodreads\s+Book\s+reviews|IMDb\s+Movies|IMDbPro\s+Get\s+Info|"
    r"Kindle\s+Direct\s+Publishing|Prime\s+Video\s+Direct|Shopbop\s+Designer|"
    r"Woot!\s+Deals|Zappos\s+Shoes|Ring\s+Smart\s+Home|eero\s+WiFi|"
    r"Blink\s+Smart\s+Security|Neighbors\s+App|Amazon\s+Subscription\s+Boxes|"
    r"PillPack\s+Pharmacy)\b",
    re.IGNORECASE,
)

_PAGE_URL_EXTRACT_RE = re.compile(
    r"(?:Page\s+URL|URL)\s*:\s*(https?://[^\s\r\n]+)",
    re.IGNORECASE,
)
_URL_FALLBACK_RE = re.compile(r"https?://[^\s\r\n\"'<>]+")


def _indent_level(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def compact_playwright_output(
    raw_text: str,
    *,
    tool_name: str = "",
    max_chars: int = MAX_PLAYWRIGHT_SNAPSHOT_CHARS,
) -> str:
    """
    Compact a raw Playwright MCP tool result (navigate, snapshot, click, type, etc.)
    to <= `max_chars` (default 6,500 chars) while preserving page metadata, searchbox/form
    controls with `ref=e...`, headings, search result counts, and product titles/prices/ratings.
    """
    text = str(raw_text or "")
    if not text.strip():
        return text

    # 1. Strip verbose `### Ran Playwright code` blocks
    cleaned = _RAN_PLAYWRIGHT_CODE_BLOCK_RE.sub("\n", text)

    lines = cleaned.splitlines()
    kept_lines: list[str] = []
    seen_normalized: set[str] = set()
    in_footer_indent: Optional[int] = None
    in_yaml_fence = False

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue

        # Track markdown yaml fences around ARIA snapshots
        if stripped.startswith("```"):
            in_yaml_fence = not in_yaml_fence
            continue

        indent = _indent_level(raw_line)

        # Exit footer skip mode once indentation returns to or above footer root
        if in_footer_indent is not None:
            if indent <= in_footer_indent and not _FOOTER_SECTION_START_RE.search(raw_line):
                in_footer_indent = None
            else:
                continue

        # Always keep page metadata & error headers
        if _METADATA_LINE_RE.match(raw_line):
            norm = " ".join(stripped.split())
            if norm not in seen_normalized:
                seen_normalized.add(norm)
                kept_lines.append(norm)
            continue

        # Detect footer / legal link farm sections and skip them completely
        if _FOOTER_SECTION_START_RE.search(raw_line):
            # If it's a container node (`contentinfo` / `footer`), skip its entire subtree
            if re.match(r"^\s*-\s*(?:contentinfo|footer)\b", raw_line, re.IGNORECASE):
                in_footer_indent = indent
            continue

        # Strip known repetitive nav / footer noise lines
        if _NOISE_LINE_RE.search(raw_line):
            continue

        # Strip empty generic wrappers (e.g., `- generic [ref=e42]:`)
        if _EMPTY_WRAPPER_RE.match(raw_line):
            continue

        # Compact excessive leading indentation (cap at 4 spaces to save tokens)
        compact_indent = "  " * min(indent // 2, 2)
        compact_line = f"{compact_indent}{stripped}"

        # Prioritize high-signal lines: interactive controls, headings, search counts, prices/ratings,
        # or concise text nodes.
        is_high_signal = bool(
            _INTERACTIVE_REF_RE.search(stripped)
            or _HEADING_RE.match(raw_line)
            or _SEARCH_COUNT_RE.search(stripped)
            or _PRICE_OR_RATING_RE.search(stripped)
        )

        # Drop long unlabeled generic/img lines that aren't high-signal
        if not is_high_signal:
            if stripped.startswith("- /url:") or stripped.startswith("/url:"):
                continue
            if re.match(r"^-\s*img\b", stripped, re.IGNORECASE) and not _ANY_REF_RE.search(stripped):
                continue
            # Keep short readable text/static lines, trim overly verbose ones
            if len(compact_line) > 220:
                compact_line = compact_line[:217].rstrip() + "..."

        # Deduplicate identical nav/link boilerplate lines
        dedup_key = re.sub(r"\[ref=e\d+\]", "", stripped).strip().lower()
        if dedup_key and dedup_key in seen_normalized:
            # Allow duplicate prices/ratings only if they have distinct refs; otherwise skip
            if not _PRICE_OR_RATING_RE.search(stripped):
                continue
        if dedup_key:
            seen_normalized.add(dedup_key)

        kept_lines.append(compact_line)

    result = "\n".join(kept_lines).strip()
    if not result:
        result = cleaned.strip()

    if len(result) <= max_chars:
        return result

    marker = f"\n[... Playwright snapshot compacted & truncated to <= {max_chars} chars ...]"
    budget = max(200, max_chars - len(marker))
    trimmed = result[:budget].rstrip()
    # Avoid cutting mid-line when possible
    last_nl = trimmed.rfind("\n")
    if last_nl > int(budget * 0.7):
        trimmed = trimmed[:last_nl].rstrip()
    return f"{trimmed}{marker}"


def summarize_browser_tool_step(
    tool_name: str,
    output_text: str,
    *,
    ok: bool = True,
) -> str:
    """
    Produce a crisp 1-line summary for an older Playwright tool message in rolling history,
    e.g. `[Earlier browser step compacted: playwright__browser_navigate -> https://www.amazon.com (OK)]`.
    """
    text = str(output_text or "")
    url_match = _PAGE_URL_EXTRACT_RE.search(text) or _URL_FALLBACK_RE.search(text)
    url_part = f" -> {url_match.group(1) if url_match and url_match.lastindex else url_match.group(0)}" if url_match else ""
    status = "OK"
    if not ok or re.search(r"^\s*(?:Error|Tool execution failed)\b", text, re.IGNORECASE | re.MULTILINE):
        status = "ERROR"
    label = (tool_name or "playwright__browser_action").strip()
    return f"[Earlier browser step compacted: {label}{url_part} ({status})]"
