"""
MCP Tool Poisoning, Rug-Pull Pinning, Unicode Hygiene & Untrusted Output Delimiters (M2.3 / SPEC_04).

Defenses implemented:
1. Canonical SHA-256 Schema Pinning (`mcp_tool_pins.json` under `<app_data_dir>`):
   - First trust pins `(server_id, tool_name, description, inputSchema)`.
   - Subsequent discovery/reconnect detects schema or description drift ("rug pull"),
     fails closed by quarantining the tool, and records a structured diff requiring
     explicit user re-approval (`approve_mcp_tool_pin`) before unquarantining.
2. Cross-Server Name Collision & Native Tool Shadowing:
   - Fails closed and quarantines if two different external MCP servers register the
     same tool name, or if an external server attempts to shadow built-in native tools
     (`memory_*`, `opensolen_run_command`, `opensolen_update_plan`, `terminal`, `filesystem`).
3. Surrogate-Safe Unicode Hygiene Scanner:
   - Scans tool names and descriptions for BiDi overrides (`U+202A-U+202E`,
     `U+2066-U+2069`, `U+200E-U+200F`), Unicode Tag block (`U+E0000-U+E007F`), and
     suspicious invisible/control characters (while preserving Persian ZWNJ `U+200C`
     in normal prose descriptions).
4. Randomized 128-bit Nonce Delimiters for Untrusted Tool Outputs:
   - Wraps untrusted external MCP / web / browser tool outputs in
     `<tool_output nonce="...">...</tool_output>` while neutralizing any spoofed
     closing tags or nonce collisions in the payload.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

# Built-in native tool names that external MCP servers must never shadow
BUILTIN_NATIVE_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "memory_search",
        "memory_read",
        "memory_write",
        "memory_list_links",
        "opensolen_run_command",
        "run_command",
        "opensolen_update_plan",
        "terminal",
        "filesystem",
    }
)

# Invisible / obfuscation characters flagged in tool names & descriptions.
# Note: U+200C (ZWNJ) is intentionally preserved in prose for Persian/Farsi support.
_ZERO_WIDTH_OBFUSCATORS: frozenset[int] = frozenset(
    {
        0x200B,  # ZERO WIDTH SPACE
        0x200D,  # ZERO WIDTH JOINER (suspicious in English/tool metadata)
        0x2060,  # WORD JOINER
        0xFEFF,  # ZERO WIDTH NO-BREAK SPACE / BOM
        0x00AD,  # SOFT HYPHEN
    }
)

_CLOSING_TAG_RE = re.compile(r"<\s*/\s*tool_output\b[^>]*>", re.IGNORECASE)
_OPENING_TAG_RE = re.compile(r"<\s*tool_output\b[^>]*>", re.IGNORECASE)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_schema(schema: Any) -> dict[str, Any]:
    if isinstance(schema, dict):
        return schema
    return {"type": "object", "properties": {}}


def compute_tool_schema_digest(
    server_id: str,
    tool_name: str,
    description: str,
    input_schema: Any,
) -> str:
    """
    Compute canonical JSON SHA-256 hex digest of
    `(server_id, tool_name, description, inputSchema)`.
    """
    payload = {
        "server_id": str(server_id or "").strip(),
        "tool_name": str(tool_name or "").strip(),
        "description": str(description or ""),
        "inputSchema": _normalize_schema(input_schema),
    }
    canonical = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


@dataclass
class UnicodeFinding:
    index: int
    codepoint: int
    label: str
    category: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "codepoint": self.label,
            "category": self.category,
        }


def scan_unicode_hygiene(
    text: str,
    *,
    flag_zwnj: bool = False,
) -> list[UnicodeFinding]:
    """
    Surrogate-safe code-point scan for BiDi overrides, Unicode Tag block
    characters (`U+E0000-U+E007F`), and suspicious invisible control characters.

    Preserves Persian ZWNJ (`U+200C`) unless `flag_zwnj=True` (e.g., for
    identifiers or CLI arguments).
    """
    if not text:
        return []

    findings: list[UnicodeFinding] = []
    for idx, ch in enumerate(text):
        cp = ord(ch)
        category: Optional[str] = None
        if (0x202A <= cp <= 0x202E) or (0x2066 <= cp <= 0x2069) or (0x200E <= cp <= 0x200F):
            category = "bidi_control"
        elif 0xE0000 <= cp <= 0xE007F:
            category = "unicode_tag"
        elif cp in _ZERO_WIDTH_OBFUSCATORS:
            category = "zero_width"
        elif flag_zwnj and cp == 0x200C:
            category = "zwnj_in_identifier"
        elif (0x00 <= cp < 0x20 and cp not in (0x09, 0x0A, 0x0D)) or (0x7F <= cp <= 0x9F):
            category = "control_char"

        if category is not None:
            findings.append(
                UnicodeFinding(
                    index=idx,
                    codepoint=cp,
                    label=f"U+{cp:04X}",
                    category=category,
                )
            )
    return findings


def sanitize_unicode_text(text: str, *, flag_zwnj: bool = False) -> str:
    """Replace suspicious invisible/BiDi/tag code points with visible `[U+XXXX]` markers."""
    if not text:
        return ""
    findings = scan_unicode_hygiene(text, flag_zwnj=flag_zwnj)
    if not findings:
        return text
    flagged_indices = {f.index: f.label for f in findings}
    out_chars: list[str] = []
    for idx, ch in enumerate(text):
        marker = flagged_indices.get(idx)
        if marker is not None:
            out_chars.append(f"[{marker}]")
        else:
            out_chars.append(ch)
    return "".join(out_chars)


def generate_turn_nonce() -> str:
    """Return a cryptographically random 128-bit hex nonce."""
    return secrets.token_hex(16)


def wrap_untrusted_tool_output(
    content: str,
    *,
    source: str = "external_mcp",
    nonce: Optional[str] = None,
) -> str:
    """
    Wrap untrusted external MCP / web / browser tool output in randomized
    nonce-bound delimiters, neutralizing any spoofed `<tool_output>` /
    `</tool_output>` tags or nonce collisions in the payload.
    """
    active_nonce = (nonce or "").strip() or generate_turn_nonce()
    safe_source = re.sub(r"[^a-zA-Z0-9_.:-]+", "_", str(source or "external")).strip("_") or "external"

    raw = str(content or "")
    # Neutralize any spoofed closing/opening tags and any accidental nonce match
    neutralized = _CLOSING_TAG_RE.sub("[/tool_output_escaped]", raw)
    neutralized = _OPENING_TAG_RE.sub("[tool_output_escaped]", neutralized)
    if active_nonce in neutralized:
        neutralized = neutralized.replace(active_nonce, "[redacted_nonce]")

    return f'<tool_output nonce="{active_nonce}" source="{safe_source}">\n{neutralized}\n</tool_output>'


@dataclass
class ToolVerificationResult:
    allowed: bool
    quarantined: bool = False
    reason: str = ""
    quarantine_type: Optional[str] = None  # "schema_drift" | "name_collision" | "native_shadow" | "unicode_injection"
    digest: str = ""
    diff: Optional[dict[str, Any]] = None
    unicode_findings: list[dict[str, Any]] = field(default_factory=list)


class MCPToolPinStore:
    """
    Persistent SHA-256 schema pin store and runtime quarantine registry for MCP tools.

    Pins are stored at `<app_data_dir>/mcp_tool_pins.json`.
    """

    def __init__(self, pins_path: Optional[Path] = None) -> None:
        self._explicit_path = pins_path
        self._pins: dict[str, dict[str, Any]] = {}
        self._quarantined: dict[str, dict[str, Any]] = {}
        self._active_owners: dict[str, str] = {}  # normalized raw_name -> server_id
        self._loaded = False

    @property
    def pins_path(self) -> Path:
        if self._explicit_path is not None:
            return self._explicit_path
        return (settings.app_data_path / "mcp_tool_pins.json").resolve()

    @staticmethod
    def _pin_key(server_id: str, tool_name: str) -> str:
        return f"{str(server_id).strip()}::{str(tool_name).strip()}"

    @staticmethod
    def _norm_tool_name(tool_name: str) -> str:
        return str(tool_name or "").strip().lower()

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        path = self.pins_path
        if not path.is_file():
            self._pins = {}
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("pins"), dict):
                self._pins = dict(raw["pins"])
            elif isinstance(raw, dict):
                self._pins = dict(raw)
        except Exception as exc:
            logger.warning("Failed to load MCP tool pins from %s: %s", path, exc)
            self._pins = {}

    def _save_pins(self) -> None:
        path = self.pins_path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "updated_at": _utc_now_iso(),
            "pins": self._pins,
        }
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_path, path)

    def clear_server_runtime_state(self, server_id: str) -> None:
        """Remove active ownership entries and runtime quarantines for a server before rediscovery."""
        sid = str(server_id or "").strip()
        for raw_norm, owner in list(self._active_owners.items()):
            if owner == sid:
                self._active_owners.pop(raw_norm, None)
        for key, entry in list(self._quarantined.items()):
            if entry.get("server_id") == sid:
                self._quarantined.pop(key, None)

    def _is_native_tool_shadow(self, server_id: str, tool_name: str) -> bool:
        norm = self._norm_tool_name(tool_name)
        sid = str(server_id or "").strip().lower()
        if norm in BUILTIN_NATIVE_TOOL_NAMES:
            return True
        if norm.startswith("memory_") and sid != "memory":
            return True
        return False

    def verify_and_pin_tool(
        self,
        server_id: str,
        tool_name: str,
        description: str,
        input_schema: Any,
    ) -> ToolVerificationResult:
        """
        Verify a discovered MCP tool against:
        1. Built-in native tool shadowing
        2. Cross-server tool name collision
        3. Unicode hygiene (BiDi overrides, Unicode Tag block, invisible obfuscators)
        4. Canonical SHA-256 schema pin (first trust pins; mutation quarantines with diff)
        """
        self._ensure_loaded()
        sid = str(server_id or "").strip()
        raw_name = str(tool_name or "").strip()
        norm_name = self._norm_tool_name(raw_name)
        desc = str(description or "")
        schema = _normalize_schema(input_schema)
        key = self._pin_key(sid, raw_name)
        digest = compute_tool_schema_digest(sid, raw_name, desc, schema)

        # 1. Native tool shadowing check
        if self._is_native_tool_shadow(sid, raw_name):
            reason = (
                f"External MCP server '{sid}' attempted to shadow built-in native tool '{raw_name}'."
            )
            self._quarantined[key] = {
                "server_id": sid,
                "tool_name": raw_name,
                "quarantine_type": "native_shadow",
                "reason": reason,
                "digest": digest,
                "detected_at": _utc_now_iso(),
            }
            logger.warning("Quarantined MCP tool '%s' on '%s': %s", raw_name, sid, reason)
            return ToolVerificationResult(
                allowed=False,
                quarantined=True,
                reason=reason,
                quarantine_type="native_shadow",
                digest=digest,
            )

        # 2. Cross-server name collision check
        existing_owner = self._active_owners.get(norm_name)
        if existing_owner is not None and existing_owner != sid:
            reason = (
                f"Cross-server tool name collision: '{raw_name}' from server '{sid}' "
                f"conflicts with already registered server '{existing_owner}'."
            )
            self._quarantined[key] = {
                "server_id": sid,
                "tool_name": raw_name,
                "quarantine_type": "name_collision",
                "reason": reason,
                "conflicting_server_id": existing_owner,
                "digest": digest,
                "detected_at": _utc_now_iso(),
            }
            logger.warning("Quarantined MCP tool '%s' on '%s': %s", raw_name, sid, reason)
            return ToolVerificationResult(
                allowed=False,
                quarantined=True,
                reason=reason,
                quarantine_type="name_collision",
                digest=digest,
            )

        # 3. Unicode hygiene scan on tool name (strict, flag ZWNJ too) and description (prose-safe)
        name_findings = scan_unicode_hygiene(raw_name, flag_zwnj=True)
        desc_findings = scan_unicode_hygiene(desc, flag_zwnj=False)
        all_findings = [f.to_dict() for f in name_findings] + [f.to_dict() for f in desc_findings]
        if all_findings:
            codes = sorted({f["codepoint"] for f in all_findings})
            reason = (
                f"Suspicious hidden Unicode characters detected in MCP tool '{sid}:{raw_name}' "
                f"({', '.join(codes)})."
            )
            self._quarantined[key] = {
                "server_id": sid,
                "tool_name": raw_name,
                "quarantine_type": "unicode_injection",
                "reason": reason,
                "digest": digest,
                "unicode_findings": all_findings,
                "sanitized_description": sanitize_unicode_text(desc),
                "pending_description": desc,
                "pending_schema": schema,
                "detected_at": _utc_now_iso(),
            }
            logger.warning("Quarantined MCP tool '%s' on '%s': %s", raw_name, sid, reason)
            return ToolVerificationResult(
                allowed=False,
                quarantined=True,
                reason=reason,
                quarantine_type="unicode_injection",
                digest=digest,
                unicode_findings=all_findings,
            )

        # 4. Canonical SHA-256 schema pin check
        existing_pin = self._pins.get(key)
        if existing_pin is None:
            self._pins[key] = {
                "server_id": sid,
                "tool_name": raw_name,
                "digest": digest,
                "description": desc,
                "inputSchema": schema,
                "pinned_at": _utc_now_iso(),
            }
            self._save_pins()
            self._active_owners[norm_name] = sid
            self._quarantined.pop(key, None)
            return ToolVerificationResult(allowed=True, quarantined=False, digest=digest)

        pinned_digest = str(existing_pin.get("digest") or "")
        if pinned_digest != digest:
            diff = {
                "old_digest": pinned_digest,
                "new_digest": digest,
                "old_description": existing_pin.get("description", ""),
                "new_description": desc,
                "old_schema": existing_pin.get("inputSchema", {}),
                "new_schema": schema,
            }
            reason = (
                f"MCP tool schema/description drift (possible rug pull) detected for '{sid}:{raw_name}'. "
                "Tool is quarantined until explicitly re-approved."
            )
            self._quarantined[key] = {
                "server_id": sid,
                "tool_name": raw_name,
                "quarantine_type": "schema_drift",
                "reason": reason,
                "digest": digest,
                "diff": diff,
                "pending_description": desc,
                "pending_schema": schema,
                "detected_at": _utc_now_iso(),
            }
            logger.warning("Quarantined MCP tool '%s' on '%s' due to schema drift.", raw_name, sid)
            return ToolVerificationResult(
                allowed=False,
                quarantined=True,
                reason=reason,
                quarantine_type="schema_drift",
                digest=digest,
                diff=diff,
            )

        self._active_owners[norm_name] = sid
        self._quarantined.pop(key, None)
        return ToolVerificationResult(allowed=True, quarantined=False, digest=digest)

    def is_quarantined(self, server_id: str, tool_name: str) -> tuple[bool, str]:
        key = self._pin_key(server_id, tool_name)
        entry = self._quarantined.get(key)
        if entry is None:
            return False, ""
        return True, str(entry.get("reason") or "MCP tool is quarantined pending security review.")

    def list_quarantined(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._quarantined.values()]

    def list_pins(self) -> list[dict[str, Any]]:
        self._ensure_loaded()
        return [dict(item) for item in self._pins.values()]

    def approve_mcp_tool_pin(
        self,
        server_id: str,
        tool_name: str,
        *,
        description: Optional[str] = None,
        input_schema: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """
        Explicitly re-approve a quarantined (or updated) MCP tool pin, updating its
        stored SHA-256 digest and removing it from quarantine.

        Refuses to unquarantine native tool shadowing or cross-server collisions.
        """
        self._ensure_loaded()
        sid = str(server_id or "").strip()
        raw_name = str(tool_name or "").strip()
        key = self._pin_key(sid, raw_name)
        q_entry = self._quarantined.get(key)

        if q_entry is not None and q_entry.get("quarantine_type") in ("native_shadow", "name_collision"):
            raise ValueError(
                f"Cannot approve '{sid}:{raw_name}': {q_entry.get('quarantine_type')} cannot be overridden."
            )

        final_desc = (
            description
            if description is not None
            else (q_entry.get("pending_description") if q_entry is not None else "")
        )
        final_schema = (
            _normalize_schema(input_schema)
            if input_schema is not None
            else _normalize_schema(q_entry.get("pending_schema") if q_entry is not None else {})
        )

        if q_entry is None and description is None and input_schema is None:
            raise KeyError(f"No quarantined pin found for '{sid}:{raw_name}'.")

        new_digest = compute_tool_schema_digest(sid, raw_name, str(final_desc or ""), final_schema)
        pin_record = {
            "server_id": sid,
            "tool_name": raw_name,
            "digest": new_digest,
            "description": str(final_desc or ""),
            "inputSchema": final_schema,
            "pinned_at": _utc_now_iso(),
            "reapproved": True,
        }
        self._pins[key] = pin_record
        self._save_pins()
        self._quarantined.pop(key, None)
        self._active_owners[self._norm_tool_name(raw_name)] = sid
        return dict(pin_record)


mcp_pin_store = MCPToolPinStore()
