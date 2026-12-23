import json
from pathlib import Path
from typing import Any, Optional

from app.core.config import BACKEND_ROOT
from app.services.mode_router import VALID_MODES, route_mode

PROFILE_DIR = BACKEND_ROOT / "profiles"
PROMPT_DIR = BACKEND_ROOT / "prompts"

AUTO_PROFILE_META = {
    "id": "auto",
    "name": "Auto",
    "description": "Automatically adapts between General, Coding, Research, and Tutor modes while keeping OpenSolen's consistent voice.",
    "model": "auto",
    "temperature": 0.4,
}


def load_core_voice() -> str:
    """Load OpenSolen's permanent, model-agnostic core voice prompt."""
    core_file = PROMPT_DIR / "core_voice.md"
    if not core_file.exists():
        return ""
    return core_file.read_text(encoding="utf-8").strip()


def load_agent_mode_prompt() -> str:
    """Load OpenSolen's Agent Mode autonomous execution prompt overlay."""
    agent_file = PROMPT_DIR / "agent_mode.md"
    if not agent_file.exists():
        return ""
    return agent_file.read_text(encoding="utf-8").strip()


def load_profile(profile_id: str = "general") -> dict[str, Any]:
    normalized = (profile_id or "general").strip().lower()
    if normalized == "auto":
        normalized = "general"

    profile_file = PROFILE_DIR / f"{normalized}.json"

    if not profile_file.exists():
        fallback = PROFILE_DIR / "general.json"
        if fallback.exists():
            profile_file = fallback
        else:
            raise FileNotFoundError(f"Profile '{profile_id}' not found.")

    with open(profile_file, "r", encoding="utf-8") as file:
        profile = json.load(file)

    prompt_file = PROMPT_DIR / profile["prompt_file"]

    if not prompt_file.exists():
        raise FileNotFoundError(
            f"Prompt '{profile['prompt_file']}' not found."
        )

    with open(prompt_file, "r", encoding="utf-8") as file:
        profile["system_prompt"] = file.read().strip()

    return profile


def resolve_mode_and_profile(
    assistant_id: str = "auto",
    *,
    message: str = "",
    recent_messages: Optional[list[dict[str, Any]]] = None,
    has_attachments: bool = False,
) -> tuple[dict[str, Any], str, bool, str]:
    """
    Resolve the active tactical profile and mode.

    Returns `(profile, resolved_mode, is_auto_mode, reason)`.
    - When `assistant_id` is `"auto"` (or empty), runs `mode_router.route_mode`.
    - When the user explicitly pinned a mode (`general`, `coding`, `research`, `tutor`),
      honors that pin with `is_auto_mode = False`.
    """
    requested = (assistant_id or "auto").strip().lower()
    if requested == "auto" or requested not in VALID_MODES:
        decision = route_mode(
            message,
            recent_messages=recent_messages,
            has_attachments=has_attachments,
        )
        mode = decision["mode"]
        profile = load_profile(mode)
        return profile, mode, True, decision["reason"]

    profile = load_profile(requested)
    return profile, requested, False, "pinned by user"


def get_all_profiles() -> list[dict[str, Any]]:
    profiles = []

    if PROFILE_DIR.exists():
        for profile_file in PROFILE_DIR.glob("*.json"):
            with open(profile_file, "r", encoding="utf-8") as file:
                profile = json.load(file)

            profiles.append(
                {
                    "id": profile["id"],
                    "name": profile["name"],
                    "description": profile["description"],
                    "model": profile["model"],
                    "temperature": profile["temperature"],
                }
            )

    order = {"general": 0, "coding": 1, "research": 2, "tutor": 3}
    profiles.sort(key=lambda p: (order.get(p["id"], 99), p["name"]))
    return [dict(AUTO_PROFILE_META), *profiles]
