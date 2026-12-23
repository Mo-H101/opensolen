from collections.abc import Mapping
import os
from pathlib import Path
import re
import sys

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.brand import BrandConfig, get_brand


BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

VALID_TERMINAL_ISOLATION_MODES: frozenset[str] = frozenset({"local", "docker", "wsl", "auto"})
VALID_TERMINAL_DOCKER_NETWORKS: frozenset[str] = frozenset({"none", "bridge"})
_DOCKER_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]{0,255}$")
_DOCKER_MEMORY_RE = re.compile(r"^[1-9][0-9]*[bkmgBKMG]$")
_WSL_DISTRO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def is_source_repo_root(root: Path) -> bool:
    """Return True when *root* looks like a source-repository checkout."""
    return (root / "backend" / "app" / "main.py").is_file()


def _resolve_override_path(raw_value: str, base_dir: Path) -> Path:
    candidate = Path(raw_value).expanduser()
    if candidate.is_absolute():
        return candidate.resolve()
    return (base_dir / candidate).resolve()


def resolve_app_data_dir(
    *,
    runtime_root: Path | None = None,
    brand: BrandConfig | None = None,
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
) -> Path:
    """Resolve the application data root directory using strict v2.0 precedence.

    Precedence:
      1. Explicit env override: `<ENV_PREFIX>_DATA_DIR` (e.g. `OPENSOLEN_DATA_DIR`).
      2. Portable / Source-Repo Dev Mode:
         - If `.portable` marker file or `portable-data/` directory exists beside
           the app/runtime root -> `<runtime_root>/portable-data/`.
         - Else if running inside the source repo (`backend/app/main.py` present)
           -> `<runtime_root>/data/`.
      3. Installed Default Mode:
         - Windows: `%LOCALAPPDATA%\\<app_data_dir_name>\\`
         - macOS:   `~/Library/Application Support/<app_data_dir_name>/`
         - Linux:   `$XDG_DATA_HOME/<slug>/` or `~/.local/share/<slug>/`
    """
    active_brand = brand or get_brand()
    active_env = os.environ if env is None else env
    active_root = (runtime_root or REPO_ROOT).resolve()
    active_platform = (platform or sys.platform).lower()

    # 1. Explicit env override
    env_key = f"{active_brand.env_prefix}_DATA_DIR"
    explicit = str(active_env.get(env_key, "") or "").strip()
    if explicit:
        base_dir = (active_root / "backend") if is_source_repo_root(active_root) else active_root
        return _resolve_override_path(explicit, base_dir)

    # 2a. Portable mode
    if (active_root / ".portable").exists() or (active_root / "portable-data").is_dir():
        return (active_root / "portable-data").resolve()

    # 2b. Source-repo dev mode
    if is_source_repo_root(active_root):
        return (active_root / "data").resolve()

    # 3. Installed default mode
    if active_platform.startswith("win"):
        local_app_data = str(active_env.get("LOCALAPPDATA", "") or "").strip()
        if local_app_data:
            return (Path(local_app_data).expanduser() / active_brand.app_data_dir_name).resolve()
        user_profile = str(active_env.get("USERPROFILE", "") or "").strip()
        home_dir = Path(user_profile).expanduser() if user_profile else Path.home()
        return (home_dir / "AppData" / "Local" / active_brand.app_data_dir_name).resolve()

    if active_platform == "darwin":
        home_val = str(active_env.get("HOME", "") or "").strip()
        home_dir = Path(home_val).expanduser() if home_val else Path.home()
        return (home_dir / "Library" / "Application Support" / active_brand.app_data_dir_name).resolve()

    xdg_data_home = str(active_env.get("XDG_DATA_HOME", "") or "").strip()
    if xdg_data_home:
        return (Path(xdg_data_home).expanduser() / active_brand.slug).resolve()
    home_val = str(active_env.get("HOME", "") or "").strip()
    home_dir = Path(home_val).expanduser() if home_val else Path.home()
    return (home_dir / ".local" / "share" / active_brand.slug).resolve()


def resolve_workspace_dir(
    *,
    runtime_root: Path | None = None,
    brand: BrandConfig | None = None,
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
) -> Path:
    """Resolve the user workspace root directory (strictly separate from app data).

    Precedence:
      1. Explicit env override: `<ENV_PREFIX>_WORKSPACE_DIR` (e.g. `OPENSOLEN_WORKSPACE_DIR`).
      2. Source-Repo Dev Mode: `<runtime_root>/workspace/`.
      3. Installed Default Mode:
         - Windows: `%USERPROFILE%\\Documents\\<workspace_dir_name>\\`
         - POSIX:   `~/Documents/<workspace_dir_name>/`
    """
    active_brand = brand or get_brand()
    active_env = os.environ if env is None else env
    active_root = (runtime_root or REPO_ROOT).resolve()
    active_platform = (platform or sys.platform).lower()

    # 1. Explicit env override
    env_key = f"{active_brand.env_prefix}_WORKSPACE_DIR"
    explicit = str(active_env.get(env_key, "") or "").strip()
    if explicit:
        base_dir = (active_root / "backend") if is_source_repo_root(active_root) else active_root
        return _resolve_override_path(explicit, base_dir)

    # 2. Source-repo dev mode
    if is_source_repo_root(active_root):
        return (active_root / "workspace").resolve()

    # 3. Installed default mode (strictly separate from AppData / portable-data)
    if active_platform.startswith("win"):
        user_profile = str(active_env.get("USERPROFILE", "") or "").strip()
        home_dir = Path(user_profile).expanduser() if user_profile else Path.home()
    else:
        home_val = str(active_env.get("HOME", "") or "").strip()
        home_dir = Path(home_val).expanduser() if home_val else Path.home()

    return (home_dir / "Documents" / active_brand.workspace_dir_name).resolve()


def validate_terminal_isolation_mode(value: str) -> str:
    clean = str(value or "").strip().lower()
    if clean not in VALID_TERMINAL_ISOLATION_MODES:
        raise ValueError(
            f"Invalid TERMINAL_ISOLATION_MODE '{value}'. Allowed: local, docker, wsl, auto."
        )
    return clean


def validate_terminal_docker_image(value: str) -> str:
    clean = str(value or "").strip()
    if not clean or clean.startswith("-") or not _DOCKER_IMAGE_RE.fullmatch(clean):
        raise ValueError(
            f"Invalid TERMINAL_DOCKER_IMAGE '{value}'. Must be a safe Docker image reference without whitespace or leading '-'."
        )
    return clean


def validate_terminal_docker_network(value: str) -> str:
    clean = str(value or "").strip().lower()
    if clean not in VALID_TERMINAL_DOCKER_NETWORKS:
        raise ValueError(
            f"Invalid TERMINAL_DOCKER_NETWORK '{value}'. Allowed: none, bridge."
        )
    return clean


def validate_terminal_docker_memory(value: str) -> str:
    clean = str(value or "").strip().lower()
    if not _DOCKER_MEMORY_RE.fullmatch(clean):
        raise ValueError(
            f"Invalid TERMINAL_DOCKER_MEMORY '{value}'. Expected a positive size such as '128m', '512m', or '1g'."
        )
    return clean


def validate_terminal_docker_cpus(value: float) -> float:
    try:
        cpus = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid TERMINAL_DOCKER_CPUS '{value}'. Must be a number between 0.25 and 4.0.") from exc
    if not (0.25 <= cpus <= 4.0):
        raise ValueError(
            f"Invalid TERMINAL_DOCKER_CPUS '{value}'. Must be between 0.25 and 4.0."
        )
    return cpus


def validate_terminal_docker_pids_limit(value: int) -> int:
    if isinstance(value, bool):
        raise ValueError("Invalid TERMINAL_DOCKER_PIDS_LIMIT. Must be an integer between 16 and 512.")
    try:
        pids = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid TERMINAL_DOCKER_PIDS_LIMIT '{value}'. Must be an integer between 16 and 512.") from exc
    if not (16 <= pids <= 512):
        raise ValueError(
            f"Invalid TERMINAL_DOCKER_PIDS_LIMIT '{value}'. Must be between 16 and 512."
        )
    return pids


def validate_terminal_wsl_distro(value: str) -> str:
    clean = str(value or "").strip()
    if not clean:
        return ""
    if clean.startswith("-") or not _WSL_DISTRO_RE.fullmatch(clean):
        raise ValueError(
            f"Invalid TERMINAL_WSL_DISTRO '{value}'. Must be empty or contain only alphanumeric, '.', '_', '-' characters."
        )
    return clean


def _detect_env_file() -> str | None:
    candidate = BACKEND_ROOT / ".env"
    try:
        if candidate.is_file():
            with candidate.open("r", encoding="utf-8"):
                return str(candidate)
    except OSError:
        pass
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_detect_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    freellmapi_base_url: str = "http://localhost:3001/v1"
    freellmapi_api_key: str = "freellmapi-replace-me"
    # v2.0: Central app data root override
    opensolen_data_dir: str = ""
    opensolen_db_path: str = ""
    opensolen_vault_path: str = ""
    opensolen_host: str = "127.0.0.1"
    opensolen_port: int = 8080

    request_timeout: float = 120.0
    default_model: str = "auto"
    quick_model: str = "auto"
    catalog_sync_disabled: bool = True

    # v2.0 M1.2: Native Markdown Memory Engine (replaces external :8000 Basic Memory)
    opensolen_memories_dir: str = ""
    memories_dir: str = ""
    memory_index_db_path: str = ""
    memory_watcher_enabled: bool = True
    memory_vector_enabled: bool = True
    memory_auto_approve_writes: bool = False

    # Legacy Basic Memory settings (kept read-only for optional one-time import)
    basic_memory_mcp_url: str = "http://127.0.0.1:8000/mcp"
    basic_memory_dir: str = ""
    mcp_tool_max_rounds: int = 6

    # Phase 2: Context Compaction
    context_max_tokens: int = 24000
    continuity_chars_per_token: int = 4
    continuity_output_reserve_tokens: int = 4000
    continuity_summary_share: float = 0.25
    continuity_summary_max_chars: int = 4000
    continuity_tail_max_items: int = 12
    continuity_summarizer_model: str = "auto"

    # Phase 3: File Vault & ChromaDB PDF RAG
    opensolen_uploads_dir: str = ""
    opensolen_vector_db_dir: str = ""
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    max_upload_mb: int = 25
    rag_top_k: int = 5
    rag_max_distance: float = 0.65
    allowed_upload_extensions: tuple[str, ...] = (".pdf", ".txt", ".md")

    # Phase 4: Multi-Server MCP & Tool Policy Gate
    mcp_servers_config: str = "mcp_servers.json"
    tool_approval_timeout_seconds: int = 120

    # Phase 5: Sliding-Window Attachment Retention
    chat_attachment_ttl_days: int = 7
    retention_sweep_interval_minutes: int = 60

    # Phase 6: Agent Mode & Background Tasks
    agent_max_rounds: int = 25
    task_approval_timeout_seconds: int = 600

    # Phase 8: Mode-Aware Model Routing & Heavy/Escalate Tier
    model_routing_enabled: bool = True
    model_route_general: str = "groq/llama-3.1-8b-instant,gemini/gemini-2.0-flash,auto"
    model_route_coding: str = "deepseek/deepseek-chat,groq/llama-3.3-70b-versatile,gemini/gemini-2.5-flash,auto"
    model_route_research: str = "gemini/gemini-2.5-flash,groq/llama-3.3-70b-versatile,auto"
    model_route_tutor: str = "gemini/gemini-2.0-flash,groq/llama-3.3-70b-versatile,auto"
    model_route_agent: str = "gemini/gemini-2.5-pro,deepseek/deepseek-chat,groq/llama-3.3-70b-versatile,auto"
    model_route_heavy: str = "gemini/gemini-2.5-pro,deepseek/deepseek-reasoner,groq/llama-3.3-70b-versatile,auto"

    # Phase 9: Multimodal Vision & Image Attachments
    max_image_upload_mb: int = 5
    model_route_vision: str = "gemini/gemini-2.5-flash,gemini/gemini-2.0-flash,auto"
    model_route_vision_heavy: str = "gemini/gemini-2.5-pro,gemini/gemini-2.5-flash,gemini/gemini-2.0-flash,auto"

    # Phase 10: Deep Research Mode & Policy-Gated Sandboxed Terminal Tool
    deep_research_max_queries: int = 5
    deep_research_timeout_seconds: int = 45
    opensolen_workspace_dir: str = ""
    terminal_tool_enabled: bool = True
    terminal_allowed_binaries: str = "python,python3,pytest,node,npm,npx,git,echo,ls,dir,cat,type,findstr,rg"
    terminal_timeout_seconds: int = 30
    terminal_max_output_bytes: int = 65536

    # v1.9: OS-Level Terminal Isolation (Docker & WSL2 Backends for opensolen_run_command)
    terminal_isolation_mode: str = "local"
    terminal_docker_image: str = "python:3.12-slim"
    terminal_docker_network: str = "none"
    terminal_docker_memory: str = "512m"
    terminal_docker_cpus: float = 1.0
    terminal_docker_pids_limit: int = 64
    terminal_wsl_distro: str = ""

    @field_validator("terminal_isolation_mode")
    @classmethod
    def _v_terminal_isolation_mode(cls, v: str) -> str:
        return validate_terminal_isolation_mode(v)

    @field_validator("terminal_docker_image")
    @classmethod
    def _v_terminal_docker_image(cls, v: str) -> str:
        return validate_terminal_docker_image(v)

    @field_validator("terminal_docker_network")
    @classmethod
    def _v_terminal_docker_network(cls, v: str) -> str:
        return validate_terminal_docker_network(v)

    @field_validator("terminal_docker_memory")
    @classmethod
    def _v_terminal_docker_memory(cls, v: str) -> str:
        return validate_terminal_docker_memory(v)

    @field_validator("terminal_docker_cpus")
    @classmethod
    def _v_terminal_docker_cpus(cls, v: float) -> float:
        return validate_terminal_docker_cpus(v)

    @field_validator("terminal_docker_pids_limit")
    @classmethod
    def _v_terminal_docker_pids_limit(cls, v: int) -> int:
        return validate_terminal_docker_pids_limit(v)

    @field_validator("terminal_wsl_distro")
    @classmethod
    def _v_terminal_wsl_distro(cls, v: str) -> str:
        return validate_terminal_wsl_distro(v)

    # v2.0 M1.3: 100% Permissive Offline Neural TTS
    # (sherpa-onnx Kokoro-82M for EN + optional isolated piper-helper.exe --stdio for FA; browser fallback)
    tts_provider: str = "local"
    tts_models_dir: str = ""
    tts_default_en_voice: str = "af_heart"
    tts_default_fa_voice: str = "fa_IR-amir-medium"
    tts_piper_helper_path: str = ""
    tts_piper_helper_sha256: str = ""
    tts_idle_ttl_seconds: float = 300.0
    tts_max_chars: int = 4000
    tts_timeout_seconds: float = 60.0
    tts_warmup_on_startup: bool = True

    # v1.6 / v2.0 M2.1: Phone Access — Argon2id Passphrase Auth Gate, Host/Origin Guard & SPA Serving
    opensolen_access_passphrase_hash: str = ""
    opensolen_access_token: str = ""
    opensolen_auth_localhost_bypass: bool = True
    opensolen_session_ttl_hours: int = 168
    opensolen_session_idle_ttl_hours: int = 24
    opensolen_tailscale_hostname: str = ""
    opensolen_lan_host: str = ""
    opensolen_allowed_hosts: str = ""
    opensolen_trust_proxy_headers: bool = False
    opensolen_serve_frontend: bool = False
    opensolen_frontend_dist_dir: str = "../frontend/dist"

    @property
    def app_data_path(self) -> Path:
        raw_str = str(self.opensolen_data_dir or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return resolve_app_data_dir()

    @property
    def database_path(self) -> Path:
        raw_str = str(self.opensolen_db_path or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return (self.app_data_path / f"{get_brand().slug}.db").resolve()

    @property
    def vault_path(self) -> Path:
        raw_str = str(self.opensolen_vault_path or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return (self.app_data_path / "secrets.vault").resolve()

    @property
    def backups_path(self) -> Path:
        return (self.app_data_path / "backups").resolve()

    @property
    def settings_file_path(self) -> Path:
        return (self.app_data_path / "settings.json").resolve()

    @property
    def personas_file_path(self) -> Path:
        return (self.app_data_path / "personas.json").resolve()

    @property
    def packs_path(self) -> Path:
        return (self.app_data_path / "packs").resolve()

    @property
    def memories_path(self) -> Path:
        raw_str = str(self.opensolen_memories_dir or self.memories_dir or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return (self.app_data_path / "memories").resolve()

    @property
    def memory_index_path(self) -> Path:
        raw_str = str(self.memory_index_db_path or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return (self.app_data_path / "memory_index.db").resolve()

    @property
    def basic_memory_path(self) -> Path:
        raw_str = str(self.basic_memory_dir or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return (self.app_data_path / "basic-memory").resolve()

    @property
    def uploads_path(self) -> Path:
        raw_str = str(self.opensolen_uploads_dir or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return (self.app_data_path / "uploads").resolve()

    @property
    def vector_db_path(self) -> Path:
        raw_str = str(self.opensolen_vector_db_dir or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return (self.app_data_path / "vector_db").resolve()

    @property
    def mcp_servers_config_path(self) -> Path:
        raw = Path(self.mcp_servers_config)
        if raw.is_absolute():
            return raw
        return (BACKEND_ROOT / raw).resolve()

    @property
    def workspace_path(self) -> Path:
        raw_str = str(self.opensolen_workspace_dir or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return resolve_workspace_dir()

    @property
    def frontend_dist_path(self) -> Path:
        raw = Path(self.opensolen_frontend_dist_dir)
        if raw.is_absolute():
            return raw
        return (BACKEND_ROOT / raw).resolve()

    @property
    def tts_models_path(self) -> Path:
        raw_str = str(self.tts_models_dir or "").strip()
        if raw_str:
            return _resolve_override_path(raw_str, BACKEND_ROOT)
        return (self.app_data_path / "tts_models").resolve()

    @property
    def max_upload_bytes(self) -> int:
        return max(1, int(self.max_upload_mb)) * 1024 * 1024

    @property
    def max_image_upload_bytes(self) -> int:
        return max(1, int(self.max_image_upload_mb)) * 1024 * 1024

    @property
    def normalized_freellmapi_base_url(self) -> str:
        return self.freellmapi_base_url.rstrip("/")


settings = Settings()
