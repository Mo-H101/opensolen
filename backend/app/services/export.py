"""
Markdown (.md) and print-ready HTML (.html) export utilities for OpenSolen Chats and Notebooks.

- Strict filename sanitization against path traversal, invalid Windows filename
  characters, control characters, and reserved Windows device names.
- Permissive, zero-copyleft print-ready UTF-8 HTML export with `@page` print CSS,
  mixed English + Persian RTL (`unicode-bidi: plaintext`), and LTR code blocks.
- M1.3 -> M5 Handoff: Backend PDF export routes serve this print-ready HTML bridge
  (compatible with browser `window.print()` -> Save as PDF) until M5 adds the native
  hidden Tauri WebView2 `PrintToPdf` Rust command.
"""

from __future__ import annotations

import html
import re
from typing import Any
import unicodedata

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_UNICODE_DASHES_RE = re.compile(r"[\u2010-\u2015\u2212]")
_WHITESPACE_OR_DASH_RE = re.compile(r"[\s\-_]+")
_RTL_CHAR_RE = re.compile(r"[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFF]")


def sanitize_export_filename(
    raw_title: str | None,
    extension: str,
    *,
    fallback: str = "opensolen-export",
) -> str:
    """
    Produce a strictly safe, ASCII-clean cross-platform download filename.
    Never contains non-ASCII characters (so HTTP Content-Disposition and custom
    response headers never fail latin-1 encoding), path separators, drive
    letters, traversal segments, control chars, invalid Windows characters, or
    reserved device names.
    """
    ext = re.sub(r"[^a-zA-Z0-9]", "", (extension or "md").lstrip(".")).lower() or "md"

    text = str(raw_title or "").strip()
    # Normalize Unicode dashes and decompose accented chars to strictly ASCII-safe bytes
    text = _UNICODE_DASHES_RE.sub("-", text)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    # Replace path separators and traversal patterns before stripping invalid chars
    text = text.replace("..", " ").replace("/", " ").replace("\\", " ")
    text = _INVALID_FILENAME_CHARS_RE.sub(" ", text)
    text = text.strip(" .-_")
    text = _WHITESPACE_OR_DASH_RE.sub("-", text)
    text = text.strip(" .-_")[:80]

    if not text:
        text = fallback

    if text.upper() in _WINDOWS_RESERVED_NAMES:
        text = f"export-{text.lower()}"

    return f"{text}.{ext}"


def _detect_dir(text: str) -> str:
    if text and _RTL_CHAR_RE.search(text):
        return "rtl"
    return "ltr"


def _visible_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        m
        for m in messages
        if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
    ]


def render_conversation_markdown(
    conversation: dict[str, Any],
    messages: list[dict[str, Any]],
    *,
    notebook_name: str | None = None,
) -> str:
    title = str(conversation.get("title") or "New Conversation").strip() or "New Conversation"
    lines: list[str] = [f"# {title}", ""]

    meta_lines = [
        f"- **Created:** {conversation.get('created_at') or 'Unknown'}",
        f"- **Last Activity:** {conversation.get('last_activity_at') or conversation.get('created_at') or 'Unknown'}",
        f"- **Mode:** {conversation.get('assistant') or 'auto'}",
    ]
    if notebook_name:
        meta_lines.append(f"- **Notebook:** {notebook_name}")
    lines.extend(meta_lines)
    lines.append("")
    lines.append("---")
    lines.append("")

    visible = _visible_messages(messages)
    if not visible:
        lines.append("_No messages in this conversation._")
        lines.append("")
        return "\n".join(lines)

    for msg in visible:
        role_label = "You" if msg.get("role") == "user" else "OpenSolen"
        meta_parts: list[str] = []
        if msg.get("created_at"):
            meta_parts.append(str(msg["created_at"]))
        if msg.get("role") == "assistant" and msg.get("routed_via"):
            meta_parts.append(f"via {msg['routed_via']}")
        header = f"## {role_label}"
        if meta_parts:
            header += f" ({' · '.join(meta_parts)})"
        lines.append(header)
        lines.append("")
        lines.append(str(msg.get("content") or "").rstrip())
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_notebook_markdown(
    notebook_detail: dict[str, Any],
    chats_with_messages: list[tuple[dict[str, Any], list[dict[str, Any]]]],
) -> str:
    name = str(notebook_detail.get("name") or "Untitled Notebook").strip() or "Untitled Notebook"
    description = str(notebook_detail.get("description") or "").strip()
    instructions = str(notebook_detail.get("instructions") or "").strip()
    sources = (
        notebook_detail.get("knowledge_sources")
        or notebook_detail.get("sources")
        or []
    )

    lines: list[str] = [f"# {name}", ""]
    if description:
        lines.append(description)
        lines.append("")

    lines.append(f"- **Created:** {notebook_detail.get('created_at') or 'Unknown'}")
    lines.append(f"- **Updated:** {notebook_detail.get('updated_at') or 'Unknown'}")
    lines.append(f"- **Conversations:** {len(chats_with_messages)}")
    lines.append(f"- **Attached Files:** {len(sources)}")
    lines.append("")

    if instructions:
        lines.append("## Custom Instructions")
        lines.append("")
        lines.append(instructions)
        lines.append("")

    lines.append("## Attached Files")
    lines.append("")
    if sources:
        for src in sources:
            fname = str(
                src.get("display_name")
                or src.get("filename")
                or src.get("name")
                or "Untitled file"
            )
            pages = src.get("page_count")
            chunks = src.get("chunk_count")
            if pages is not None:
                suffix = f" ({pages} {'page' if pages == 1 else 'pages'})"
            elif chunks is not None:
                suffix = f" ({chunks} chunks)"
            else:
                suffix = ""
            lines.append(f"- {fname}{suffix}")
    else:
        lines.append("_No files attached._")
    lines.append("")

    lines.append("## Conversations")
    lines.append("")
    if not chats_with_messages:
        lines.append("_No conversations in this notebook yet._")
        lines.append("")
        return "\n".join(lines)

    for conv, msgs in chats_with_messages:
        chat_title = str(conv.get("title") or "New Conversation").strip() or "New Conversation"
        lines.append("---")
        lines.append("")
        lines.append(f"### {chat_title}")
        lines.append("")
        if conv.get("created_at"):
            lines.append(f"_Created: {conv['created_at']}_")
            lines.append("")

        visible = _visible_messages(msgs)
        if not visible:
            lines.append("_No messages._")
            lines.append("")
            continue

        for msg in visible:
            role_label = "You" if msg.get("role") == "user" else "OpenSolen"
            meta_parts: list[str] = []
            if msg.get("created_at"):
                meta_parts.append(str(msg["created_at"]))
            if msg.get("role") == "assistant" and msg.get("routed_via"):
                meta_parts.append(f"via {msg['routed_via']}")
            heading = f"#### {role_label}"
            if meta_parts:
                heading += f" ({' · '.join(meta_parts)})"
            lines.append(heading)
            lines.append("")
            lines.append(str(msg.get("content") or "").rstrip())
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _markdown_block_to_html(text: str) -> str:
    """
    Convert message text (with fenced code blocks, inline code, headings, and
    paragraphs) into clean semantic HTML for PDF rendering.
    """
    parts: list[str] = []
    lines = str(text or "").splitlines()
    in_code = False
    code_lines: list[str] = []
    para_lines: list[str] = []

    def _flush_para() -> None:
        if not para_lines:
            return
        raw_p = "\n".join(para_lines).strip()
        para_lines.clear()
        if not raw_p:
            return
        direction = _detect_dir(raw_p)
        escaped = html.escape(raw_p)
        # Lightweight inline code formatting
        escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
        escaped = escaped.replace("\n", "<br/>")
        parts.append(f'<p dir="{direction}">{escaped}</p>')

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            if in_code:
                code_html = html.escape("\n".join(code_lines))
                parts.append(f'<pre dir="ltr"><code>{code_html}</code></pre>')
                code_lines.clear()
                in_code = False
            else:
                _flush_para()
                in_code = True
            continue

        if in_code:
            code_lines.append(line)
            continue

        if not stripped:
            _flush_para()
            continue

        if stripped.startswith("### "):
            _flush_para()
            heading = html.escape(stripped[4:])
            parts.append(f'<h4 dir="{_detect_dir(stripped)}">{heading}</h4>')
        elif stripped.startswith("## "):
            _flush_para()
            heading = html.escape(stripped[3:])
            parts.append(f'<h3 dir="{_detect_dir(stripped)}">{heading}</h3>')
        elif stripped.startswith("# "):
            _flush_para()
            heading = html.escape(stripped[2:])
            parts.append(f'<h2 dir="{_detect_dir(stripped)}">{heading}</h2>')
        else:
            para_lines.append(line)

    if in_code and code_lines:
        code_html = html.escape("\n".join(code_lines))
        parts.append(f'<pre dir="ltr"><code>{code_html}</code></pre>')
    _flush_para()

    return "\n".join(parts)


_PDF_EXPORT_CSP = (
    "default-src 'none'; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; "
    "img-src 'self' data: blob:;"
)

_SCRIPT_TAG_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.IGNORECASE | re.DOTALL)
_EXTERNAL_IMG_SRC_RE = re.compile(
    r'(<img\b[^>]*?\bsrc\s*=\s*["\'])(?:https?:|//)[^"\']*(["\'])',
    re.IGNORECASE,
)


def sanitize_export_html_for_pdf(raw_html: str) -> str:
    """Strip any `<script>` tags or external `http(s)` image URLs from export HTML."""
    cleaned = _SCRIPT_TAG_RE.sub("", str(raw_html or ""))
    cleaned = _EXTERNAL_IMG_SRC_RE.sub(r"\1\2", cleaned)
    return cleaned


_EXPORT_PRINT_CSS = """
@font-face {
    font-family: "Inter";
    src: url("./fonts/Inter-Variable.woff2") format("woff2");
    font-weight: 100 900;
    font-style: normal;
    font-display: swap;
}
@font-face {
    font-family: "Vazirmatn";
    src: url("./fonts/Vazirmatn-Arabic-Variable.woff2") format("woff2");
    font-weight: 100 900;
    font-style: normal;
    font-display: swap;
    unicode-range: U+0600-06FF, U+0750-077F, U+08A0-08FF, U+FB50-FDFF, U+FE70-FEFF, U+200C-200D;
}
@font-face {
    font-family: "JetBrains Mono";
    src: url("./fonts/JetBrainsMono-Variable.woff2") format("woff2");
    font-weight: 100 800;
    font-style: normal;
    font-display: swap;
}
@page {
    size: A4;
    margin: 18mm 16mm;
    @top-left {
        content: string(doc-title);
        font-family: "Inter", "Vazirmatn", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        font-size: 8.5pt;
        color: #71717a;
    }
    @bottom-right {
        content: counter(page) " / " counter(pages);
        font-family: "Inter", "Vazirmatn", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        font-size: 8.5pt;
        color: #71717a;
    }
}
:root {
    color-scheme: light;
}
* {
    box-sizing: border-box;
}
body {
    font-family: "Inter", "Vazirmatn", -apple-system, BlinkMacSystemFont, "Segoe UI", "Tahoma", sans-serif;
    font-size: 10.5pt;
    line-height: 1.6;
    color: #18181b;
    background: #ffffff;
    max-width: 820px;
    margin: 0 auto;
    padding: 20px 24px 36px;
}
.print-toolbar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 8px 12px;
    margin-bottom: 18px;
    background: #f4f4f5;
    border: 1px solid #e4e4e7;
    border-radius: 6px;
    font-size: 9pt;
    color: #3f3f46;
}
.print-toolbar button {
    padding: 5px 12px;
    border-radius: 5px;
    border: 1px solid #d4d4d8;
    background: #18181b;
    color: #ffffff;
    font-size: 9pt;
    cursor: pointer;
}
h1, h2, h3, h4, p, li, .turn, .box {
    unicode-bidi: plaintext;
}
[dir="rtl"] {
    letter-spacing: 0;
    hyphens: none;
}
h1 {
    string-set: doc-title content();
    font-size: 18pt;
    color: #09090b;
    margin: 0 0 8pt 0;
    padding-bottom: 6pt;
    border-bottom: 1pt solid #d4d4d8;
}
h2 {
    font-size: 13pt;
    color: #18181b;
    margin: 14pt 0 6pt 0;
    break-after: avoid;
}
h3 {
    font-size: 11.5pt;
    color: #27272a;
    margin: 10pt 0 4pt 0;
    break-after: avoid;
}
h4 {
    font-size: 10.5pt;
    color: #3f3f46;
    margin: 8pt 0 4pt 0;
}
.meta {
    font-size: 9pt;
    color: #52525b;
    margin-bottom: 12pt;
}
.turn {
    margin-bottom: 12pt;
    padding: 8pt 10pt;
    border-inline-start: 2.5pt solid #e4e4e7;
    break-inside: avoid;
}
.turn-user {
    border-inline-start-color: #6366f1;
    background-color: #f8fafc;
}
.turn-assistant {
    border-inline-start-color: #a1a1aa;
    background-color: #ffffff;
}
.turn-header {
    font-size: 9pt;
    font-weight: bold;
    color: #3f3f46;
    margin-bottom: 4pt;
}
.turn-meta {
    font-weight: normal;
    color: #71717a;
}
p {
    margin: 0 0 6pt 0;
}
pre, .katex-display, .mermaid-svg, .callout, tr {
    break-inside: avoid;
}
pre, code, .katex-display {
    direction: ltr;
    unicode-bidi: isolate;
}
pre {
    text-align: left;
    background-color: #f4f4f5;
    border: 0.5pt solid #e4e4e7;
    padding: 6pt 8pt;
    font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 8.5pt;
    line-height: 1.4;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    margin: 6pt 0;
}
code {
    font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 9pt;
    background-color: #f4f4f5;
    padding: 1pt 2pt;
}
pre code {
    background-color: transparent;
    padding: 0;
}
ul {
    margin: 4pt 0 8pt 16pt;
    padding: 0;
}
li {
    margin-bottom: 3pt;
}
.box {
    background-color: #f8fafc;
    border: 0.5pt solid #e2e8f0;
    padding: 8pt 10pt;
    margin: 6pt 0 10pt 0;
}
@media print {
    body {
        max-width: none;
        padding: 0;
    }
    .print-toolbar {
        display: none !important;
    }
}
"""


def _render_print_ready_html(
    title: str,
    html_body: str,
    *,
    pdf_mode: bool = True,
) -> str:
    """Wrap semantic export HTML into a standalone print-ready UTF-8 HTML document."""
    safe_title = html.escape(title or "OpenSolen Export")
    safe_body = sanitize_export_html_for_pdf(html_body)
    toolbar_block = ""
    if not pdf_mode:
        toolbar_block = (
            '  <div class="print-toolbar" role="region" aria-label="Print export controls">\n'
            "    <span>OpenSolen Print-Ready Export (use Print &rarr; Save as PDF)</span>\n"
            '    <button type="button" onclick="window.print()">Print / Save PDF</button>\n'
            "  </div>\n"
        )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'  <meta http-equiv="Content-Security-Policy" content="{_PDF_EXPORT_CSP}">\n'
        f"  <title>{safe_title}</title>\n"
        f"  <style>{_EXPORT_PRINT_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        f"{toolbar_block}"
        f"{safe_body}\n"
        "</body>\n"
        "</html>\n"
    )


def _render_turns_html(messages: list[dict[str, Any]]) -> str:
    visible = _visible_messages(messages)
    if not visible:
        return "<p><em>No messages in this conversation.</em></p>"

    blocks: list[str] = []
    for msg in visible:
        role = msg.get("role")
        role_label = "You" if role == "user" else "OpenSolen"
        turn_cls = "turn turn-user" if role == "user" else "turn turn-assistant"
        meta_parts: list[str] = []
        if msg.get("created_at"):
            meta_parts.append(str(msg["created_at"]))
        if role == "assistant" and msg.get("routed_via"):
            meta_parts.append(f"via {msg['routed_via']}")
        meta_html = (
            f' <span class="turn-meta">({html.escape(" · ".join(meta_parts))})</span>'
            if meta_parts
            else ""
        )
        body_html = _markdown_block_to_html(str(msg.get("content") or ""))
        blocks.append(
            f'<div class="{turn_cls}">'
            f'<div class="turn-header">{role_label}{meta_html}</div>'
            f"{body_html}"
            f"</div>"
        )
    return "\n".join(blocks)


def render_conversation_print_html(
    conversation: dict[str, Any],
    messages: list[dict[str, Any]],
    *,
    notebook_name: str | None = None,
    pdf_mode: bool = True,
) -> str:
    """Render a conversation as a standalone, script-free print-ready UTF-8 HTML document."""
    title = str(conversation.get("title") or "New Conversation").strip() or "New Conversation"
    meta_items = [
        f"Created: {conversation.get('created_at') or 'Unknown'}",
        f"Mode: {conversation.get('assistant') or 'auto'}",
    ]
    if notebook_name:
        meta_items.append(f"Notebook: {notebook_name}")

    html_body = (
        f'<h1 dir="{_detect_dir(title)}">{html.escape(title)}</h1>'
        f'<div class="meta">{html.escape(" · ".join(meta_items))}</div>'
        f"{_render_turns_html(messages)}"
    )
    return _render_print_ready_html(title, html_body, pdf_mode=pdf_mode)


def render_notebook_print_html(
    notebook_detail: dict[str, Any],
    chats_with_messages: list[tuple[dict[str, Any], list[dict[str, Any]]]],
    *,
    pdf_mode: bool = True,
) -> str:
    """Render a notebook and its chats as a standalone, script-free print-ready UTF-8 HTML document."""
    name = str(notebook_detail.get("name") or "Untitled Notebook").strip() or "Untitled Notebook"
    description = str(notebook_detail.get("description") or "").strip()
    instructions = str(notebook_detail.get("instructions") or "").strip()
    sources = (
        notebook_detail.get("knowledge_sources")
        or notebook_detail.get("sources")
        or []
    )

    sections: list[str] = [
        f'<h1 dir="{_detect_dir(name)}">{html.escape(name)}</h1>',
    ]
    if description:
        sections.append(
            f'<p dir="{_detect_dir(description)}">{html.escape(description)}</p>'
        )

    meta_line = (
        f"Created: {notebook_detail.get('created_at') or 'Unknown'} · "
        f"Conversations: {len(chats_with_messages)} · "
        f"Attached Files: {len(sources)}"
    )
    sections.append(f'<div class="meta">{html.escape(meta_line)}</div>')

    if instructions:
        sections.append("<h2>Custom Instructions</h2>")
        sections.append(f'<div class="box">{_markdown_block_to_html(instructions)}</div>')

    sections.append("<h2>Attached Files</h2>")
    if sources:
        items_html = "".join(
            f"<li>{html.escape(str(src.get('display_name') or src.get('filename') or src.get('name') or 'Untitled file'))}</li>"
            for src in sources
        )
        sections.append(f"<ul>{items_html}</ul>")
    else:
        sections.append("<p><em>No files attached.</em></p>")

    sections.append("<h2>Conversations</h2>")
    if not chats_with_messages:
        sections.append("<p><em>No conversations in this notebook yet.</em></p>")
    else:
        for conv, msgs in chats_with_messages:
            chat_title = str(conv.get("title") or "New Conversation").strip() or "New Conversation"
            sections.append(
                f'<h3 dir="{_detect_dir(chat_title)}">{html.escape(chat_title)}</h3>'
            )
            sections.append(_render_turns_html(msgs))

    return _render_print_ready_html(name, "\n".join(sections), pdf_mode=pdf_mode)
