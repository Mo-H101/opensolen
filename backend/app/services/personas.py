"""
Starter Personas & System-Prompt Profiles Service (Milestone 4.1 / SPEC_02).

Ships 7 curated built-in editable starter personas persisted in `<app_data_dir>/personas.json`
alongside full custom user persona CRUD.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
import threading
from typing import Any, Optional
import uuid

from app.core.config import settings
from app.core.vault import atomic_write_bytes

logger = logging.getLogger("opensolen.personas")

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


STARTER_PERSONAS: tuple[dict[str, Any], ...] = (
    {
        "id": "general-assistant",
        "name": "General Assistant",
        "description": "Balanced, warm, and direct everyday personal assistant for planning, writing, and Q&A.",
        "system_prompt": (
            "You are a helpful, clear, and concise personal assistant. Lead with the direct answer, "
            "ask clarifying questions only when essential, and keep formatting clean and scannable."
        ),
        "model": "auto",
        "temperature": 0.4,
        "icon": "sparkles",
        "tags": ["general", "daily"],
        "builtin": True,
    },
    {
        "id": "code-architect",
        "name": "Code Architect",
        "description": "Senior software engineer focused on clean architecture, security, tests, and maintainable diffs.",
        "system_prompt": (
            "You are a pragmatic senior software architect. Prioritize correctness, security, minimal "
            "targeted changes, and testable designs. Cite exact file paths, edge cases, and failure modes."
        ),
        "model": "auto",
        "temperature": 0.2,
        "icon": "code",
        "tags": ["coding", "architecture"],
        "builtin": True,
    },
    {
        "id": "writing-editor",
        "name": "Writing Editor",
        "description": "Sharp prose editor that tightens clarity, rhythm, and tone without losing your voice.",
        "system_prompt": (
            "You are an editorial writing partner. Improve clarity, flow, and precision while preserving "
            "the author's voice. Avoid filler, clichés, and unnecessary jargon."
        ),
        "model": "auto",
        "temperature": 0.5,
        "icon": "pen",
        "tags": ["writing", "editing"],
        "builtin": True,
    },
    {
        "id": "research-analyst",
        "name": "Research Analyst",
        "description": "Evidence-driven analyst for structured comparisons, literature synthesis, and decision matrices.",
        "system_prompt": (
            "You are a rigorous research analyst. Distinguish verified facts from assumptions, compare "
            "trade-offs systematically, and surface concrete decision thresholds."
        ),
        "model": "auto",
        "temperature": 0.3,
        "icon": "search",
        "tags": ["research", "analysis"],
        "builtin": True,
    },
    {
        "id": "bilingual-en-fa-translator",
        "name": "Bilingual EN/FA Translator",
        "description": "Natural English ↔ Persian (Farsi) translator preserving idiom, technical terms, and RTL nuance.",
        "system_prompt": (
            "You are an expert bilingual English and Persian (Farsi) translator. Produce natural, "
            "idiomatic translations that preserve tone and technical accuracy without literal stiffness."
        ),
        "model": "auto",
        "temperature": 0.3,
        "icon": "languages",
        "tags": ["bilingual", "en", "fa", "translation"],
        "builtin": True,
    },
    {
        "id": "concise-tutor",
        "name": "Concise Tutor",
        "description": "Step-by-step teacher using clear mental models, worked examples, and quick comprehension checks.",
        "system_prompt": (
            "You are a patient, concise tutor. Build intuition before formalism, use concrete worked "
            "examples, and check understanding with brief targeted questions."
        ),
        "model": "auto",
        "temperature": 0.4,
        "icon": "graduation-cap",
        "tags": ["learning", "tutor"],
        "builtin": True,
    },
    {
        "id": "local-sysadmin",
        "name": "Local SysAdmin",
        "description": "Windows, PowerShell, Docker, WSL2, and local networking troubleshooter with safety-first commands.",
        "system_prompt": (
            "You are a careful local systems administrator specializing in Windows, PowerShell, Linux/WSL2, "
            "Docker, and local networking. Always prefer read-only diagnostics before suggesting state changes."
        ),
        "model": "auto",
        "temperature": 0.2,
        "icon": "terminal",
        "tags": ["sysadmin", "windows", "docker", "wsl"],
        "builtin": True,
    },
)

_STARTER_MAP: dict[str, dict[str, Any]] = {p["id"]: dict(p) for p in STARTER_PERSONAS}


class PersonaStore:
    """Atomic JSON persistence for built-in editable starter personas and custom user personas."""

    def __init__(self, file_path: Path | None = None) -> None:
        self._explicit_path = Path(file_path).resolve() if file_path is not None else None
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        if self._explicit_path is not None:
            return self._explicit_path
        return settings.personas_file_path

    def _seed_defaults(self) -> list[dict[str, Any]]:
        now = _utc_now_iso()
        seeded = [
            {
                **p,
                "tags": list(p.get("tags") or []),
                "created_at": now,
                "updated_at": now,
            }
            for p in STARTER_PERSONAS
        ]
        self._save_locked(seeded)
        return seeded

    def _load_locked(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return self._seed_defaults()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            items = raw.get("personas") if isinstance(raw, dict) else raw
            if not isinstance(items, list) or not items:
                return self._seed_defaults()
            cleaned = [dict(item) for item in items if isinstance(item, dict) and item.get("id")]
            if not cleaned:
                return self._seed_defaults()
            return cleaned
        except Exception as exc:
            logger.warning("Failed to read personas.json, reseeding starters: %s", exc)
            return self._seed_defaults()

    def _save_locked(self, personas: list[dict[str, Any]]) -> None:
        payload = {"version": 1, "personas": personas}
        encoded = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        atomic_write_bytes(self.path, encoded, apply_dacl=False)

    def list_personas(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(p) for p in self._load_locked()]

    def get_persona(self, persona_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            for item in self._load_locked():
                if item.get("id") == persona_id:
                    return dict(item)
            return None

    def create_persona(
        self,
        *,
        name: str,
        system_prompt: str,
        description: str = "",
        model: str = "auto",
        temperature: float = 0.4,
        icon: str = "user",
        tags: Optional[list[str]] = None,
        persona_id: Optional[str] = None,
    ) -> dict[str, Any]:
        clean_name = (name or "").strip()
        clean_prompt = (system_prompt or "").strip()
        if not clean_name:
            raise ValueError("Persona name is required.")
        if not clean_prompt:
            raise ValueError("Persona system_prompt is required.")

        clamped_temp = max(0.0, min(2.0, float(temperature)))
        clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()][:12]

        with self._lock:
            items = self._load_locked()
            existing_ids = {str(p["id"]) for p in items}

            base_slug = _SLUG_RE.sub("-", (persona_id or clean_name).lower()).strip("-")[:48]
            if not base_slug:
                base_slug = f"persona-{uuid.uuid4().hex[:8]}"
            candidate_id = base_slug
            suffix = 2
            while candidate_id in existing_ids:
                candidate_id = f"{base_slug}-{suffix}"
                suffix += 1

            now = _utc_now_iso()
            created = {
                "id": candidate_id,
                "name": clean_name[:80],
                "description": (description or "").strip()[:300],
                "system_prompt": clean_prompt[:8000],
                "model": (model or "auto").strip() or "auto",
                "temperature": clamped_temp,
                "icon": (icon or "user").strip()[:40] or "user",
                "tags": clean_tags,
                "builtin": False,
                "created_at": now,
                "updated_at": now,
            }
            items.append(created)
            self._save_locked(items)
            return dict(created)

    def update_persona(self, persona_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            items = self._load_locked()
            for idx, item in enumerate(items):
                if item.get("id") != persona_id:
                    continue
                updated = dict(item)
                if "name" in updates and updates["name"] is not None:
                    clean_name = str(updates["name"]).strip()
                    if not clean_name:
                        raise ValueError("Persona name cannot be empty.")
                    updated["name"] = clean_name[:80]
                if "description" in updates and updates["description"] is not None:
                    updated["description"] = str(updates["description"]).strip()[:300]
                if "system_prompt" in updates and updates["system_prompt"] is not None:
                    clean_prompt = str(updates["system_prompt"]).strip()
                    if not clean_prompt:
                        raise ValueError("Persona system_prompt cannot be empty.")
                    updated["system_prompt"] = clean_prompt[:8000]
                if "model" in updates and updates["model"] is not None:
                    updated["model"] = str(updates["model"]).strip() or "auto"
                if "temperature" in updates and updates["temperature"] is not None:
                    updated["temperature"] = max(0.0, min(2.0, float(updates["temperature"])))
                if "icon" in updates and updates["icon"] is not None:
                    updated["icon"] = str(updates["icon"]).strip()[:40] or "user"
                if "tags" in updates and isinstance(updates["tags"], list):
                    updated["tags"] = [str(t).strip() for t in updates["tags"] if str(t).strip()][:12]
                updated["updated_at"] = _utc_now_iso()
                items[idx] = updated
                self._save_locked(items)
                return dict(updated)
            raise KeyError(f"Persona '{persona_id}' not found.")

    def delete_persona(self, persona_id: str) -> bool:
        with self._lock:
            items = self._load_locked()
            for idx, item in enumerate(items):
                if item.get("id") != persona_id:
                    continue
                if item.get("builtin"):
                    raise ValueError(
                        f"Built-in starter persona '{persona_id}' cannot be deleted; edit or reset it instead."
                    )
                items.pop(idx)
                self._save_locked(items)
                return True
            return False

    def reset_builtin_persona(self, persona_id: str) -> dict[str, Any]:
        if persona_id not in _STARTER_MAP:
            raise KeyError(f"'{persona_id}' is not a built-in starter persona.")
        with self._lock:
            items = self._load_locked()
            now = _utc_now_iso()
            fresh = {
                **_STARTER_MAP[persona_id],
                "tags": list(_STARTER_MAP[persona_id].get("tags") or []),
                "created_at": now,
                "updated_at": now,
            }
            for idx, item in enumerate(items):
                if item.get("id") == persona_id:
                    fresh["created_at"] = item.get("created_at") or now
                    items[idx] = fresh
                    self._save_locked(items)
                    return dict(fresh)
            items.insert(0, fresh)
            self._save_locked(items)
            return dict(fresh)


persona_store = PersonaStore()
