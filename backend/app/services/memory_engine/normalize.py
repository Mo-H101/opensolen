"""
Persian, Arabic, and English text normalization for SQLite FTS5 indexing & querying.

Rules (SPEC_06):
- Raw ZWNJ (U+200C) is preserved untouched on disk and in `notes.body_md`.
- FTS5 `notes_fts` omits U+200C from `tokenchars` (`unicode61 remove_diacritics 2`)
  and Python pre-normalization converts U+200C to a space so queries with ZWNJ
  (`می‌روم`) and space (`می روم`) match both forms seamlessly.
- Normalizes to Unicode NFC, unifies Arabic ي/ى/ك -> Persian ی/ک, normalizes ۀ/ة -> ه,
  strips tatweel (U+0640) and Arabic/Persian combining marks ([\\u064B-\\u065F\\u0670]),
  and folds Arabic-Indic (٠-٩) and Extended Persian (۰-۹) digits to ASCII 0-9.
"""

from __future__ import annotations

import re
import unicodedata

_ARABIC_PERSIAN_TRANS = str.maketrans(
    {
        "\u064a": "\u06cc",  # Arabic ي -> Persian ی
        "\u0649": "\u06cc",  # Arabic ى (Alef Maksura) -> Persian ی
        "\u0643": "\u06a9",  # Arabic ك -> Persian ک
        "\u06c0": "\u0647",  # Persian ۀ -> ه
        "\u0629": "\u0647",  # Arabic ة -> ه
        "\u0640": "",        # Tatweel / Kashida -> strip
        "\u200c": " ",       # ZWNJ -> space for FTS5 indexing & querying only
        # Arabic-Indic digits ٠-٩ -> ASCII 0-9
        "\u0660": "0",
        "\u0661": "1",
        "\u0662": "2",
        "\u0663": "3",
        "\u0664": "4",
        "\u0665": "5",
        "\u0666": "6",
        "\u0667": "7",
        "\u0668": "8",
        "\u0669": "9",
        # Extended Persian digits ۰-۹ -> ASCII 0-9
        "\u06f0": "0",
        "\u06f1": "1",
        "\u06f2": "2",
        "\u06f3": "3",
        "\u06f4": "4",
        "\u06f5": "5",
        "\u06f6": "6",
        "\u06f7": "7",
        "\u06f8": "8",
        "\u06f9": "9",
    }
)

_COMBINING_MARKS_RE = re.compile(r"[\u064B-\u065F\u0670]")
_WHITESPACE_RE = re.compile(r"\s+")
_FTS_TOKEN_RE = re.compile(r"[0-9A-Za-z_\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]+")


def normalize_for_fts(text: str) -> str:
    """Normalize text for `notes_fts` indexing and query matching."""
    if not text:
        return ""
    nfc = unicodedata.normalize("NFC", str(text))
    stripped = _COMBINING_MARKS_RE.sub("", nfc)
    translated = stripped.translate(_ARABIC_PERSIAN_TRANS)
    return _WHITESPACE_RE.sub(" ", translated).strip()


def build_fts5_query(raw_query: str) -> str:
    """
    Build a safe FTS5 MATCH expression from user input.
    Tokenizes normalized text and quotes each term to prevent FTS5 syntax errors.
    """
    normalized = normalize_for_fts(raw_query)
    if not normalized:
        return ""
    tokens = _FTS_TOKEN_RE.findall(normalized)
    if not tokens:
        return ""
    # Deduplicate while preserving order; quote each token safely
    seen: set[str] = set()
    terms: list[str] = []
    for tok in tokens:
        low = tok.lower()
        if low in seen:
            continue
        seen.add(low)
        escaped = tok.replace('"', '""')
        terms.append(f'"{escaped}"')
    return " ".join(terms)
