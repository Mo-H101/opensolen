"""
Windows DPAPI + AES-256-GCM encrypted `secrets.vault` for OpenSolen v2.0 (Milestone 2.2 / SPEC_04).

Envelope architecture:
- Random 32-byte Data Encryption Key (DEK) wrapped via Win32 DPAPI
  `CryptProtectData` (`pPromptStruct=None`, `dwFlags=CRYPTPROTECT_UI_FORBIDDEN [0x01]`,
  user-scope ONLY — NEVER `CRYPTPROTECT_LOCAL_MACHINE`), bound with app-domain
  entropy derived from `brand.slug + ":secrets.vault.v1"`.
- On non-Windows CI (Linux GitHub Actions), a clearly marked pluggable key
  protector enables full AES-256-GCM envelope, AAD tamper, rotation, and
  redaction testing without `crypt32.dll`, while Windows ALWAYS uses real Win32 DPAPI.
- Payload JSON encrypted with `AESGCM` (AES-256-GCM) + fresh 12-byte CSPRNG nonce per write.
- AAD binds `magic` (`OPENSOLEN_VAULT`), `version` (`1`), `key_epoch` (monotonic int),
  and `sha256(wrapped_dek)` so any bit flip, header edit, or cross-blob swap fails
  authentication immediately with `VaultTamperError`.
- Windows NTFS user-only DACL (inheritance disabled, current user full control only)
  + crash-safe atomic write (`.tmp.<uuid>` -> flush + fsync -> close -> DACL ->
  `os.replace()` with `PermissionError (5, 32)` backoff retry).
"""

from __future__ import annotations

import abc
import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Mapping
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.brand import get_brand
from app.core.config import settings
from app.core.redaction import secret_redactor

logger = logging.getLogger("opensolen.vault")

VAULT_MAGIC_STR = "OPENSOLEN_VAULT"
VAULT_MAGIC = b"OPENSOLEN_VAULT"
VAULT_VERSION = 1
CRYPTPROTECT_UI_FORBIDDEN = 0x01
_BACKOFF_DELAYS_SECONDS: tuple[float, ...] = (0.02, 0.04, 0.08, 0.16, 0.32, 0.32)

# Known secret key names and suffixes for guided `.env` migration
KNOWN_ENV_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "FREELLMAPI_API_KEY",
        "OPENSOLEN_ACCESS_TOKEN",
        "OPENSOLEN_ACCESS_PASSPHRASE_HASH",
        "ENCRYPTION_KEY",
        "GITHUB_PERSONAL_ACCESS_TOKEN",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GROQ_API_KEY",
        "DEEPSEEK_API_KEY",
        "OPENROUTER_API_KEY",
        "NVIDIA_API_KEY",
        "MISTRAL_API_KEY",
        "COHERE_API_KEY",
        "TOGETHER_API_KEY",
        "PERPLEXITY_API_KEY",
        "HF_TOKEN",
        "HUGGINGFACE_API_KEY",
        "IMAP_PASSWORD",
        "SMTP_PASSWORD",
        "EMAIL_PASSWORD",
    }
)

_ENV_SECRET_SUFFIXES: tuple[str, ...] = (
    "_API_KEY",
    "_ACCESS_TOKEN",
    "_SECRET",
    "_SECRET_KEY",
    "_TOKEN",
    "_PASSWORD",
    "_PASSWD",
    "_PRIVATE_KEY",
    "_ENCRYPTION_KEY",
)

_ENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


class VaultError(Exception):
    """Base error for secrets vault operations."""


class VaultTamperError(VaultError):
    """Raised when vault AAD, GCM tag, header, or epoch integrity checks fail."""


class VaultNotFoundError(VaultError):
    """Raised when an expected vault file does not exist."""


def vault_dpapi_entropy() -> bytes:
    """Return app-domain DPAPI entropy derived from `brand.slug` + `'secrets.vault.v1'`."""
    slug = get_brand().slug
    return f"{slug}:secrets.vault.v1".encode("utf-8")


def build_vault_aad(
    *,
    magic: bytes,
    version: int,
    key_epoch: int,
    wrapped_dek: bytes,
) -> bytes:
    """Construct canonical Associated Authenticated Data (AAD) for AES-256-GCM."""
    dek_hash = hashlib.sha256(wrapped_dek).hexdigest()
    return (
        magic
        + f"|v={int(version)}|epoch={int(key_epoch)}|dek={dek_hash}".encode("ascii")
    )


# ---------------------------------------------------------------------------
# Pluggable Key Protector (Real Win32 DPAPI on Windows; CI Fallback on POSIX)
# ---------------------------------------------------------------------------


class KeyProtector(abc.ABC):
    """Abstract DEK wrapper/unwrapper."""

    backend_name: str = "abstract"

    @abc.abstractmethod
    def protect(self, raw_key: bytes, entropy: bytes) -> bytes:
        raise NotImplementedError

    @abc.abstractmethod
    def unprotect(self, protected_blob: bytes, entropy: bytes) -> bytes:
        raise NotImplementedError


if sys.platform == "win32":

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32

    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),  # pDataIn
        wintypes.LPCWSTR,  # szDataDescr
        ctypes.POINTER(_DATA_BLOB),  # pOptionalEntropy
        ctypes.c_void_p,  # pvReserved
        ctypes.c_void_p,  # pPromptStruct (MUST be None)
        wintypes.DWORD,  # dwFlags (CRYPTPROTECT_UI_FORBIDDEN = 0x01)
        ctypes.POINTER(_DATA_BLOB),  # pDataOut
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL

    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),  # pDataIn
        ctypes.c_void_p,  # ppszDataDescr
        ctypes.POINTER(_DATA_BLOB),  # pOptionalEntropy
        ctypes.c_void_p,  # pvReserved
        ctypes.c_void_p,  # pPromptStruct (MUST be None)
        wintypes.DWORD,  # dwFlags (CRYPTPROTECT_UI_FORBIDDEN = 0x01)
        ctypes.POINTER(_DATA_BLOB),  # pDataOut
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL

    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p


class WindowsDPAPIKeyProtector(KeyProtector):
    """Real Win32 user-scope DPAPI key protector (`CryptProtectData` / `CryptUnprotectData`)."""

    backend_name: str = "windows_dpapi"

    def protect(self, raw_key: bytes, entropy: bytes) -> bytes:
        if sys.platform != "win32":
            raise VaultError("WindowsDPAPIKeyProtector is only available on Windows.")
        if not raw_key:
            raise ValueError("raw_key must be non-empty.")

        in_buf = ctypes.create_string_buffer(raw_key, len(raw_key))
        in_blob = _DATA_BLOB(len(raw_key), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))

        ent_buf = ctypes.create_string_buffer(entropy, len(entropy))
        ent_blob = _DATA_BLOB(len(entropy), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))

        out_blob = _DATA_BLOB()
        ok = _crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            f"{get_brand().display_name} Secrets Vault DEK",
            ctypes.byref(ent_blob),
            None,
            None,  # pPromptStruct = None
            CRYPTPROTECT_UI_FORBIDDEN,  # 0x01 — NEVER CRYPTPROTECT_LOCAL_MACHINE
            ctypes.byref(out_blob),
        )
        if not ok:
            err = ctypes.GetLastError()
            raise VaultError(f"Win32 CryptProtectData failed (error={err}).")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            if out_blob.pbData:
                _kernel32.LocalFree(out_blob.pbData)

    def unprotect(self, protected_blob: bytes, entropy: bytes) -> bytes:
        if sys.platform != "win32":
            raise VaultError("WindowsDPAPIKeyProtector is only available on Windows.")
        if not protected_blob:
            raise VaultTamperError("Empty DPAPI protected blob.")

        in_buf = ctypes.create_string_buffer(protected_blob, len(protected_blob))
        in_blob = _DATA_BLOB(
            len(protected_blob), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char))
        )

        ent_buf = ctypes.create_string_buffer(entropy, len(entropy))
        ent_blob = _DATA_BLOB(len(entropy), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))

        out_blob = _DATA_BLOB()
        ok = _crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(ent_blob),
            None,
            None,  # pPromptStruct = None
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            err = ctypes.GetLastError()
            raise VaultTamperError(f"Win32 CryptUnprotectData failed (error={err}).")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            if out_blob.pbData:
                _kernel32.LocalFree(out_blob.pbData)


class PosixFallbackKeyProtector(KeyProtector):
    """Non-Windows CI/POSIX fallback key protector (AES-256-GCM KEK wrapper).

    Used ONLY on non-Windows platforms (e.g., Linux GitHub Actions CI) so the full
    AES-256-GCM envelope, AAD tamper, rotation, and redaction suites run without
    Win32 `crypt32.dll`. Windows ALWAYS uses `WindowsDPAPIKeyProtector`.
    """

    backend_name: str = "posix_ci_fallback"

    def __init__(self, master_secret: bytes | None = None) -> None:
        if master_secret is not None:
            self._master = master_secret
        else:
            uid = str(os.getuid()) if hasattr(os, "getuid") else "0"
            seed = f"opensolen-posix-ci-fallback:{uid}:{Path.home()}".encode("utf-8")
            self._master = hashlib.sha256(seed).digest()

    def _derive_kek(self, entropy: bytes) -> bytes:
        return hashlib.sha256(self._master + b"|kek|" + entropy).digest()

    def protect(self, raw_key: bytes, entropy: bytes) -> bytes:
        kek = self._derive_kek(entropy)
        nonce = secrets.token_bytes(12)
        ct = AESGCM(kek).encrypt(nonce, raw_key, entropy)
        return nonce + ct

    def unprotect(self, protected_blob: bytes, entropy: bytes) -> bytes:
        if len(protected_blob) < 28:
            raise VaultTamperError("Truncated wrapped DEK blob.")
        kek = self._derive_kek(entropy)
        nonce, ct = protected_blob[:12], protected_blob[12:]
        try:
            return AESGCM(kek).decrypt(nonce, ct, entropy)
        except InvalidTag as exc:
            raise VaultTamperError("Wrapped DEK authentication failed.") from exc


def get_default_key_protector() -> KeyProtector:
    """Return real Win32 DPAPI protector on Windows; CI fallback on non-Windows."""
    if sys.platform == "win32":
        return WindowsDPAPIKeyProtector()
    return PosixFallbackKeyProtector()


# ---------------------------------------------------------------------------
# Windows User-Only NTFS DACL & Crash-Safe Atomic Binary Write
# ---------------------------------------------------------------------------


def _get_current_windows_user_sid() -> str | None:
    """Resolve the current Windows user's SID string (e.g., 'S-1-5-21-...') via Win32 API."""
    if sys.platform != "win32":
        return None
    try:
        advapi32 = ctypes.windll.advapi32
        kernel32 = ctypes.windll.kernel32

        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE

        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL

        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL

        advapi32.ConvertSidToStringSidW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.LPWSTR),
        ]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

        TOKEN_QUERY = 0x0008
        TokenUser = 1

        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)
        ):
            return None
        try:
            needed = wintypes.DWORD(0)
            advapi32.GetTokenInformation(token, TokenUser, None, 0, ctypes.byref(needed))
            if needed.value == 0:
                return None
            buf = ctypes.create_string_buffer(needed.value)
            if not advapi32.GetTokenInformation(
                token, TokenUser, buf, needed.value, ctypes.byref(needed)
            ):
                return None
            # TOKEN_USER starts with SID_AND_ATTRIBUTES { PSID Sid; DWORD Attributes; }
            sid_ptr = ctypes.c_void_p.from_buffer(buf).value
            if not sid_ptr:
                return None
            str_sid = wintypes.LPWSTR()
            if not advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(str_sid)):
                return None
            try:
                return str_sid.value
            finally:
                kernel32.LocalFree(str_sid)
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        return None


def apply_user_only_dacl(path: Path) -> bool:
    """Restrict *path* to current user only (Windows NTFS DACL with inheritance disabled; 0600 on POSIX)."""
    resolved = Path(path).resolve()
    if sys.platform != "win32":
        try:
            os.chmod(resolved, 0o600)
            return True
        except OSError:
            return False

    sid = _get_current_windows_user_sid()
    principal = f"*{sid}" if sid else os.environ.get("USERNAME", "")
    if not principal:
        return False

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [
                "icacls",
                str(resolved),
                "/inheritance:r",
                "/grant:r",
                f"{principal}:(F)",
            ],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=15,
            creationflags=creationflags,
            check=False,
        )
        return proc.returncode == 0
    except Exception as exc:
        logger.warning("Failed to apply user-only NTFS DACL to %s: %s", resolved.name, exc)
        return False


def atomic_write_bytes(
    target: Path,
    payload: bytes,
    *,
    apply_dacl: bool = False,
    sleep_fn=time.sleep,
) -> None:
    """Crash-safe atomic binary write with Windows PermissionError (5, 32) backoff retry."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".tmp.{uuid.uuid4().hex}"

    try:
        with tmp_path.open("wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())

        if apply_dacl:
            apply_user_only_dacl(tmp_path)

        last_exc: PermissionError | None = None
        for attempt, delay in enumerate(_BACKOFF_DELAYS_SECONDS):
            try:
                os.replace(tmp_path, target)
                if apply_dacl:
                    apply_user_only_dacl(target)
                return
            except PermissionError as exc:
                winerror = getattr(exc, "winerror", None)
                if winerror not in (5, 32):
                    raise
                last_exc = exc
                if attempt < len(_BACKOFF_DELAYS_SECONDS) - 1:
                    sleep_fn(delay)
        assert last_exc is not None
        raise last_exc
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# SecretsVault (DPAPI-wrapped DEK + AES-256-GCM + AAD + Key Epoch Rotation)
# ---------------------------------------------------------------------------


class SecretsVault:
    """Encrypted secrets store backed by `<app_data_dir>/secrets.vault`."""

    def __init__(
        self,
        vault_path: Path | None = None,
        *,
        protector: KeyProtector | None = None,
        auto_register_redactor: bool = True,
    ) -> None:
        self._explicit_path = Path(vault_path).resolve() if vault_path is not None else None
        self._protector = protector if protector is not None else get_default_key_protector()
        self._auto_register_redactor = auto_register_redactor
        self._lock = threading.RLock()
        self._min_key_epoch: int = 0
        self._cached_dek: bytes | None = None
        self._cached_wrapped_dek: bytes | None = None
        self._cached_epoch: int = 0

    @property
    def path(self) -> Path:
        if self._explicit_path is not None:
            return self._explicit_path
        return settings.vault_path

    @property
    def protector_name(self) -> str:
        return self._protector.backend_name

    def exists(self) -> bool:
        return self.path.is_file()

    def _parse_and_decrypt_envelope(self, raw_bytes: bytes) -> tuple[dict[str, str], int, bytes, bytes]:
        try:
            envelope = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise VaultTamperError("Vault file is not valid UTF-8 JSON.") from exc

        if not isinstance(envelope, dict):
            raise VaultTamperError("Vault envelope must be a JSON object.")

        magic_str = envelope.get("magic")
        version = envelope.get("version")
        key_epoch = envelope.get("key_epoch")
        wrapped_dek_b64 = envelope.get("wrapped_dek")
        nonce_b64 = envelope.get("nonce")
        ciphertext_b64 = envelope.get("ciphertext")

        if magic_str != VAULT_MAGIC_STR:
            raise VaultTamperError(f"Invalid vault magic header: {magic_str!r}.")
        if not isinstance(version, int) or isinstance(version, bool) or version != VAULT_VERSION:
            raise VaultTamperError(f"Unsupported vault version: {version!r}.")
        if not isinstance(key_epoch, int) or isinstance(key_epoch, bool) or key_epoch < 1:
            raise VaultTamperError(f"Invalid vault key_epoch: {key_epoch!r}.")
        if key_epoch < self._min_key_epoch:
            raise VaultTamperError(
                f"Vault key_epoch rollback/replay detected (got {key_epoch}, expected >= {self._min_key_epoch})."
            )

        if not all(isinstance(x, str) and x for x in (wrapped_dek_b64, nonce_b64, ciphertext_b64)):
            raise VaultTamperError("Vault envelope is missing required cryptographic fields.")

        try:
            wrapped_dek = base64.b64decode(wrapped_dek_b64, validate=True)
            nonce = base64.b64decode(nonce_b64, validate=True)
            ciphertext = base64.b64decode(ciphertext_b64, validate=True)
        except Exception as exc:
            raise VaultTamperError("Vault envelope contains malformed base64 fields.") from exc

        if len(nonce) != 12:
            raise VaultTamperError(f"Invalid AES-GCM nonce length: {len(nonce)} (expected 12).")

        entropy = vault_dpapi_entropy()
        dek = self._protector.unprotect(wrapped_dek, entropy)
        if len(dek) != 32:
            raise VaultTamperError("Unwrapped DEK has invalid length (expected 32 bytes).")

        aad = build_vault_aad(
            magic=VAULT_MAGIC,
            version=version,
            key_epoch=key_epoch,
            wrapped_dek=wrapped_dek,
        )
        try:
            plaintext = AESGCM(dek).decrypt(nonce, ciphertext, aad)
        except InvalidTag as exc:
            raise VaultTamperError(
                "Vault AES-256-GCM authentication failed (tampered ciphertext, nonce, or AAD)."
            ) from exc

        try:
            payload = json.loads(plaintext.decode("utf-8"))
        except Exception as exc:
            raise VaultTamperError("Decrypted vault payload is not valid JSON.") from exc

        if not isinstance(payload, dict):
            raise VaultTamperError("Decrypted vault payload must be a JSON object.")

        secrets_map: dict[str, str] = {}
        for k, v in payload.items():
            if isinstance(k, str) and isinstance(v, str):
                secrets_map[k] = v

        return secrets_map, key_epoch, dek, wrapped_dek

    def load(self) -> dict[str, str]:
        """Decrypt and return all stored secrets (empty dict if vault does not exist yet)."""
        with self._lock:
            target = self.path
            if not target.is_file():
                return {}
            raw_bytes = target.read_bytes()
            secrets_map, key_epoch, dek, wrapped_dek = self._parse_and_decrypt_envelope(raw_bytes)
            self._min_key_epoch = max(self._min_key_epoch, key_epoch)
            self._cached_epoch = key_epoch
            self._cached_dek = dek
            self._cached_wrapped_dek = wrapped_dek
            if self._auto_register_redactor:
                secret_redactor.register_many(secrets_map.values())
            return dict(secrets_map)

    def save(self, secrets_map: Mapping[str, str], *, increment_epoch: bool = False) -> int:
        """Encrypt and atomically write *secrets_map* with user-only NTFS DACL."""
        with self._lock:
            clean_map: dict[str, str] = {}
            for k, v in secrets_map.items():
                if not isinstance(k, str) or not k.strip():
                    continue
                if v is None:
                    continue
                clean_map[k.strip()] = str(v)

            existing_epoch = self._cached_epoch
            if existing_epoch == 0 and self.path.is_file():
                _, existing_epoch, dek, wrapped_dek = self._parse_and_decrypt_envelope(
                    self.path.read_bytes()
                )
                self._cached_epoch = existing_epoch
                self._cached_dek = dek
                self._cached_wrapped_dek = wrapped_dek

            if increment_epoch or self._cached_dek is None or self._cached_wrapped_dek is None or existing_epoch == 0:
                new_epoch = max(existing_epoch, self._min_key_epoch) + 1
                dek = secrets.token_bytes(32)
                wrapped_dek = self._protector.protect(dek, vault_dpapi_entropy())
            else:
                new_epoch = existing_epoch
                dek = self._cached_dek
                wrapped_dek = self._cached_wrapped_dek

            nonce = secrets.token_bytes(12)
            aad = build_vault_aad(
                magic=VAULT_MAGIC,
                version=VAULT_VERSION,
                key_epoch=new_epoch,
                wrapped_dek=wrapped_dek,
            )
            plaintext = json.dumps(clean_map, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ciphertext = AESGCM(dek).encrypt(nonce, plaintext, aad)

            envelope = {
                "magic": VAULT_MAGIC_STR,
                "version": VAULT_VERSION,
                "key_epoch": new_epoch,
                "protector": self._protector.backend_name,
                "wrapped_dek": base64.b64encode(wrapped_dek).decode("ascii"),
                "nonce": base64.b64encode(nonce).decode("ascii"),
                "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
            }
            encoded = json.dumps(envelope, indent=2, sort_keys=True).encode("utf-8")
            atomic_write_bytes(self.path, encoded, apply_dacl=True)

            self._min_key_epoch = max(self._min_key_epoch, new_epoch)
            self._cached_epoch = new_epoch
            self._cached_dek = dek
            self._cached_wrapped_dek = wrapped_dek

            if self._auto_register_redactor:
                secret_redactor.register_many(clean_map.values())

            return new_epoch

    def get(self, key: str, default: str | None = None) -> str | None:
        data = self.load()
        return data.get(key, default)

    def set(self, key: str, value: str) -> None:
        with self._lock:
            data = self.load()
            data[key] = value
            self.save(data)

    def update_many(self, values: Mapping[str, str]) -> int:
        with self._lock:
            data = self.load()
            for k, v in values.items():
                if isinstance(k, str) and k.strip() and v is not None:
                    data[k.strip()] = str(v)
            return self.save(data)

    def delete(self, key: str) -> bool:
        with self._lock:
            data = self.load()
            if key not in data:
                return False
            del data[key]
            self.save(data)
            return True

    def keys(self) -> list[str]:
        """Return sorted non-secret key names currently stored in the vault."""
        return sorted(self.load().keys())

    def rotate_key_epoch(self) -> int:
        """Generate a fresh 32-byte DEK, increment `key_epoch`, re-wrap via DPAPI, and re-encrypt.

        After rotation, replaying any older-epoch vault blob into this vault fails
        with `VaultTamperError`.
        """
        with self._lock:
            data = self.load()
            return self.save(data, increment_epoch=True)

    def ensure_secret(self, key: str, factory: Callable[[], str]) -> str:
        """Return existing secret *key* from vault, or generate, persist, and return it."""
        with self._lock:
            data = self.load()
            existing = data.get(key)
            if existing:
                return existing
            created = factory()
            data[key] = created
            self.save(data)
            return created

    def status(self) -> dict[str, Any]:
        """Return non-secret vault metadata suitable for Settings / Wizard / diagnostics."""
        with self._lock:
            exists = self.exists()
            if not exists:
                return {
                    "exists": False,
                    "protector": self._protector.backend_name,
                    "key_epoch": 0,
                    "key_count": 0,
                    "keys": [],
                }
            data = self.load()
            return {
                "exists": True,
                "protector": self._protector.backend_name,
                "key_epoch": self._cached_epoch,
                "key_count": len(data),
                "keys": sorted(data.keys()),
            }


# ---------------------------------------------------------------------------
# Core Secrets Wiring & Guided `.env` Importer
# ---------------------------------------------------------------------------


_default_vault_lock = threading.Lock()
_default_vault: SecretsVault | None = None


def get_vault() -> SecretsVault:
    global _default_vault
    with _default_vault_lock:
        if _default_vault is None:
            _default_vault = SecretsVault()
        return _default_vault


def ensure_core_vault_secrets(vault: SecretsVault | None = None) -> dict[str, str]:
    """Ensure `remote_session_hmac_key` and router `ENCRYPTION_KEY` exist in `secrets.vault`."""
    active = vault or get_vault()
    with active._lock:
        data = active.load()
        changed = False
        if not data.get("remote_session_hmac_key"):
            data["remote_session_hmac_key"] = secrets.token_hex(32)
            changed = True
        if not data.get("ENCRYPTION_KEY"):
            data["ENCRYPTION_KEY"] = secrets.token_hex(32)
            changed = True
        if changed or not active.exists():
            active.save(data)
        return {
            "remote_session_hmac_key": data["remote_session_hmac_key"],
            "ENCRYPTION_KEY": data["ENCRYPTION_KEY"],
        }


def is_env_secret_key(key: str) -> bool:
    """Return True when an environment variable name represents a secret credential."""
    upper = (key or "").strip().upper()
    if not upper:
        return False
    if upper in KNOWN_ENV_SECRET_KEYS:
        return True
    return any(upper.endswith(suffix) for suffix in _ENV_SECRET_SUFFIXES)


def _strip_env_quotes(raw_val: str) -> str:
    val = raw_val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1]
    # Strip trailing inline comments for unquoted values
    if " #" in val:
        val = val.split(" #", 1)[0].strip()
    return val


def import_secrets_from_env(
    env_path: Path,
    vault: SecretsVault | None = None,
) -> dict[str, Any]:
    """Guided `.env` importer:
    1. Parses known secret keys (`*_API_KEY`, `OPENSOLEN_ACCESS_TOKEN`, `FREELLMAPI_API_KEY`, etc.).
    2. Writes them into `secrets.vault`.
    3. Verifies round-trip decryption from disk before touching `.env`.
    4. Scrubs/removes secret values from the source `.env` file atomically
       WITHOUT leaving any `.env.bak` file behind.
    """
    target_env = Path(env_path).resolve()
    active_vault = vault or get_vault()

    if not target_env.is_file():
        return {
            "imported_keys": [],
            "skipped_keys": [],
            "scrubbed_env": False,
            "key_epoch": active_vault.status()["key_epoch"],
            "detail": "Source .env file not found.",
        }

    raw_lines = target_env.read_text(encoding="utf-8").splitlines(keepends=True)
    discovered: dict[str, str] = {}
    skipped_keys: list[str] = []
    scrubbed_lines: list[str] = []

    for line in raw_lines:
        match = _ENV_LINE_RE.match(line)
        if not match:
            scrubbed_lines.append(line)
            continue

        key = match.group(1)
        raw_val = match.group(2)
        if not is_env_secret_key(key):
            scrubbed_lines.append(line)
            continue

        parsed_val = _strip_env_quotes(raw_val)
        if not parsed_val:
            skipped_keys.append(key)
            scrubbed_lines.append(line)
            continue

        discovered[key] = parsed_val
        # Scrub secret value in-place (keep key commented/empty with no secret material)
        newline = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        scrubbed_lines.append(f"{key}={newline}")

    if not discovered:
        return {
            "imported_keys": [],
            "skipped_keys": sorted(set(skipped_keys)),
            "scrubbed_env": False,
            "key_epoch": active_vault.status()["key_epoch"],
        }

    # 1. Write secrets into vault
    key_epoch = active_vault.update_many(discovered)

    # 2. Verify round-trip decryption from disk BEFORE scrubbing `.env`
    verified = active_vault.load()
    for k, expected in discovered.items():
        if verified.get(k) != expected:
            raise VaultError(f"Round-trip vault verification failed for key '{k}'.")

    # 3. Atomically scrub `.env` without leaving any `.env.bak` file behind
    scrubbed_bytes = "".join(scrubbed_lines).encode("utf-8")
    atomic_write_bytes(target_env, scrubbed_bytes, apply_dacl=False)

    bak_candidate = target_env.with_name(target_env.name + ".bak")
    if bak_candidate.exists():
        try:
            bak_candidate.unlink()
        except OSError:
            pass

    return {
        "imported_keys": sorted(discovered.keys()),
        "skipped_keys": sorted(set(skipped_keys)),
        "scrubbed_env": True,
        "key_epoch": key_epoch,
    }
