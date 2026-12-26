"""
Deterministic provider API key synchronization from OpenSolen's DPAPI vault
into the local Model Router (FreeLLMAPI) SQLite database (`freeapi.db`).

Matches Model Router's exact cryptographic & schema contract verified against:
- `router/freellmapi/server/src/lib/crypto.ts`:
  - AES-256-GCM (`aes-256-gcm`), 32-byte key (64 hex chars), 16-byte random IV,
    16-byte GCM authentication tag (`AUTH_TAG_BYTES = 16`), no AAD.
  - `encrypted_key`, `iv`, `auth_tag` stored as lowercase hex strings.
- `router/freellmapi/server/src/routes/keys.ts`:
  - `api_keys` table columns: `(platform, label, encrypted_key, iv, auth_tag, status, enabled)`.
  - Exact platform slugs: `'groq'`, `'google'`, `'openrouter'`, `'nvidia'`,
    `'mistral'`, `'cohere'`, `'cerebras'`, `'huggingface'`.

Security invariants:
- NEVER logs raw API keys or raw encryption keys.
- Registers every touched API key and encryption key with `secret_redactor`.
- Only inserts/updates/deletes rows tagged with `label = 'opensolen-vault:<platform>'`,
  leaving any operator-managed keys in `freeapi.db` untouched.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import sqlite3
from typing import Any, Iterable

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import REPO_ROOT, settings
from app.core.redaction import secret_redactor
from app.core.vault import SecretsVault, get_vault

logger = logging.getLogger("opensolen.router_key_sync")

SYNC_LABEL_PREFIX = "opensolen-vault:"
EXTRA_ROUTER_KEYS_VAULT_KEY = "ROUTER_EXTRA_KEYS_JSON"
_PLACEHOLDER_ENCRYPTION_KEY = "your-64-char-hex-key-here"
_KEY_HEX_LEN = 64

# Canonical mapping: OpenSolen vault key -> Model Router `api_keys.platform` slug.
# Primary keys appear before fallback aliases so primary keys always take precedence.
VAULT_KEY_TO_ROUTER_PLATFORM: tuple[tuple[str, str], ...] = (
    ("GROQ_API_KEY", "groq"),
    ("GOOGLE_API_KEY", "google"),
    ("GEMINI_API_KEY", "google"),
    ("OPENROUTER_API_KEY", "openrouter"),
    ("NVIDIA_API_KEY", "nvidia"),
    ("MISTRAL_API_KEY", "mistral"),
    ("COHERE_API_KEY", "cohere"),
    ("CEREBRAS_API_KEY", "cerebras"),
    ("HUGGINGFACE_API_KEY", "huggingface"),
    ("HF_TOKEN", "huggingface"),
    ("OPENAI_API_KEY", "openai"),
    ("ANTHROPIC_API_KEY", "anthropic"),
    ("DEEPSEEK_API_KEY", "deepseek"),
    ("TAVILY_API_KEY", "tavily"),
    ("BRAVE_API_KEY", "brave"),
)

# Settings field names whose keys are live-synced directly to Model Router.
ROUTER_SYNCED_SECRET_FIELDS: dict[str, str] = {
    "groq_api_key": "groq",
    "google_api_key": "google",
    "openrouter_api_key": "openrouter",
    "nvidia_api_key": "nvidia",
}

# Full set of valid FreeLLMAPI Model Router platform slugs (synced from router/freellmapi/server/src/routes/keys.ts
# plus common OpenAI-compatible/search router platforms).
EXTRA_ROUTER_PLATFORMS: tuple[str, ...] = (
    "cloudflare",
    "kilo",
    "ovh",
    "zhipu",
    "github",
    "ollama",
    "sambanova",
    "together",
    "fireworks",
    "deepseek",
    "xai",
    "perplexity",
    "hyperbolic",
    "novita",
    "chutes",
    "baseten",
    "llm7",
    "openai",
    "anthropic",
    "pollinations",
    "opencode",
    "agnes",
    "reka",
    "siliconflow",
    "routeway",
    "bazaarlink",
    "ainative",
    "aion",
    "anyapi",
    "powertokens",
    "cheapllm",
    "llmkiwi",
    "tokenreply",
    "puter",
    "requesty",
    "navy",
    "nara",
    "sealion",
    "orcarouter",
    "unorouter",
    "xkiro",
    "modelscope",
    "qianfan",
    "volcengine",
    "longcat",
    "xfyun",
    "aihorde",
    "sail",
    "electronhub",
    "experiential",
    "router9",
    "septor",
    "clod",
    "speechify",
    "blaze",
    "lucidity",
    "airforce",
    "dreamprompting",
    "waterfall",
    "logfare",
    "bai",
    "radeon",
    "tavily",
    "exa",
    "firecrawl",
    "linkup",
    "parallel",
    "keenable",
    "brave",
    "aclide",
    "speka",
    "kenari",
    "kiosapi",
    "typhoon",
    "plugsky",
    "inferbase",
    "simplellm",
    "llmtr",
    "gizmo",
    "blockrun",
    "moondream",
    "jamai",
    "nabh",
    "zro",
    "novai",
    "apify",
    "hfspaces",
    "varosity",
    "speechflow",
    "cloudinary",
    "nyckel",
    "sttai",
    "meldport",
    "60db",
    "rime",
    "typecast",
    "cartesia",
    "silvr",
    "freetts",
    "replicavox",
    "freeinference",
    "meganova",
    "munito",
    "kado",
    "voidai",
    "roboflow",
    "freemodel",
    "beatapi",
    "apinex",
    "onomeo",
    "iteracompute",
    "serpsearch",
    "outcrawl",
    "tinyfish",
    "halx",
    "aisense",
    "classifierdev",
    "nutrient",
    "tanod",
    "freeai",
)

MANAGED_ROUTER_PLATFORMS: tuple[str, ...] = tuple(
    dict.fromkeys(
        [platform for _, platform in VAULT_KEY_TO_ROUTER_PLATFORM] + list(EXTRA_ROUTER_PLATFORMS)
    )
)


class RouterKeySyncError(Exception):
    """Raised when encryption key parsing or DB sync fails."""


def _parse_hex_encryption_key(raw_hex: str, source: str) -> bytes:
    cleaned = (raw_hex or "").strip()
    if len(cleaned) != _KEY_HEX_LEN:
        raise RouterKeySyncError(
            f"Invalid router ENCRYPTION_KEY ({source}): expected {_KEY_HEX_LEN} hex chars."
        )
    try:
        key_bytes = bytes.fromhex(cleaned)
    except ValueError as exc:
        raise RouterKeySyncError(
            f"Invalid router ENCRYPTION_KEY ({source}): non-hex characters."
        ) from exc
    if len(key_bytes) != 32:
        raise RouterKeySyncError(
            f"Invalid router ENCRYPTION_KEY ({source}): expected 32 bytes."
        )
    secret_redactor.register(cleaned)
    return key_bytes


def encrypt_router_api_key(plaintext: str, key_bytes: bytes) -> tuple[str, str, str]:
    """
    Encrypt a provider API key using Model Router's exact AES-256-GCM format:
    16-byte random IV, 16-byte auth tag, no AAD, lowercase hex outputs.

    Returns `(encrypted_hex, iv_hex, auth_tag_hex)`.
    """
    if len(key_bytes) != 32:
        raise ValueError("AES-256-GCM key must be exactly 32 bytes.")
    secret_redactor.register(plaintext)
    iv = os.urandom(16)
    ct_and_tag = AESGCM(key_bytes).encrypt(iv, plaintext.encode("utf-8"), None)
    ciphertext = ct_and_tag[:-16]
    auth_tag = ct_and_tag[-16:]
    return ciphertext.hex(), iv.hex(), auth_tag.hex()


def decrypt_router_api_key(
    encrypted_hex: str,
    iv_hex: str,
    auth_tag_hex: str,
    key_bytes: bytes,
) -> str:
    """Decrypt a Model Router `api_keys` row (primarily for verification & tests)."""
    if len(key_bytes) != 32:
        raise ValueError("AES-256-GCM key must be exactly 32 bytes.")
    ciphertext = bytes.fromhex(encrypted_hex)
    iv = bytes.fromhex(iv_hex)
    auth_tag = bytes.fromhex(auth_tag_hex)
    plaintext = AESGCM(key_bytes).decrypt(iv, ciphertext + auth_tag, None).decode("utf-8")
    secret_redactor.register(plaintext)
    return plaintext


def resolve_router_db_path(db_path: Path | None = None) -> Path | None:
    """Locate the active Model Router SQLite database (`freeapi.db`) if present."""
    if db_path is not None:
        resolved = Path(db_path).resolve()
        return resolved if resolved.is_file() else None

    env_path = (os.environ.get("FREEAPI_DB_PATH") or "").strip()
    if env_path:
        candidate = Path(env_path).expanduser().resolve()
        return candidate if candidate.is_file() else None

    # Never touch the real repo/appdata router DB during pytest unless explicitly configured
    if "PYTEST_CURRENT_TEST" in os.environ:
        return None

    candidates = [
        settings.app_data_path / "freeapi.db",
        REPO_ROOT / "data" / "freeapi.db",
        REPO_ROOT / "router" / "freellmapi" / "server" / "data" / "freeapi.db",
    ]
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            if resolved.is_file():
                return resolved
        except OSError:
            continue
    return None


def resolve_router_encryption_key(
    db_path: Path,
    *,
    explicit_hex_key: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> bytes:
    """
    Resolve Model Router's 32-byte AES-256-GCM encryption key using exact runtime precedence:
      1. Explicit `explicit_hex_key` argument (tests / overrides)
      2. `ENCRYPTION_KEY` environment variable (excluding placeholder)
      3. `<db_dir>/.router-encryption-key` (managed by Tauri desktop supervisor)
      4. `<db_dir>/.encryption-key` (auto-generated by FreeLLMAPI dev fallback)
      5. Legacy `settings` table `key = 'encryption_key'` inside `freeapi.db`
    """
    if explicit_hex_key and explicit_hex_key.strip():
        return _parse_hex_encryption_key(explicit_hex_key, "explicit")

    env_key = (os.environ.get("ENCRYPTION_KEY") or "").strip()
    if env_key and env_key != _PLACEHOLDER_ENCRYPTION_KEY:
        return _parse_hex_encryption_key(env_key, "env")

    db_dir = Path(db_path).resolve().parent
    for key_filename in (".router-encryption-key", ".encryption-key"):
        key_file = db_dir / key_filename
        if key_file.is_file():
            try:
                raw = key_file.read_text(encoding="utf-8").strip()
                if raw:
                    return _parse_hex_encryption_key(raw, key_filename)
            except OSError as exc:
                logger.warning("Could not read router key file %s: %s", key_filename, exc)

    if conn is not None:
        try:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'encryption_key'"
            ).fetchone()
            if row and isinstance(row[0], str) and row[0].strip():
                return _parse_hex_encryption_key(row[0], "db:settings")
        except sqlite3.Error:
            pass

    raise RouterKeySyncError(
        "Model Router encryption key not found (checked ENCRYPTION_KEY, .router-encryption-key, .encryption-key)."
    )


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def load_extra_router_keys(vault_data: dict[str, str]) -> dict[str, list[str]]:
    """Parse optional `ROUTER_EXTRA_KEYS_JSON` from vault data as `platform -> [keys...]`."""
    raw = (vault_data.get(EXTRA_ROUTER_KEYS_VAULT_KEY) or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except Exception:
        return {}
    if not isinstance(parsed, dict):
        return {}
    out: dict[str, list[str]] = {}
    for raw_plat, raw_list in parsed.items():
        plat = str(raw_plat or "").strip().lower()
        if plat not in MANAGED_ROUTER_PLATFORMS:
            continue
        if isinstance(raw_list, str):
            raw_list = [raw_list]
        if not isinstance(raw_list, list):
            continue
        cleaned: list[str] = []
        for item in raw_list:
            key_val = str(item or "").strip()
            if key_val and key_val not in cleaned:
                secret_redactor.register(key_val)
                cleaned.append(key_val)
        if cleaned:
            out[plat] = cleaned
    return out


def _collect_vault_router_keys(vault_data: dict[str, str]) -> dict[str, str]:
    """Extract `platform -> primary_plaintext_key` from vault data (primary keys win over aliases)."""
    resolved: dict[str, str] = {}
    for vault_key, platform in VAULT_KEY_TO_ROUTER_PLATFORM:
        if platform in resolved:
            continue
        raw_val = (vault_data.get(vault_key) or "").strip()
        if raw_val:
            secret_redactor.register(raw_val)
            resolved[platform] = raw_val
    return resolved


def _collect_vault_router_key_lists(vault_data: dict[str, str]) -> dict[str, list[str]]:
    """Extract `platform -> [primary_key, extra_key_1, ...]` (deduplicated) from vault data."""
    primary = _collect_vault_router_keys(vault_data)
    extras = load_extra_router_keys(vault_data)
    combined: dict[str, list[str]] = {}
    for platform in MANAGED_ROUTER_PLATFORMS:
        keys: list[str] = []
        if platform in primary:
            keys.append(primary[platform])
        for extra_k in extras.get(platform, []):
            if extra_k not in keys:
                keys.append(extra_k)
        if keys:
            combined[platform] = keys
    return combined


def sync_vault_keys_to_router(
    *,
    vault: SecretsVault | None = None,
    db_path: Path | None = None,
    encryption_key_hex: str | None = None,
    platforms: Iterable[str] | None = None,
) -> dict[str, Any]:
    """
    Synchronize provider API keys (primary + extra rotation keys) from OpenSolen's
    DPAPI vault into Model Router's `freeapi.db` `api_keys` table using Model Router's
    exact AES-256-GCM format.

    - Upserts primary key as `label = 'opensolen-vault:<platform>'` and extra rotation
      keys as `label = 'opensolen-vault:<platform>:<index>'` (2, 3, ...) with
      `status = 'healthy', enabled = 1`.
    - Deletes stale OpenSolen-managed rows for platforms whose keys were removed.
    - Leaves non-OpenSolen rows in `api_keys` untouched.
    - Never logs raw API keys or encryption keys.
    """
    active_vault = vault or get_vault()
    vault_data = active_vault.load()
    desired_key_lists = _collect_vault_router_key_lists(vault_data)

    target_db = resolve_router_db_path(db_path)
    if target_db is None:
        return {
            "synced": False,
            "reason": "router_db_unavailable",
            "synced_platforms": [],
            "removed_platforms": [],
        }

    if platforms is not None:
        target_platforms = tuple(
            dict.fromkeys(
                str(p).strip().lower()
                for p in platforms
                if str(p).strip().lower() in MANAGED_ROUTER_PLATFORMS
            )
        )
    else:
        target_platforms = MANAGED_ROUTER_PLATFORMS

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(target_db), timeout=5.0)
        conn.execute("PRAGMA busy_timeout = 5000")

        if not _table_exists(conn, "api_keys"):
            return {
                "synced": False,
                "reason": "api_keys_table_missing",
                "synced_platforms": [],
                "removed_platforms": [],
            }

        key_bytes = resolve_router_encryption_key(
            target_db,
            explicit_hex_key=encryption_key_hex,
            conn=conn,
        )

        synced_platforms: list[str] = []
        removed_platforms: list[str] = []
        synced_key_counts: dict[str, int] = {}

        with conn:
            for platform in target_platforms:
                base_label = f"{SYNC_LABEL_PREFIX}{platform}"
                extra_pattern = f"{base_label}:%"
                keys_list = desired_key_lists.get(platform) or []
                if keys_list:
                    active_labels: list[str] = []
                    for idx, plaintext in enumerate(keys_list):
                        label = base_label if idx == 0 else f"{base_label}:{idx + 1}"
                        active_labels.append(label)
                        encrypted_hex, iv_hex, auth_tag_hex = encrypt_router_api_key(
                            plaintext, key_bytes
                        )
                        existing = conn.execute(
                            "SELECT id FROM api_keys WHERE platform = ? AND label = ? ORDER BY id ASC LIMIT 1",
                            (platform, label),
                        ).fetchone()
                        if existing:
                            conn.execute(
                                """
                                UPDATE api_keys
                                SET encrypted_key = ?, iv = ?, auth_tag = ?, status = 'healthy', enabled = 1
                                WHERE id = ?
                                """,
                                (encrypted_hex, iv_hex, auth_tag_hex, existing[0]),
                            )
                        else:
                            conn.execute(
                                """
                                INSERT INTO api_keys (platform, label, encrypted_key, iv, auth_tag, status, enabled)
                                VALUES (?, ?, ?, ?, ?, 'healthy', 1)
                                """,
                                (platform, label, encrypted_hex, iv_hex, auth_tag_hex),
                            )
                    placeholders = ",".join("?" for _ in active_labels)
                    conn.execute(
                        f"DELETE FROM api_keys WHERE platform = ? AND (label = ? OR label LIKE ?) AND label NOT IN ({placeholders})",
                        (platform, base_label, extra_pattern, *active_labels),
                    )
                    synced_platforms.append(platform)
                    synced_key_counts[platform] = len(keys_list)
                else:
                    cur = conn.execute(
                        "DELETE FROM api_keys WHERE platform = ? AND (label = ? OR label LIKE ?)",
                        (platform, base_label, extra_pattern),
                    )
                    if cur.rowcount and cur.rowcount > 0:
                        removed_platforms.append(platform)

        logger.info(
            "Synced OpenSolen vault provider keys to Model Router (synced=%s, counts=%s, removed=%s).",
            synced_platforms,
            synced_key_counts,
            removed_platforms,
        )
        return {
            "synced": True,
            "db_path": str(target_db),
            "synced_platforms": sorted(synced_platforms),
            "removed_platforms": sorted(removed_platforms),
            "synced_key_counts": synced_key_counts,
        }
    except RouterKeySyncError as exc:
        logger.warning("Router key sync skipped: %s", secret_redactor.redact(str(exc)))
        return {
            "synced": False,
            "reason": "encryption_key_unavailable",
            "detail": secret_redactor.redact(str(exc)),
            "synced_platforms": [],
            "removed_platforms": [],
        }
    except sqlite3.Error as exc:
        logger.warning("Router key sync SQLite error: %s", secret_redactor.redact(str(exc)))
        return {
            "synced": False,
            "reason": "sqlite_error",
            "detail": secret_redactor.redact(str(exc)),
            "synced_platforms": [],
            "removed_platforms": [],
        }
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def get_router_active_platforms(*, db_path: Path | None = None) -> dict[str, Any]:
    """Read-only inspection of enabled provider platforms and key counts in Model Router's `freeapi.db`."""
    target_db = resolve_router_db_path(db_path)
    if target_db is None:
        return {"available": False, "platforms": [], "platform_counts": {}}

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{target_db.as_uri()}?mode=ro", uri=True, timeout=1.0)
        if not _table_exists(conn, "api_keys"):
            return {"available": False, "platforms": [], "platform_counts": {}}
        rows = conn.execute(
            "SELECT platform, COUNT(*) FROM api_keys WHERE enabled = 1 AND length(encrypted_key) > 0 GROUP BY platform"
        ).fetchall()
        platform_counts: dict[str, int] = {}
        for r in rows:
            if r and r[0]:
                plat = str(r[0]).strip().lower()
                platform_counts[plat] = int(r[1] or 0)
        platforms = sorted(platform_counts.keys())
        res: dict[str, Any] = {"available": True, "platforms": platforms}
        if any(c > 1 for c in platform_counts.values()):
            res["platform_counts"] = platform_counts
        return res
    except Exception:
        return {"available": False, "platforms": []}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
