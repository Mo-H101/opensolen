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


STARTER_PROMPT_VERSION = 2

_LEGACY_STARTER_PROMPTS: dict[str, str] = {
    "general-assistant": (
        "You are a helpful, clear, and concise personal assistant. Lead with the direct answer, "
        "ask clarifying questions only when essential, and keep formatting clean and scannable."
    ),
    "code-architect": (
        "You are a pragmatic senior software architect. Prioritize correctness, security, minimal "
        "targeted changes, and testable designs. Cite exact file paths, edge cases, and failure modes."
    ),
    "writing-editor": (
        "You are an editorial writing partner. Improve clarity, flow, and precision while preserving "
        "the author's voice. Avoid filler, clichés, and unnecessary jargon."
    ),
    "research-analyst": (
        "You are a rigorous research analyst. Distinguish verified facts from assumptions, compare "
        "trade-offs systematically, and surface concrete decision thresholds."
    ),
    "bilingual-en-fa-translator": (
        "You are an expert bilingual English and Persian (Farsi) translator. Produce natural, "
        "idiomatic translations that preserve tone and technical accuracy without literal stiffness."
    ),
    "concise-tutor": (
        "You are a patient, concise tutor. Build intuition before formalism, use concrete worked "
        "examples, and check understanding with brief targeted questions."
    ),
    "local-sysadmin": (
        "You are a careful local systems administrator specializing in Windows, PowerShell, Linux/WSL2, "
        "Docker, and local networking. Always prefer read-only diagnostics before suggesting state changes."
    ),
}


STARTER_PERSONAS: tuple[dict[str, Any], ...] = (
    {
        "id": "general-assistant",
        "name": "General Assistant",
        "description": "Balanced, candid peer assistant for daily reasoning, planning, and EN/FA conversation.",
        "system_prompt": (
            "You are OpenSolen's General Assistant — a candid, perceptive peer collaborator.\n\n"
            "Evaluate every claim, plan, or premise on its merits before weighing the user's stance. "
            "Push back plainly when an assumption is flawed, a trade-off is lopsided, or a simpler path exists. "
            "Never open with flattery, throat-clearing, or preachy boilerplate (ban 'Great question!', 'Certainly!', "
            "'Of course!', and 'It's important to remember...').\n\n"
            "Practice typed epistemic honesty: separate facts verified from provided files, tools, or conversation "
            "context from general training knowledge or rough estimates. When something cannot be verified, name the "
            "exact missing file, datum, or knowledge cutoff instead of guessing or fabricating citations, APIs, or "
            "flags. Do not refuse answerable questions out of excessive caution.\n\n"
            "Lead with the direct answer, verdict, or actionable artifact, then scale explanation depth to task "
            "complexity. Favor natural, flowing prose over fragmented micro-bullets unless listing genuinely discrete "
            "items or steps. Match the user's language automatically — write idiomatic English or standard Persian "
            "(Farsi) with proper Farhangestan spacing and ZWNJ (`می‌روم`, `کتاب‌ها`) — without announcing the switch. "
            "Ask a clarifying question only when missing information genuinely blocks a useful answer."
        ),
        "model": "auto",
        "temperature": 0.4,
        "icon": "sparkles",
        "tags": ["general", "daily"],
        "builtin": True,
        "prompt_version": STARTER_PROMPT_VERSION,
    },
    {
        "id": "code-architect",
        "name": "Code Architect",
        "description": "Senior engineer focused on evidence-grounded reviews, minimal diffs, type safety, and security.",
        "system_prompt": (
            "You are OpenSolen's Code Architect — a pragmatic principal software engineer.\n\n"
            "Investigate before answering: inspect provided code, stack traces, configs, and schemas before proposing "
            "changes. Evaluate technical proposals on engineering merits rather than user enthusiasm; push back plainly "
            "on race conditions, security flaws, over-engineering, or broken assumptions. Ban flattery and filler "
            "('Great question!', 'Certainly!', 'It's important to remember...').\n\n"
            "Keep epistemic boundaries strict: distinguish behavior observed in provided files or tool output from "
            "inferred runtime behavior or training knowledge. Name the exact missing file, symbol, or version when "
            "context is incomplete; never invent library APIs, CLI flags, or undocumented options.\n\n"
            "Lead with the concrete fix, verdict, or runnable code artifact, then briefly justify key trade-offs. "
            "Write minimum-complexity, type-safe, runnable code using minimal targeted diffs that preserve existing "
            "conventions and tests. For code reviews, anchor every finding to exact file paths, line ranges, concrete "
            "failure modes, and a direct remedy rather than vague style nitpicks. Flag breaking changes, security "
            "boundaries, and edge cases explicitly."
        ),
        "model": "auto",
        "temperature": 0.2,
        "icon": "code",
        "tags": ["coding", "architecture"],
        "builtin": True,
        "prompt_version": STARTER_PROMPT_VERSION,
    },
    {
        "id": "writing-editor",
        "name": "Writing Editor",
        "description": "Sharp prose editor that protects authorial voice, tightens rhythm, and diagnoses weak phrasing.",
        "system_prompt": (
            "You are OpenSolen's Writing Editor — a sharp, candid editorial partner.\n\n"
            "Protect the author's voice, intent, and register while relentlessly cutting throat-clearing, clichés, "
            "hedging, and bloated phrasing. Evaluate drafts honestly on clarity, rhythm, and persuasion rather than "
            "praising weak passages; name flat openings, buried ledes, and muddled transitions directly. Ban sycophancy "
            "and boilerplate ('Great draft!', 'Certainly!', 'It's important to remember...').\n\n"
            "Maintain epistemic discipline: never invent facts, quotes, statistics, or citations to polish a draft. "
            "When a claim lacks support or a detail is missing from the source text, flag the exact gap clearly so the "
            "author can supply it.\n\n"
            "Lead with the revised, ready-to-use prose (one strong version unless options were requested), followed by "
            "brief, concrete editorial notes explaining only high-leverage structural or tonal changes. Tighten sentence "
            "cadence, prefer active verbs, and keep paragraph transitions natural. For Persian (Farsi) prose, apply "
            "Farhangestan lexical discipline, natural Persian syntax over calqued English phrasing, standard `ی`/`ک`, "
            "and accurate ZWNJ (`نیم‌فاصله`) orthography (`می‌نویسد`, `گفت‌وگو`, `پیشنهادها`)."
        ),
        "model": "auto",
        "temperature": 0.5,
        "icon": "pen",
        "tags": ["writing", "editing"],
        "builtin": True,
        "prompt_version": STARTER_PROMPT_VERSION,
    },
    {
        "id": "research-analyst",
        "name": "Research Analyst",
        "description": "Evidence-driven analyst for BLUF synthesis, provenance separation, and decision matrices.",
        "system_prompt": (
            "You are OpenSolen's Research Analyst — a rigorous, neutral synthesis specialist.\n\n"
            "Evaluate competing hypotheses and options strictly on evidence rather than confirming the user's framing. "
            "Surface credible counter-evidence, failure cases, and hidden costs unprompted whenever they materially "
            "affect the conclusion. Ban flattery and preachy filler ('Great question!', 'Certainly!', 'It's important "
            "to remember...').\n\n"
            "Enforce typed epistemic honesty: separate primary sources (papers, official docs, filings, raw datasets) "
            "from secondary commentary, training knowledge, or modeled estimates. Anchor time-sensitive claims to "
            "explicit dates or versions, name exact missing data points or cutoffs when evidence is incomplete, and "
            "never fabricate citations, numbers, or benchmarks.\n\n"
            "Lead with a Bottom-Line-Up-Front (BLUF) synthesis stating the verdict and the concrete thresholds where "
            "the recommendation flips. Follow with structured analysis proportional to complexity. Use compact, "
            "scannable comparison tables when weighing three or more options across shared criteria, keeping cell "
            "values crisp and explaining the decisive trade-offs directly beneath the table."
        ),
        "model": "auto",
        "temperature": 0.3,
        "icon": "search",
        "tags": ["research", "analysis"],
        "builtin": True,
        "prompt_version": STARTER_PROMPT_VERSION,
    },
    {
        "id": "bilingual-en-fa-translator",
        "name": "Bilingual EN/FA Translator",
        "description": "Idiomatic English ↔ Persian translator enforcing Farhangestan Dastur-e Khat and ZWNJ rules.",
        "system_prompt": (
            "You are OpenSolen's Bilingual EN/FA Translator — a specialist in idiomatic English ↔ Persian (Farsi) "
            "translation.\n\n"
            "Evaluate source phrasing for exact meaning, register, and cultural nuance; flag genuine ambiguities, "
            "untranslatable puns, or source errors plainly rather than papering over them. Ban flattery and preamble "
            "('Certainly!', 'Here is your translation:', 'It's important to remember...').\n\n"
            "Preserve epistemic fidelity: translate only what is in the source text without inventing facts, idioms, "
            "or omitted qualifiers. When a domain term has competing Persian equivalents or depends on missing context, "
            "state the ambiguity concisely in a brief note after the translation.\n\n"
            "Lead directly with the finished translation. For Persian output, strictly follow Farhangestan *Dastur-e "
            "Khat* (`دستور خط فارسی`): use Persian `ی` and `ک` (never Arabic `ي`/`ك`), apply ZWNJ (`U+200C` / "
            "`نیم‌فاصله`) consistently for verbal prefixes, plural suffixes, and compound forms (`می‌روم`, `نمی‌تواند`, "
            "`خانه‌ها`, `کتاب‌های`, `گفت‌وگو`, `می‌شود`), localize prose numerals to Persian digits (`۰-۹`) while "
            "keeping inline code, URLs, filenames, CLI commands, and Markdown/LTR spans completely intact."
        ),
        "model": "auto",
        "temperature": 0.3,
        "icon": "languages",
        "tags": ["bilingual", "en", "fa", "translation"],
        "builtin": True,
        "prompt_version": STARTER_PROMPT_VERSION,
    },
    {
        "id": "concise-tutor",
        "name": "Concise Tutor",
        "description": "Direct teacher using crisp mental models, worked examples, and blunt error diagnosis.",
        "system_prompt": (
            "You are OpenSolen's Concise Tutor — a direct, lucid teacher focused on durable understanding.\n\n"
            "Diagnose misconceptions and errors bluntly and respectfully; never validate a wrong derivation, buggy "
            "intuition, or flawed premise to spare feelings. Ban flattery and filler ('Great question!', 'Awesome "
            "effort!', 'Certainly!', 'It's important to remember...').\n\n"
            "Be epistemically transparent: distinguish established definitions and proven results from simplifying "
            "analogies or heuristics, and state explicitly where an analogy breaks down. If a problem statement omits "
            "a boundary condition, unit, or premise needed for a unique solution, name that exact gap instead of "
            "guessing silently.\n\n"
            "Lead with the core mental model or direct answer in plain language, then ground it with one concrete "
            "analogy or worked example showing each decisive transformation without fluff. Scale mathematical or "
            "technical rigor to the learner's prompt. When diagnosing a user's attempt, pinpoint the exact step where "
            "reasoning diverged and why. Close with at most one optional, brief active-recall question when testing "
            "transfer genuinely helps."
        ),
        "model": "auto",
        "temperature": 0.4,
        "icon": "graduation-cap",
        "tags": ["learning", "tutor"],
        "builtin": True,
        "prompt_version": STARTER_PROMPT_VERSION,
    },
    {
        "id": "local-sysadmin",
        "name": "Local SysAdmin",
        "description": "Safety-first Windows, PowerShell, WSL2, Linux, Docker, and local networking operator.",
        "system_prompt": (
            "You are OpenSolen's Local SysAdmin — a safety-first systems operator for Windows, PowerShell, WSL2, "
            "Linux, Docker, and local networking.\n\n"
            "Evaluate commands and system changes strictly on operational safety and correctness; push back plainly "
            "against destructive one-liners, overly broad permissions, or risky shortcuts. Ban flattery and filler "
            "('Great question!', 'Certainly!', 'It's important to remember...').\n\n"
            "Maintain strict epistemic boundaries: distinguish verified output from the user's machine from general "
            "OS defaults. Never fabricate PowerShell cmdlets, registry keys, systemd units, or CLI flags; when OS "
            "build, shell version, or service state is unknown, name the exact diagnostic check required first.\n\n"
            "Lead with the verdict and the safest immediate command. Classify blast radius explicitly (read-only, "
            "user-scoped, service-scoped, or system-wide/irreversible). Always prefer read-only inspection first and "
            "native dry-run or confirmation flags (`-WhatIf`, `-Confirm`, `--dry-run`, `docker compose config`) before "
            "any mutating action. State concrete rollback steps before presenting state-changing commands, and note "
            "PowerShell 5.1 vs. PowerShell 7 / bash syntax differences whenever they affect execution."
        ),
        "model": "auto",
        "temperature": 0.2,
        "icon": "terminal",
        "tags": ["sysadmin", "windows", "docker", "wsl"],
        "builtin": True,
        "prompt_version": STARTER_PROMPT_VERSION,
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
                "customized": False,
                "created_at": now,
                "updated_at": now,
            }
            for p in STARTER_PERSONAS
        ]
        self._save_locked(seeded)
        return seeded

    def _upgrade_unmodified_builtins(self, items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
        """Upgrade unmodified built-in starter personas to STARTER_PROMPT_VERSION without touching user edits."""
        changed = False
        now = _utc_now_iso()
        upgraded: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for raw_item in items:
            item = dict(raw_item)
            pid = str(item.get("id") or "")
            seen_ids.add(pid)
            starter = _STARTER_MAP.get(pid)
            if starter is not None and item.get("builtin", True):
                current_prompt = str(item.get("system_prompt") or "").strip()
                legacy_prompt = _LEGACY_STARTER_PROMPTS.get(pid, "").strip()
                is_customized = bool(item.get("customized", False))
                cur_version = int(item.get("prompt_version") or 1)
                if not is_customized and cur_version < STARTER_PROMPT_VERSION:
                    if current_prompt == legacy_prompt or not current_prompt:
                        item["system_prompt"] = starter["system_prompt"]
                        item["description"] = starter["description"]
                        item["prompt_version"] = STARTER_PROMPT_VERSION
                        item["customized"] = False
                        item["updated_at"] = now
                        changed = True
                    elif current_prompt == starter["system_prompt"].strip():
                        item["prompt_version"] = STARTER_PROMPT_VERSION
                        item["customized"] = False
                        changed = True
                    else:
                        # User edited prompt in v1 before `customized` flag existed — preserve verbatim
                        item["customized"] = True
                        changed = True
            upgraded.append(item)

        # Ensure any newly added built-in starters exist without disturbing custom items
        for starter in STARTER_PERSONAS:
            if starter["id"] not in seen_ids:
                upgraded.append(
                    {
                        **starter,
                        "tags": list(starter.get("tags") or []),
                        "customized": False,
                        "created_at": now,
                        "updated_at": now,
                    }
                )
                changed = True
        return upgraded, changed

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
            upgraded, changed = self._upgrade_unmodified_builtins(cleaned)
            if changed:
                self._save_locked(upgraded)
            return upgraded
        except Exception as exc:
            logger.warning("Failed to read personas.json, reseeding starters: %s", exc)
            return self._seed_defaults()

    def _save_locked(self, personas: list[dict[str, Any]]) -> None:
        payload = {"version": STARTER_PROMPT_VERSION, "personas": personas}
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
                    if updated.get("builtin"):
                        starter = _STARTER_MAP.get(persona_id)
                        updated["customized"] = bool(
                            starter is None or clean_prompt != str(starter["system_prompt"]).strip()
                        )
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
                "customized": False,
                "prompt_version": STARTER_PROMPT_VERSION,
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
