"""
YAML frontmatter parser, RFC 9562 UUIDv7 generator, and lossless Markdown renderer.

Preserves all unknown user frontmatter keys in `custom_meta` so agent edits never
strip user properties. Supports Basic Memory `created`/`modified` aliases and
`bm_parse_semantics: false` (graph-silent indexing).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import os
from pathlib import Path
import re
import time
from typing import Any

import yaml

STANDARD_FRONTMATTER_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "title",
        "permalink",
        "type",
        "notebook",
        "tags",
        "aliases",
        "created_at",
        "updated_at",
        "created",
        "modified",
    }
)

_FRONTMATTER_RE = re.compile(
    r"\A\ufeff?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL,
)
_EMPTY_FRONTMATTER_RE = re.compile(
    r"\A\ufeff?---[ \t]*\r?\n---[ \t]*(?:\r?\n|\Z)",
)
_H1_RE = re.compile(r"^[ \t]*#[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)
_SLUG_RE = re.compile(r"[^0-9a-zA-Z\u0600-\u06FF\u200C]+")


def generate_uuidv7() -> str:
    """Generate a compliant RFC 9562 UUIDv7 string."""
    unix_ms = int(time.time() * 1000) & 0xFFFFFFFFFFFF
    rand_bytes = os.urandom(10)
    rand_a = int.from_bytes(rand_bytes[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand_bytes[2:], "big") & 0x3FFFFFFFFFFFFFFF

    value = (
        (unix_ms << 80)
        | (0x7 << 76)
        | (rand_a << 64)
        | (0x2 << 62)
        | rand_b
    )
    h = f"{value:032x}"
    return f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


def utc_now_iso_z() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def coerce_iso_utc(value: Any, fallback: str | None = None) -> str:
    """Coerce YAML date/datetime or ISO string into an ISO-8601 UTC string ending in `Z`."""
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return f"{value.isoformat()}T00:00:00Z"
    if isinstance(value, str):
        raw = value.strip()
        if raw:
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                return raw
    return fallback if fallback is not None else utc_now_iso_z()


def _coerce_json_safe(obj: Any) -> Any:
    """Recursively convert YAML date/datetime/set objects into JSON-serializable values."""
    if isinstance(obj, datetime):
        return coerce_iso_utc(obj)
    if isinstance(obj, date):
        return coerce_iso_utc(obj)
    if isinstance(obj, dict):
        return {str(k): _coerce_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_coerce_json_safe(v) for v in obj]
    return obj


def _coerce_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple, set)):
        items = [str(item).strip() for item in value if str(item).strip()]
    else:
        return []

    deduped: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item not in seen:
            seen.add(item)
            deduped.append(item)
    return deduped


def derive_permalink(rel_path: str, title: str = "", notebook: str = "") -> str:
    """Derive a stable permalink slug from a relative `.md` path or title/notebook."""
    cleaned = (rel_path or "").strip().replace("\\", "/").lstrip("/")
    if cleaned:
        if cleaned.lower().endswith(".md"):
            cleaned = cleaned[:-3]
        parts = [p.strip() for p in cleaned.split("/") if p.strip()]
        if parts:
            slug_parts = [_SLUG_RE.sub("-", p).strip("-").lower() or "note" for p in parts]
            return "/".join(slug_parts)

    slug = _SLUG_RE.sub("-", (title or "").strip()).strip("-").lower() or "note"
    nb = _SLUG_RE.sub("-", (notebook or "").strip()).strip("-").lower()
    if nb:
        return f"notebooks/{nb}/{slug}"
    return slug


def _infer_notebook_from_rel_path(rel_path: str) -> str:
    cleaned = (rel_path or "").strip().replace("\\", "/").lstrip("/")
    parts = [p for p in cleaned.split("/") if p]
    if len(parts) >= 2 and parts[0].lower() == "notebooks":
        return parts[1].strip()
    return ""


def _infer_title(body_md: str, rel_path: str) -> str:
    m = _H1_RE.search(body_md or "")
    if m:
        heading = m.group(1).strip()
        if heading:
            return heading
    if rel_path:
        stem = Path(rel_path).stem.replace("-", " ").replace("_", " ").strip()
        if stem:
            return stem
    return "Untitled Note"


@dataclass
class ParsedNote:
    id: str
    title: str
    permalink: str
    note_type: str
    notebook: str
    tags: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    parse_semantics: bool = True
    custom_meta: dict[str, Any] = field(default_factory=dict)
    body_md: str = ""
    had_frontmatter: bool = False


def split_frontmatter(raw_md: str) -> tuple[dict[str, Any], str, bool]:
    """
    Split leading YAML frontmatter from Markdown body using `yaml.safe_load`.
    Returns `(meta_dict, body_md, had_frontmatter)`.
    """
    text = raw_md or ""
    if _EMPTY_FRONTMATTER_RE.match(text):
        m = _EMPTY_FRONTMATTER_RE.match(text)
        assert m is not None
        return {}, text[m.end() :], True

    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text, False

    yaml_block = match.group(1)
    body = text[match.end() :]
    try:
        loaded = yaml.safe_load(yaml_block)
        meta = loaded if isinstance(loaded, dict) else {}
    except yaml.YAMLError:
        meta = {}
    return meta, body, True


def parse_frontmatter(
    raw_md: str,
    *,
    rel_path: str = "",
    default_notebook: str = "",
    fallback_timestamp: str | None = None,
) -> ParsedNote:
    """Parse Markdown frontmatter + body into a normalized `ParsedNote`."""
    meta, body_md, had_fm = split_frontmatter(raw_md)
    now_iso = fallback_timestamp or utc_now_iso_z()

    note_id = str(meta.get("id") or "").strip() or generate_uuidv7()
    title = str(meta.get("title") or "").strip() or _infer_title(body_md, rel_path)

    notebook = str(meta.get("notebook") or "").strip()
    if not notebook:
        notebook = _infer_notebook_from_rel_path(rel_path) or default_notebook.strip()

    raw_permalink = str(meta.get("permalink") or "").strip().lstrip("/")
    permalink = raw_permalink or derive_permalink(rel_path, title=title, notebook=notebook)

    note_type = str(meta.get("type") or "note").strip() or "note"

    raw_tags = _coerce_str_list(meta.get("tags"))
    tags = [t.lstrip("#").strip() for t in raw_tags if t.lstrip("#").strip()]
    aliases = _coerce_str_list(meta.get("aliases"))

    raw_created = meta.get("created_at") if "created_at" in meta else meta.get("created")
    raw_updated = meta.get("updated_at") if "updated_at" in meta else meta.get("modified")
    created_at = coerce_iso_utc(raw_created, fallback=now_iso)
    updated_at = coerce_iso_utc(raw_updated, fallback=created_at)

    raw_parse_sem = meta.get("bm_parse_semantics", True)
    if isinstance(raw_parse_sem, bool):
        parse_semantics = raw_parse_sem
    elif isinstance(raw_parse_sem, str):
        parse_semantics = raw_parse_sem.strip().lower() not in ("false", "0", "no", "off")
    else:
        parse_semantics = bool(raw_parse_sem)

    custom_meta: dict[str, Any] = {}
    for k, v in meta.items():
        key = str(k)
        if key not in STANDARD_FRONTMATTER_KEYS:
            custom_meta[key] = _coerce_json_safe(v)

    return ParsedNote(
        id=note_id,
        title=title,
        permalink=permalink,
        note_type=note_type,
        notebook=notebook,
        tags=tags,
        aliases=aliases,
        created_at=created_at,
        updated_at=updated_at,
        parse_semantics=parse_semantics,
        custom_meta=custom_meta,
        body_md=body_md,
        had_frontmatter=had_fm,
    )


def render_markdown(
    *,
    note_id: str,
    title: str,
    permalink: str,
    body_md: str,
    note_type: str = "note",
    notebook: str = "",
    tags: list[str] | None = None,
    aliases: list[str] | None = None,
    created_at: str | None = None,
    updated_at: str | None = None,
    custom_meta: dict[str, Any] | None = None,
) -> str:
    """
    Serialize a note with clean YAML frontmatter while preserving any custom
    user properties in `custom_meta`.
    """
    now_iso = utc_now_iso_z()
    fm: dict[str, Any] = {
        "id": note_id or generate_uuidv7(),
        "title": title,
        "permalink": permalink,
        "type": note_type or "note",
    }
    if notebook:
        fm["notebook"] = notebook
    if tags:
        fm["tags"] = list(tags)
    if aliases:
        fm["aliases"] = list(aliases)
    fm["created_at"] = coerce_iso_utc(created_at, fallback=now_iso)
    fm["updated_at"] = coerce_iso_utc(updated_at, fallback=now_iso)

    if custom_meta:
        for k, v in custom_meta.items():
            if k not in STANDARD_FRONTMATTER_KEYS:
                fm[k] = _coerce_json_safe(v)

    yaml_text = yaml.safe_dump(
        fm,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    ).strip()
    clean_body = (body_md or "").lstrip("\r\n")
    if clean_body:
        return f"---\n{yaml_text}\n---\n\n{clean_body.rstrip()}\n"
    return f"---\n{yaml_text}\n---\n"
