"""Permissive tiered PDF & text extraction for OpenSolen RAG ingestion.

Tier 1: Lazy-imported `pypdfium2` (Apache-2.0 / BSD-3-Clause) — fast default extractor.
Tier 2: Lazy-imported `pdfplumber` (MIT) — fallback for pages with complex tabular
        layouts or broken/reversed geometric Persian/Arabic RTL text extraction.

Neither `pypdfium2` nor `pdfplumber` is imported at module import time so FastAPI
cold-start latency and baseline memory stay minimal.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import re
import time
from typing import Any

from app.services.knowledge.exceptions import DocumentProcessingError

logger = logging.getLogger("opensolen.knowledge.pdf_reader")

DEFAULT_MAX_PAGES = 250
DEFAULT_MAX_CHARS = 1_500_000
DEFAULT_TIMEOUT_SECONDS = 30.0

_RTL_BASE_RE = re.compile(r"[\u0600-\u06FF]")
_RTL_PRESENTATION_RE = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]")
_MULTI_SPACE_GAP_RE = re.compile(r"[^\s]{1,}\s{3,}[^\s]{1,}")


def clean_text(text: str) -> str:
    """Normalize extracted document text before chunking."""
    text = text.replace("\r", "")
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _needs_pdfplumber_fallback(raw_text: str) -> bool:
    """
    Heuristic detector for pages that benefit from `pdfplumber` Tier 2 fallback:
      1. Complex tabular layout (multiple lines with wide column spacing or tab-like runs).
      2. Broken/reversed geometric Persian/Arabic RTL extraction (presentation-form glyphs
         or excessive 1-2 character isolated RTL fragments).
    """
    if not raw_text or not raw_text.strip():
        return False

    # 1. Check for broken/reversed Persian/Arabic RTL extraction
    rtl_chars = len(_RTL_BASE_RE.findall(raw_text))
    rtl_presentation_chars = len(_RTL_PRESENTATION_RE.findall(raw_text))
    if rtl_presentation_chars >= 4:
        return True
    if rtl_chars >= 12:
        tokens = [t for t in re.split(r"\s+", raw_text.strip()) if _RTL_BASE_RE.search(t)]
        if len(tokens) >= 6:
            short_tokens = sum(1 for t in tokens if len(t) <= 2)
            if (short_tokens / len(tokens)) >= 0.55:
                return True

    # 2. Check for complex tabular layout (wide multi-column spacing across multiple lines)
    lines = [ln for ln in raw_text.splitlines() if ln.strip()]
    if len(lines) >= 3:
        tabular_lines = sum(
            1 for ln in lines if ("\t" in ln or bool(_MULTI_SPACE_GAP_RE.search(ln)))
        )
        if tabular_lines >= 3 and (tabular_lines / len(lines)) >= 0.35:
            return True

    return False


def _format_tables_markdown(tables: list[list[list[str | None]]]) -> str:
    """Format pdfplumber-extracted tables into clean, searchable Markdown rows."""
    blocks: list[str] = []
    for table in tables:
        rows: list[str] = []
        for row in table or []:
            if not row:
                continue
            cells = [re.sub(r"\s+", " ", (cell or "")).strip() for cell in row]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            blocks.append("\n".join(rows))
    return "\n\n".join(blocks)


def _extract_page_with_pdfplumber(plumber_doc: Any, page_index: int) -> str:
    """Extract layout-aware text and tables for a single 0-based page via pdfplumber."""
    page = plumber_doc.pages[page_index]
    parts: list[str] = []

    try:
        tables = page.extract_tables() or []
    except Exception:
        tables = []

    table_md = _format_tables_markdown(tables)
    try:
        text = page.extract_text(layout=True) or page.extract_text() or ""
    except Exception:
        text = page.extract_text() or ""

    if text.strip():
        parts.append(text.strip())
    if table_md and table_md not in text:
        parts.append(table_md)

    return "\n\n".join(parts)


def read_pdf(
    file_path: str,
    *,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_chars: int = DEFAULT_MAX_CHARS,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """
    Read a PDF file with lazy-imported `pypdfium2` (Tier 1) and lazy `pdfplumber`
    fallback (Tier 2) for tabular or broken RTL pages, enforcing page, character,
    and wall-clock timeout ceilings.
    """
    import pypdfium2 as pdfium  # Lazy import to preserve cold-start budget

    safe_max_pages = max(1, int(max_pages))
    safe_max_chars = max(100, int(max_chars))
    safe_timeout = max(0.05, float(timeout_seconds))
    deadline = time.monotonic() + safe_timeout

    document = pdfium.PdfDocument(file_path)
    plumber_doc: Any = None
    pages: list[dict[str, Any]] = []
    full_parts: list[str] = []
    fallback_pages: list[int] = []
    total_chars = 0
    truncated = False

    try:
        page_count = len(document)
        if page_count > safe_max_pages:
            raise DocumentProcessingError(
                f"PDF exceeds maximum allowed page limit ({page_count} > {safe_max_pages})."
            )

        for page_index in range(page_count):
            if time.monotonic() > deadline:
                raise DocumentProcessingError(
                    f"PDF extraction timed out after {safe_timeout:.1f}s."
                )

            page = document[page_index]
            raw_text = ""
            try:
                textpage = page.get_textpage()
                try:
                    raw_text = textpage.get_text_range() or ""
                finally:
                    textpage.close()
            finally:
                page.close()

            chosen_raw = raw_text
            if _needs_pdfplumber_fallback(raw_text):
                try:
                    if plumber_doc is None:
                        import pdfplumber  # Lazy import only when Tier 2 is triggered

                        plumber_doc = pdfplumber.open(file_path)
                    plumber_text = _extract_page_with_pdfplumber(plumber_doc, page_index)
                    if plumber_text.strip():
                        chosen_raw = plumber_text
                        fallback_pages.append(page_index + 1)
                except Exception as exc:
                    logger.debug(
                        "pdfplumber fallback failed on page %d of %s: %s",
                        page_index + 1,
                        file_path,
                        exc,
                    )

            page_text = clean_text(chosen_raw)
            if not page_text:
                continue

            remaining = safe_max_chars - total_chars
            if remaining <= 0:
                truncated = True
                break

            if len(page_text) > remaining:
                page_text = page_text[:remaining].rstrip()
                truncated = True

            if page_text:
                pages.append({"page": page_index + 1, "text": page_text})
                full_parts.append(page_text)
                total_chars += len(page_text)

            if truncated:
                break
    finally:
        if plumber_doc is not None:
            try:
                plumber_doc.close()
            except Exception:
                pass
        try:
            document.close()
        except Exception:
            pass

    return {
        "page_count": page_count,
        "text": "\n\n".join(full_parts),
        "pages": pages,
        "fallback_pages": fallback_pages,
        "truncated": truncated,
    }


async def aread_pdf(
    file_path: str,
    *,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_chars: int = DEFAULT_MAX_CHARS,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Async off-loop PDF reader backed by `asyncio.to_thread` with hard timeout."""
    safe_timeout = max(0.05, float(timeout_seconds))
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(
                read_pdf,
                file_path,
                max_pages=max_pages,
                max_chars=max_chars,
                timeout_seconds=safe_timeout,
            ),
            timeout=safe_timeout + 1.0,
        )
    except asyncio.TimeoutError as exc:
        raise DocumentProcessingError(
            f"PDF extraction timed out after {safe_timeout:.1f}s."
        ) from exc


def read_text_file(file_path: str) -> dict[str, Any]:
    """
    Read a plain-text or Markdown document as a single-page source.
    """
    raw = Path(file_path).read_text(encoding="utf-8", errors="replace")
    cleaned = clean_text(raw)
    pages = [{"page": 1, "text": cleaned}] if cleaned else []
    return {
        "page_count": 1,
        "text": cleaned,
        "pages": pages,
    }
