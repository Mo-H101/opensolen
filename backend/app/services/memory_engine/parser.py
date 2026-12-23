"""
Code-safe Markdown link, tag, and typed-relation extractor (SPEC_06).

Strips leading frontmatter, fenced code blocks (backticks ``` and tildes ~~~),
and inline code spans before matching:
- `[[wikilinks]]` and `![[embeds]]` capturing (is_embed, target, heading, alias)
- `#tags` capturing English + Persian/Arabic tags including ZWNJ (U+200C),
  excluding URL fragments and Markdown headings
- Optional Basic Memory typed relations (`- relates_to [[Target Note]]`),
  explicitly ignoring Markdown task checkboxes (`- [ ]` / `- [x]`)
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from app.services.memory_engine.frontmatter import split_frontmatter

# Fenced code blocks: 3+ backticks or 3+ tildes
_FENCE_OPEN_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")

# Inline code spans: handles single or multi-backtick spans (`code`, ``code``)
_INLINE_CODE_RE = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.DOTALL)

# Wikilinks & embeds: ![[target#heading|alias]] or [[target#heading|alias]]
_WIKILINK_RE = re.compile(
    r"(!?)\[\[([^\]|#\r\n]+?)(?:#([^\]|\r\n]*))?(?:\|([^\]\r\n]*))?\]\]"
)

# Optional Basic Memory typed relations on list lines, ignoring task checkboxes
_TYPED_RELATION_RE = re.compile(
    r"^[ \t]*[-*][ \t]+(?!\[[ xX]\])([A-Za-z_][A-Za-z0-9_\-]{1,48})[ \t]+(!?)\[\[([^\]|#\r\n]+?)(?:#([^\]|\r\n]*))?(?:\|([^\]\r\n]*))?\]\]"
)

# URLs & Markdown inline links (stripped before #tag matching so URL fragments are ignored)
_MARKDOWN_LINK_RE = re.compile(r"\[[^\]]*\]\([^)]+\)")
_URL_RE = re.compile(r"https?://[^\s<>)\]]+", re.IGNORECASE)

# Tags: English + Persian/Arabic letters + digits + _ - / + ZWNJ (U+200C)
# Must not be preceded by word char, /, :, &, or #; must start with a letter/Persian-Arabic char
_TAG_RE = re.compile(
    r"(?<![0-9A-Za-z_/:&#\u0600-\u06FF\u200C])#([A-Za-z\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF][0-9A-Za-z_\-/\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF\u200C]*)"
)


@dataclass(frozen=True)
class ExtractedLink:
    target_raw: str
    target_heading: str = ""
    target_alias: str = ""
    relation_type: str = "links_to"
    is_embed: bool = False


def strip_code_and_frontmatter(raw_md: str) -> str:
    """
    Strip leading YAML frontmatter, fenced code blocks (``` and ~~~), and
    inline code spans while preserving line boundaries.
    """
    _, body, _ = split_frontmatter(raw_md)
    lines = body.splitlines()
    out_lines: list[str] = []

    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in lines:
        if not in_fence:
            m = _FENCE_OPEN_RE.match(line)
            if m:
                marker = m.group(1)
                fence_char = marker[0]
                fence_len = len(marker)
                in_fence = True
                out_lines.append("")
                continue
            out_lines.append(line)
        else:
            stripped = line.lstrip(" \t")
            if (
                stripped.startswith(fence_char * fence_len)
                and stripped.strip(fence_char + " \t") == ""
            ):
                in_fence = False
                fence_char = ""
                fence_len = 0
            out_lines.append("")

    joined = "\n".join(out_lines)
    # Remove inline code spans (replace with spaces to keep word boundaries)
    return _INLINE_CODE_RE.sub(" ", joined)


def extract_links(raw_md: str) -> list[ExtractedLink]:
    """
    Extract wikilinks, embeds, and Basic Memory typed relations from code-stripped Markdown.
    Markdown task checkboxes (`- [ ]` / `- [x]`) are never treated as typed relations.
    """
    prose = strip_code_and_frontmatter(raw_md)
    results: list[ExtractedLink] = []
    seen: set[tuple[str, str, str]] = set()

    for line in prose.splitlines():
        rel_match = _TYPED_RELATION_RE.match(line)
        typed_span: tuple[int, int] | None = None
        if rel_match:
            rel_type = rel_match.group(1).strip().lower()
            is_embed = rel_match.group(2) == "!"
            target = rel_match.group(3).strip()
            heading = (rel_match.group(4) or "").strip()
            alias = (rel_match.group(5) or "").strip()
            if target:
                key = (target, heading, rel_type)
                if key not in seen:
                    seen.add(key)
                    results.append(
                        ExtractedLink(
                            target_raw=target,
                            target_heading=heading,
                            target_alias=alias,
                            relation_type=rel_type,
                            is_embed=is_embed,
                        )
                    )
                typed_span = rel_match.span()

        for m in _WIKILINK_RE.finditer(line):
            # Skip the wikilink already captured as the primary typed relation on this line
            if typed_span is not None and m.start() >= typed_span[0] and m.end() <= typed_span[1]:
                continue
            is_embed = m.group(1) == "!"
            target = m.group(2).strip()
            heading = (m.group(3) or "").strip()
            alias = (m.group(4) or "").strip()
            if not target:
                continue
            key = (target, heading, "links_to")
            if key not in seen:
                seen.add(key)
                results.append(
                    ExtractedLink(
                        target_raw=target,
                        target_heading=heading,
                        target_alias=alias,
                        relation_type="links_to",
                        is_embed=is_embed,
                    )
                )

    return results


def extract_tags(raw_md: str) -> list[str]:
    """
    Extract inline `#tags` from code-stripped Markdown, capturing English and
    Persian/Arabic tags (including ZWNJ U+200C) while excluding URL fragments
    and Markdown headings.
    """
    prose = strip_code_and_frontmatter(raw_md)
    tags: list[str] = []
    seen: set[str] = set()

    for line in prose.splitlines():
        # Skip Markdown ATX headings (`# Title`, `## Subtitle`, etc.)
        if re.match(r"^[ \t]{0,3}#{1,6}(?:[ \t]|$)", line):
            continue
        cleaned = _MARKDOWN_LINK_RE.sub(" ", line)
        cleaned = _URL_RE.sub(" ", cleaned)
        for m in _TAG_RE.finditer(cleaned):
            tag = m.group(1).strip().rstrip("-/")
            if not tag:
                continue
            low = tag.lower()
            if low not in seen:
                seen.add(low)
                tags.append(tag)

    return tags
