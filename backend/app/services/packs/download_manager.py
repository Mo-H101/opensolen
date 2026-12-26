"""
Persistent FastAPI DownloadManager for Tier 2 Optional Packs (Milestone 4.1 / SPEC_04 §5).

Supply-Chain Security Invariants:
1. HTTPS-only allowlisted CDN hosts (`ALLOWED_PACK_HOSTS`):
   - `github.com`
   - `objects.githubusercontent.com`
   - `release-assets.githubusercontent.com`
   - `huggingface.co`
   - `cdn-lfs.huggingface.co`
   - `cdn-lfs-us-1.huggingface.co`
   - `cas-bridge.xethub.hf.co`
2. Strict Redirect & SSRF Validation:
   - Uses `follow_redirects=False` (max 5 hops).
   - Validates EVERY hop's scheme (`https`), exact allowlisted host, and DNS-resolved
     public IP (reusing M2.3 `validate_target_host_port`) before reading any bytes.
3. Disk-Space Guard:
   - Requires `free_bytes >= (selected_total_bytes * 2) + 500 MiB` before starting.
4. HTTP Range Pause/Resume/Retry:
   - Persists download state atomically in `<app_data_dir>/packs/state.json`
     (`queued`, `downloading`, `paused`, `verifying`, `extracting`, `installed`,
     `failed`, `cancelled`).
   - Streams chunks to `<app_data_dir>/packs/.staging/<pack_id>/archive.part` and
     resumes via `Range: bytes=<offset>-`.
5. Safe Archive Extraction & Mandatory SHA-256 Verification:
   - Verifies full archive SHA-256 before extraction.
   - `.tar.*`: Explicit symlink/hardlink/device/traversal/ADS/reserved-name rejection
     + Python 3.12+ PEP 706 `tarfile.extractall(..., filter='data')`.
   - `.zip`: Hardened streaming validator blocking symlinks, Zip-Slip, NTFS ADS `:`,
     Windows reserved device names, and Zip-Bombs without trusting `ZipInfo.file_size`.
   - Verifies EVERY `verified_executables` SHA-256 before atomic move into
     `<app_data_dir>/packs/<pack_id>/` AND immediately before spawning via
     `verify_pack_executable(pack_id, rel_path)`.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import tarfile
import threading
import time
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urljoin, urlsplit
import zipfile

import httpx

from app.core.config import settings
from app.core.node_runtime import (
    prepend_bundled_node_to_env,
    resolve_node_executable,
    resolve_npx_command,
    resolve_npx_executable,
)
from app.core.vault import atomic_write_bytes
from app.services.backup import (
    MAX_COMPRESSION_RATIO,
    MAX_ZIP_ENTRIES,
    RATIO_CHECK_MIN_BYTES,
    ZIP_CHUNK_SIZE,
    _is_zip_symlink,
)
from app.services.memory_engine.storage import WINDOWS_RESERVED_NAMES
from app.services.security.ssrf_proxy import (
    DnsResolver,
    SSRFPolicyError,
    validate_target_host_port,
)

logger = logging.getLogger("opensolen.packs")

MANIFEST_PATH = Path(__file__).resolve().parent / "packs-manifest.json"

ALLOWED_PACK_HOSTS: frozenset[str] = frozenset(
    {
        "github.com",
        "raw.githubusercontent.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "huggingface.co",
        "cdn-lfs.huggingface.co",
        "cdn-lfs-us-1.huggingface.co",
        "cdn-lfs.hf.co",
        "cdn-lfs-us-1.hf.co",
        "cdn-lfs-eu-1.hf.co",
        "cas-bridge.xethub.hf.co",
        "transfer.xethub.hf.co",
        "cdn.playwright.dev",
        "playwright.azureedge.net",
    }
)

# Explicit trusted HuggingFace CDN suffixes (dot-prefixed so lookalikes like
# `evil-hf.co` or `hf.co.evil.com` are always rejected).
ALLOWED_PACK_HOST_SUFFIXES: tuple[str, ...] = (
    ".cdn.hf.co",
    ".xethub.hf.co",
    ".huggingface.co",
)


def is_allowed_pack_host(host: str) -> bool:
    """Return True iff *host* is an exact trusted host or a subdomain of an allowed HuggingFace CDN suffix."""
    normalized = (host or "").strip().rstrip(".").lower()
    if not normalized:
        return False
    if normalized in ALLOWED_PACK_HOSTS:
        return True
    for suffix in ALLOWED_PACK_HOST_SUFFIXES:
        if normalized.endswith(suffix) and len(normalized) > len(suffix):
            return True
    return False

MAX_REDIRECT_HOPS = 5
_REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})
DISK_SPACE_RESERVE_BYTES = 500 * 1024 * 1024  # 500 MiB
MAX_PACK_UNPACKED_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB safety cap
MAX_PACK_FILE_BYTES = 1 * 1024 * 1024 * 1024  # 1 GiB per-file safety cap
STREAM_CHUNK_BYTES = 64 * 1024

VALID_PACK_STATES: frozenset[str] = frozenset(
    {
        "not_installed",
        "queued",
        "downloading",
        "paused",
        "verifying",
        "extracting",
        "installed",
        "failed",
        "cancelled",
    }
)


class PackError(Exception):
    """Base error for Tier 2 pack management."""

    code: str = "pack_error"


class PackSecurityError(PackError):
    """Raised when a pack URL, redirect, or archive violates supply-chain security policy."""

    code: str = "pack_security_error"


class PackIntegrityError(PackError):
    """Raised when archive or executable SHA-256 verification fails."""

    code: str = "pack_integrity_error"


class InsufficientDiskSpaceError(PackError):
    """Raised when available disk space is below `(selected_total_bytes * 2) + 500 MiB`."""

    code: str = "insufficient_disk_space"

    def __init__(self, required_bytes: int, free_bytes: int) -> None:
        self.required_bytes = int(required_bytes)
        self.free_bytes = int(free_bytes)
        super().__init__(
            f"Insufficient disk space: need {required_bytes} bytes "
            f"((pack_size * 2) + 500 MiB), but only {free_bytes} bytes free."
        )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def compute_file_sha256(path: Path) -> str:
    """Compute lowercase SHA-256 hex digest of a file using streaming 64 KB reads."""
    hasher = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while True:
            chunk = fh.read(STREAM_CHUNK_BYTES)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest().lower()


def load_packs_manifest(manifest_path: Path | None = None) -> dict[str, Any]:
    """Load the pinned `packs-manifest.json` catalog."""
    target = Path(manifest_path).resolve() if manifest_path is not None else MANIFEST_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("packs"), list):
        raise PackError("Invalid packs-manifest.json structure.")
    return data


def _validate_archive_member_path(raw_name: str) -> str:
    """Validate a pack archive member path against traversal, ADS, and Windows reserved names."""
    if not raw_name or "\x00" in raw_name or any(ord(ch) < 32 for ch in raw_name):
        raise PackSecurityError(f"Invalid pack archive member path: {raw_name!r}")

    if raw_name.startswith(("/", "\\")):
        raise PackSecurityError(f"Absolute path rejected in pack archive: {raw_name!r}")

    if ":" in raw_name:
        raise PackSecurityError(
            f"Colon / NTFS Alternate Data Stream / drive path rejected in pack archive: {raw_name!r}"
        )

    normalized = raw_name.replace("\\", "/")
    if normalized.endswith("/"):
        normalized = normalized.rstrip("/")
        if not normalized:
            return ""

    parts = [p for p in normalized.split("/") if p]
    for part in parts:
        if part in (".", ".."):
            raise PackSecurityError(f"Path traversal segment rejected in pack archive: {raw_name!r}")
        if part.endswith((" ", ".")):
            raise PackSecurityError(f"Trailing dot/space segment rejected in pack archive: {raw_name!r}")
        stem = part.split(".", 1)[0].strip().lower()
        if stem in WINDOWS_RESERVED_NAMES:
            raise PackSecurityError(f"Windows reserved device name rejected in pack archive: {raw_name!r}")

    return PurePosixPath(*parts).as_posix()


def extract_pack_zip_safely(
    zip_path: Path,
    extract_dir: Path,
    *,
    max_entries: int = MAX_ZIP_ENTRIES,
    max_file_bytes: int = MAX_PACK_FILE_BYTES,
    max_total_bytes: int = MAX_PACK_UNPACKED_BYTES,
    max_compression_ratio: float = MAX_COMPRESSION_RATIO,
    ratio_min_bytes: int = RATIO_CHECK_MIN_BYTES,
) -> list[str]:
    """Hardened streaming `.zip` extractor (reuses M2.2 Zip-Slip / ADS / symlink / Zip-Bomb guards)."""
    resolved_zip = Path(zip_path).resolve()
    resolved_root = Path(extract_dir).resolve()
    resolved_root.mkdir(parents=True, exist_ok=True)

    if not zipfile.is_zipfile(resolved_zip):
        raise PackSecurityError("Downloaded pack file is not a valid ZIP archive.")

    extracted: list[str] = []
    total_bytes = 0

    with zipfile.ZipFile(resolved_zip, mode="r") as zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise PackSecurityError(
                f"Pack ZIP exceeds maximum entry count ({len(infos)} > {max_entries})."
            )

        for info in infos:
            if _is_zip_symlink(info):
                raise PackSecurityError(f"Symlink entry rejected in pack ZIP: {info.filename!r}")

            rel_posix = _validate_archive_member_path(info.filename)
            if not rel_posix:
                continue

            if info.is_dir():
                target_dir = (resolved_root / Path(*rel_posix.split("/"))).resolve()
                if not target_dir.is_relative_to(resolved_root):
                    raise PackSecurityError(f"Extracted directory escapes pack root: {rel_posix!r}")
                target_dir.mkdir(parents=True, exist_ok=True)
                continue

            dest_path = (resolved_root / Path(*rel_posix.split("/"))).resolve()
            if not dest_path.is_relative_to(resolved_root):
                raise PackSecurityError(f"Extracted file escapes pack root: {rel_posix!r}")
            dest_path.parent.mkdir(parents=True, exist_ok=True)

            entry_bytes = 0
            compressed_size = int(info.compress_size)
            with zf.open(info, mode="r") as src, dest_path.open("wb") as dst:
                while True:
                    chunk = src.read(ZIP_CHUNK_SIZE)
                    if not chunk:
                        break
                    entry_bytes += len(chunk)
                    total_bytes += len(chunk)

                    if entry_bytes > max_file_bytes:
                        raise PackSecurityError(
                            f"Pack ZIP member '{rel_posix}' exceeds per-file cap ({max_file_bytes} bytes)."
                        )
                    if total_bytes > max_total_bytes:
                        raise PackSecurityError(
                            f"Pack ZIP exceeds total uncompressed cap ({max_total_bytes} bytes)."
                        )
                    if entry_bytes >= ratio_min_bytes:
                        denom = max(1, compressed_size)
                        if (entry_bytes / denom) > max_compression_ratio:
                            raise PackSecurityError(
                                f"Pack ZIP member '{rel_posix}' exceeds max compression ratio ({max_compression_ratio}:1)."
                            )
                    dst.write(chunk)

            extracted.append(rel_posix)

    return extracted


def extract_pack_tar_safely(
    tar_path: Path,
    extract_dir: Path,
    *,
    max_entries: int = MAX_ZIP_ENTRIES,
    max_file_bytes: int = MAX_PACK_FILE_BYTES,
    max_total_bytes: int = MAX_PACK_UNPACKED_BYTES,
) -> list[str]:
    """Hardened `.tar.*` extractor using Python 3.12+ PEP 706 `filter='data'` + strict pre-checks."""
    resolved_tar = Path(tar_path).resolve()
    resolved_root = Path(extract_dir).resolve()
    resolved_root.mkdir(parents=True, exist_ok=True)

    extracted: list[str] = []
    total_bytes = 0

    try:
        with tarfile.open(resolved_tar, mode="r:*") as tf:
            members = tf.getmembers()
            if len(members) > max_entries:
                raise PackSecurityError(
                    f"Pack tar archive exceeds maximum entry count ({len(members)} > {max_entries})."
                )

            safe_members: list[tarfile.TarInfo] = []
            for member in members:
                if member.issym() or member.islnk():
                    raise PackSecurityError(
                        f"Symlink/hardlink entry rejected in pack tar archive: {member.name!r}"
                    )
                if member.ischr() or member.isblk() or member.isfifo() or member.isdev():
                    raise PackSecurityError(
                        f"Special device entry rejected in pack tar archive: {member.name!r}"
                    )
                if not (member.isfile() or member.isdir()):
                    raise PackSecurityError(
                        f"Unsupported tar member type rejected: {member.name!r}"
                    )

                rel_posix = _validate_archive_member_path(member.name)
                if not rel_posix:
                    continue

                dest_path = (resolved_root / Path(*rel_posix.split("/"))).resolve()
                if not dest_path.is_relative_to(resolved_root):
                    raise PackSecurityError(
                        f"Tar member escapes extraction root: {member.name!r}"
                    )

                if member.isfile():
                    if member.size < 0 or member.size > max_file_bytes:
                        raise PackSecurityError(
                            f"Tar member '{rel_posix}' exceeds per-file size cap."
                        )
                    total_bytes += member.size
                    if total_bytes > max_total_bytes:
                        raise PackSecurityError(
                            f"Pack tar archive exceeds total uncompressed cap ({max_total_bytes} bytes)."
                        )
                    extracted.append(rel_posix)

                safe_members.append(member)

            # Mandatory PEP 706 filter='data' extraction
            tf.extractall(path=resolved_root, members=safe_members, filter="data")
    except PackSecurityError:
        raise
    except (tarfile.TarError, OSError) as exc:
        raise PackSecurityError(f"Pack tar extraction rejected: {exc}") from exc

    return extracted


async def validate_pack_url(
    raw_url: str,
    *,
    dns_resolver: Optional[DnsResolver] = None,
) -> tuple[str, str, int, str]:
    """Validate a pack download URL against HTTPS-only, exact CDN host allowlist, and SSRF public-IP rules."""
    url_str = (raw_url or "").strip()
    if not url_str:
        raise PackSecurityError("Empty pack download URL.")

    parsed = urlsplit(url_str)
    scheme = (parsed.scheme or "").lower()
    if scheme != "https":
        raise PackSecurityError(
            f"Blocked non-HTTPS pack download URL scheme '{scheme or 'none'}://' (HTTPS required)."
        )

    if parsed.username or parsed.password:
        raise PackSecurityError("Credentials in pack download URL are forbidden.")

    host = (parsed.hostname or "").strip().rstrip(".").lower()
    if not host:
        raise PackSecurityError("Pack download URL is missing a hostname.")

    if not is_allowed_pack_host(host):
        raise PackSecurityError(
            f"Blocked disallowed pack download host '{host}'. Allowed hosts: {sorted(ALLOWED_PACK_HOSTS)} or suffixes {ALLOWED_PACK_HOST_SUFFIXES}"
        )

    port = parsed.port or 443
    try:
        resolved_ip = await validate_target_host_port(
            host,
            port,
            dns_resolver=dns_resolver,
        )
    except SSRFPolicyError as exc:
        raise PackSecurityError(f"Pack download URL failed SSRF check: {exc}") from exc

    return scheme, host, port, resolved_ip


class PackDownloadManager:
    """Persistent, supply-chain-hardened download manager for Tier 2 optional packs."""

    def __init__(
        self,
        *,
        packs_root: Path | None = None,
        manifest_path: Path | None = None,
        dns_resolver: Optional[DnsResolver] = None,
        http_transport: Optional[httpx.AsyncBaseTransport] = None,
        disk_usage_fn: Callable[[Path], Any] | None = None,
    ) -> None:
        self._explicit_packs_root = Path(packs_root).resolve() if packs_root is not None else None
        self._manifest_path = Path(manifest_path).resolve() if manifest_path is not None else MANIFEST_PATH
        self._dns_resolver = dns_resolver
        self._http_transport = http_transport
        self._disk_usage_fn = disk_usage_fn or shutil.disk_usage
        self._state_lock = threading.RLock()
        self._active_tasks: dict[str, asyncio.Task[Any]] = {}
        self._active_procs: dict[str, asyncio.subprocess.Process] = {}
        self._pause_flags: dict[str, asyncio.Event] = {}
        self._cancel_flags: dict[str, asyncio.Event] = {}
        if self._explicit_packs_root is not None:
            self.reconcile_interrupted_downloads()

    @property
    def packs_root(self) -> Path:
        if self._explicit_packs_root is not None:
            return self._explicit_packs_root
        return settings.packs_path

    @property
    def staging_root(self) -> Path:
        return (self.packs_root / ".staging").resolve()

    @property
    def state_path(self) -> Path:
        return (self.packs_root / "state.json").resolve()

    def get_manifest(self) -> dict[str, Any]:
        return load_packs_manifest(self._manifest_path)

    def get_pack_spec(self, pack_id: str) -> dict[str, Any]:
        manifest = self.get_manifest()
        for entry in manifest["packs"]:
            if entry.get("id") == pack_id:
                return dict(entry)
        raise KeyError(f"Unknown pack_id '{pack_id}'.")

    def _load_state(self) -> dict[str, dict[str, Any]]:
        with self._state_lock:
            if not self.state_path.is_file():
                return {}
            try:
                raw = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return {
                        str(k): dict(v)
                        for k, v in raw.items()
                        if isinstance(v, dict)
                    }
            except Exception as exc:
                logger.warning("Failed to parse packs state.json: %s", exc)
            return {}

    def _save_state(self, state: dict[str, dict[str, Any]]) -> None:
        with self._state_lock:
            self.packs_root.mkdir(parents=True, exist_ok=True)
            encoded = json.dumps(state, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
            atomic_write_bytes(self.state_path, encoded, apply_dacl=False)

    def reconcile_interrupted_downloads(self) -> list[str]:
        """Transition any stale in-flight pack states left over from an interrupted restart."""
        in_flight = {"queued", "downloading", "verifying", "extracting"}
        reconciled: list[str] = []
        with self._state_lock:
            if not self.state_path.is_file():
                return reconciled
            state = self._load_state()
            changed = False
            for pid, entry in state.items():
                status = str(entry.get("status") or "")
                if status not in in_flight:
                    continue
                active_task = self._active_tasks.get(pid)
                if active_task is not None and not active_task.done():
                    continue
                staging_dir = self.staging_root / pid
                has_part = False
                if staging_dir.is_dir():
                    try:
                        has_part = any(
                            p.is_file() and p.name.endswith(".part") and p.stat().st_size > 0
                            for p in staging_dir.iterdir()
                        )
                    except OSError:
                        has_part = False
                if has_part:
                    entry["status"] = "paused"
                    entry["error"] = None
                    entry["status_detail"] = "Paused by restart — click Resume to continue"
                else:
                    entry["status"] = "failed"
                    entry["error"] = "Download interrupted by restart — click Retry or × to dismiss"
                    entry["status_detail"] = None
                entry["updated_at"] = _utc_now_iso()
                reconciled.append(pid)
                changed = True
            if changed:
                self._save_state(state)
        return reconciled

    def _notify_voice_pack_changed(self, pack_id: str, spec: dict[str, Any] | None = None) -> None:
        """Reset cached TTS engines/audio immediately when a voice pack is installed or removed."""
        category = str((spec or {}).get("category") or "").lower()
        if category == "voice" or pack_id.startswith("voice-"):
            try:
                from app.services import tts as tts_service

                tts_service.reset_tts_engines()
                tts_service.clear_tts_cache()
            except Exception:
                pass

    def _update_pack_state(self, pack_id: str, **updates: Any) -> dict[str, Any]:
        with self._state_lock:
            state = self._load_state()
            entry = state.get(pack_id, {"pack_id": pack_id, "status": "not_installed"})
            entry.update(updates)
            entry["pack_id"] = pack_id
            entry["updated_at"] = _utc_now_iso()
            state[pack_id] = entry
            self._save_state(state)
            return dict(entry)

    def check_disk_space(self, selected_total_bytes: int) -> dict[str, int]:
        """Enforce `(selected_total_bytes * 2) + 500 MiB` free disk space before download."""
        probe_dir = self.packs_root
        probe_dir.mkdir(parents=True, exist_ok=True)
        usage = self._disk_usage_fn(probe_dir)
        free_bytes = int(getattr(usage, "free", 0))
        required_bytes = (max(0, int(selected_total_bytes)) * 2) + DISK_SPACE_RESERVE_BYTES
        if free_bytes < required_bytes:
            raise InsufficientDiskSpaceError(required_bytes=required_bytes, free_bytes=free_bytes)
        return {
            "free_bytes": free_bytes,
            "required_bytes": required_bytes,
        }

    def get_disk_status(self) -> dict[str, int]:
        probe_dir = self.packs_root
        probe_dir.mkdir(parents=True, exist_ok=True)
        usage = self._disk_usage_fn(probe_dir)
        return {
            "total_bytes": int(getattr(usage, "total", 0)),
            "used_bytes": int(getattr(usage, "used", 0)),
            "free_bytes": int(getattr(usage, "free", 0)),
            "reserve_bytes": DISK_SPACE_RESERVE_BYTES,
        }

    def is_installed(self, pack_id: str) -> bool:
        install_dir = self.packs_root / pack_id
        if not install_dir.is_dir():
            return False
        state = self._load_state().get(pack_id)
        if state and state.get("status") == "installed":
            return True
        return (install_dir / ".installed.json").is_file()

    def list_packs(self) -> dict[str, Any]:
        """Return manifest entries merged with live persisted download/install state and disk info."""
        manifest = self.get_manifest()
        state_map = self._load_state()
        items: list[dict[str, Any]] = []
        for spec in manifest["packs"]:
            pid = str(spec["id"])
            st = dict(state_map.get(pid) or {})
            installed = self.is_installed(pid)
            status = str(st.get("status") or ("installed" if installed else "not_installed"))
            if installed and status == "not_installed":
                status = "installed"
            bytes_downloaded = int(st.get("bytes_downloaded") or 0)
            total_bytes = int(st.get("total_bytes") or spec.get("expected_bytes") or 0)
            if status == "installed":
                progress_pct = 100.0
            elif total_bytes > 0:
                raw_pct = (bytes_downloaded / total_bytes) * 100.0
                cap = 99.0 if status == "downloading" else 100.0
                progress_pct = round(min(cap, raw_pct), 1)
            else:
                progress_pct = 0.0
            items.append(
                {
                    **spec,
                    "installed": installed,
                    "status": status,
                    "bytes_downloaded": bytes_downloaded,
                    "total_bytes": total_bytes,
                    "progress_pct": progress_pct,
                    "status_detail": st.get("status_detail"),
                    "error": st.get("error"),
                    "updated_at": st.get("updated_at"),
                }
            )
        return {
            "manifest_version": manifest.get("manifest_version", 1),
            "packs": items,
            "disk": self.get_disk_status(),
        }

    def verify_executables_in_dir(
        self,
        pack_id: str,
        target_dir: Path,
        *,
        expected_map: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Verify every pinned executable SHA-256 inside *target_dir*."""
        spec = self.get_pack_spec(pack_id)
        exe_map = expected_map if expected_map is not None else dict(spec.get("verified_executables") or {})
        resolved_root = Path(target_dir).resolve()
        verified: dict[str, str] = {}

        for rel_path, expected_sha in exe_map.items():
            clean_rel = _validate_archive_member_path(rel_path)
            candidate = (resolved_root / Path(*clean_rel.split("/"))).resolve()
            if not candidate.is_relative_to(resolved_root):
                raise PackSecurityError(f"Executable path escapes pack directory: {rel_path!r}")
            if not candidate.is_file():
                raise PackIntegrityError(
                    f"Required executable '{rel_path}' missing in pack '{pack_id}'."
                )
            actual = compute_file_sha256(candidate)
            if actual != str(expected_sha).strip().lower():
                raise PackIntegrityError(
                    f"Executable '{rel_path}' in pack '{pack_id}' failed SHA-256 verification "
                    f"(expected {expected_sha}, got {actual})."
                )
            verified[rel_path] = actual

        return verified

    def verify_pack_executable(
        self,
        pack_id: str,
        rel_path: str,
        *,
        expected_sha256: str | None = None,
    ) -> Path:
        """
        Verify a single installed pack executable's SHA-256 immediately before spawning
        (`piper-helper.exe`, Playwright Chromium, etc.). Returns the verified Path or
        raises `PackIntegrityError` / `PackSecurityError`.
        """
        spec = self.get_pack_spec(pack_id)
        clean_rel = _validate_archive_member_path(rel_path)
        install_dir = (self.packs_root / pack_id).resolve()
        exe_map = dict(spec.get("verified_executables") or {})
        marker_path = install_dir / ".installed.json"
        if marker_path.is_file():
            try:
                marker_data = json.loads(marker_path.read_text(encoding="utf-8"))
                marker_exes = marker_data.get("verified_executables")
                if isinstance(marker_exes, dict):
                    for mk, mv in marker_exes.items():
                        exe_map.setdefault(str(mk), str(mv))
            except Exception:
                pass

        expected = (
            expected_sha256
            or exe_map.get(rel_path)
            or exe_map.get(clean_rel)
            or ""
        ).strip().lower()
        if not expected:
            raise PackIntegrityError(
                f"No pinned SHA-256 found for executable '{rel_path}' in pack '{pack_id}'."
            )

        candidate = (install_dir / Path(*clean_rel.split("/"))).resolve()
        if not candidate.is_relative_to(install_dir):
            raise PackSecurityError(f"Executable path escapes pack directory: {rel_path!r}")
        if not candidate.is_file():
            raise PackIntegrityError(
                f"Pack executable '{rel_path}' is not installed for pack '{pack_id}'."
            )

        actual = compute_file_sha256(candidate)
        if actual != expected:
            raise PackIntegrityError(
                f"Pre-spawn SHA-256 verification failed for '{pack_id}/{rel_path}'."
            )
        return candidate

    def verify_installed_pack(self, pack_id: str) -> dict[str, Any]:
        """Verify an already-installed pack's marker and all pinned executables."""
        install_dir = (self.packs_root / pack_id).resolve()
        if not install_dir.is_dir():
            raise PackIntegrityError(f"Pack '{pack_id}' is not installed.")
        verified = self.verify_executables_in_dir(pack_id, install_dir)
        return {
            "pack_id": pack_id,
            "verified": True,
            "verified_executables": verified,
        }

    async def _resolve_and_stream_download(
        self,
        pack_id: str,
        url: str,
        part_path: Path,
        *,
        total_expected: int,
        pause_event: asyncio.Event,
        cancel_event: asyncio.Event,
        progress_base_bytes: int = 0,
        progress_total_bytes: int | None = None,
        status_detail: str | None = None,
    ) -> tuple[str, int]:
        """
        Download with `follow_redirects=False` (max 5 hops), validating every hop's
        HTTPS scheme, allowlisted CDN host, and SSRF public IP before reading bytes.
        Supports HTTP `Range: bytes=<offset>-` resume.
        Returns `("completed"|"paused"|"cancelled", bytes_written)`.
        """
        part_path.parent.mkdir(parents=True, exist_ok=True)
        existing_bytes = part_path.stat().st_size if part_path.is_file() else 0

        client_kwargs: dict[str, Any] = {
            "follow_redirects": False,
            "timeout": httpx.Timeout(connect=15.0, read=120.0, write=15.0, pool=15.0),
        }
        if self._http_transport is not None:
            client_kwargs["transport"] = self._http_transport

        current_url = url
        async with httpx.AsyncClient(**client_kwargs) as client:
            for hop in range(MAX_REDIRECT_HOPS + 1):
                await validate_pack_url(current_url, dns_resolver=self._dns_resolver)

                headers: dict[str, str] = {"User-Agent": "OpenSolen-PackManager/2.0"}
                if existing_bytes > 0:
                    headers["Range"] = f"bytes={existing_bytes}-"

                async with client.stream("GET", current_url, headers=headers) as resp:
                    if resp.status_code in _REDIRECT_STATUSES:
                        if hop >= MAX_REDIRECT_HOPS:
                            raise PackSecurityError(
                                f"Pack download exceeded maximum redirect hops ({MAX_REDIRECT_HOPS})."
                            )
                        location = resp.headers.get("location") or ""
                        if not location:
                            raise PackSecurityError("Redirect response missing Location header.")
                        next_url = urljoin(current_url, location.strip())
                        # Validate the redirect target BEFORE issuing the next request
                        await validate_pack_url(next_url, dns_resolver=self._dns_resolver)
                        current_url = next_url
                        continue

                    if resp.status_code == 416 and existing_bytes > 0:
                        # Already complete on disk
                        return "completed", existing_bytes

                    if resp.status_code not in (200, 206):
                        raise PackError(
                            f"Pack download failed with HTTP {resp.status_code}."
                        )

                    content_type = (resp.headers.get("content-type") or "").lower()
                    if "text/html" in content_type:
                        raise PackError(
                            "Pack download URL returned an HTML webpage instead of a downloadable model or archive."
                        )

                    if resp.status_code == 200 and existing_bytes > 0:
                        # Server ignored Range header; restart cleanly from 0
                        existing_bytes = 0
                        mode = "wb"
                    elif resp.status_code == 206 and existing_bytes > 0:
                        mode = "ab"
                    else:
                        mode = "wb"

                    content_len_hdr = resp.headers.get("content-length")
                    if content_len_hdr and content_len_hdr.isdigit():
                        remote_len = int(content_len_hdr)
                        asset_total = existing_bytes + remote_len if resp.status_code == 206 else remote_len
                    else:
                        asset_total = total_expected

                    total_bytes = (
                        max(progress_total_bytes, progress_base_bytes + asset_total)
                        if progress_total_bytes is not None
                        else asset_total
                    )

                    written = existing_bytes
                    self._update_pack_state(
                        pack_id,
                        status="downloading",
                        bytes_downloaded=progress_base_bytes + written,
                        total_bytes=total_bytes,
                        status_detail=status_detail,
                        error=None,
                    )

                    last_persist_ts = time.monotonic()
                    last_persist_bytes = written
                    with part_path.open(mode) as fh:
                        async for chunk in resp.aiter_bytes(STREAM_CHUNK_BYTES):
                            if cancel_event.is_set():
                                return "cancelled", written
                            if pause_event.is_set():
                                fh.flush()
                                self._update_pack_state(
                                    pack_id,
                                    status="paused",
                                    bytes_downloaded=progress_base_bytes + written,
                                    total_bytes=total_bytes,
                                    status_detail=status_detail,
                                )
                                return "paused", written
                            if not chunk:
                                continue
                            fh.write(chunk)
                            written += len(chunk)
                            now_ts = time.monotonic()
                            if (now_ts - last_persist_ts) >= 0.5 or (written - last_persist_bytes) >= 1024 * 1024:
                                self._update_pack_state(
                                    pack_id,
                                    status="downloading",
                                    bytes_downloaded=progress_base_bytes + written,
                                    total_bytes=total_bytes,
                                    status_detail=status_detail,
                                )
                                last_persist_ts = now_ts
                                last_persist_bytes = written
                        fh.flush()

                    self._update_pack_state(
                        pack_id,
                        status="downloading",
                        bytes_downloaded=progress_base_bytes + written,
                        total_bytes=total_bytes,
                        status_detail=status_detail,
                    )
                    return "completed", written

        raise PackSecurityError(f"Pack download exceeded maximum redirect hops ({MAX_REDIRECT_HOPS}).")

    def _terminate_active_proc(self, pack_id: str) -> None:
        proc = self._active_procs.pop(pack_id, None)
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    @staticmethod
    def _has_playwright_chromium_binary(install_dir: Path) -> bool:
        """Verify that a real Chromium executable exists inside `install_dir`."""
        exe_names = {"chrome.exe", "headless_shell.exe", "chrome", "chromium", "chrome-headless-shell"}
        try:
            for root, _dirs, files in os.walk(install_dir):
                for fname in files:
                    if fname.lower() in exe_names:
                        fp = Path(root) / fname
                        if fp.is_file() and fp.stat().st_size > 0:
                            return True
        except OSError:
            return False
        return False

    @staticmethod
    def _parse_playwright_progress_line(line: str) -> tuple[int | None, str | None]:
        """Extract percentage (0..100) and human-readable stage detail from a Playwright CLI line."""
        clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", line).strip()
        if not clean:
            return None, None
        pct_match = re.search(r"(\d{1,3})\s*%", clean)
        pct = min(99, max(0, int(pct_match.group(1)))) if pct_match else None
        stage: str | None = None
        low = clean.lower()
        if any(k in low for k in ("downloading ", "extracting ", "installing ", "removing ")):
            stage = clean[:120]
        return pct, stage

    async def _run_playwright_subprocess(
        self,
        pack_id: str,
        argv: list[str],
        env: dict[str, str],
        expected_bytes: int,
        pause_event: asyncio.Event,
        cancel_event: asyncio.Event,
    ) -> tuple[str, int, str]:
        """Run a Playwright CLI install subprocess, streaming stdout/stderr progress into state.json."""
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = await asyncio.create_subprocess_exec(
            *argv,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creationflags,
        )
        self._active_procs[pack_id] = proc
        output_tail: list[str] = []
        best_pct = 0
        last_stage = "Starting Playwright Chromium download…"
        last_persist_ts = 0.0

        def _record_line(raw_line: str) -> None:
            nonlocal best_pct, last_stage, last_persist_ts
            clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw_line).strip()
            if not clean:
                return
            output_tail.append(clean)
            if len(output_tail) > 40:
                del output_tail[:-40]
            pct, stage = self._parse_playwright_progress_line(clean)
            changed = False
            if stage and stage != last_stage:
                last_stage = stage
                changed = True
            if pct is not None and pct > best_pct:
                best_pct = pct
                changed = True
            now_ts = time.monotonic()
            if changed and ((now_ts - last_persist_ts) >= 0.25 or stage is not None):
                approx_bytes = int((expected_bytes * best_pct) / 100) if expected_bytes > 0 else 0
                self._update_pack_state(
                    pack_id,
                    status="downloading",
                    bytes_downloaded=approx_bytes,
                    total_bytes=expected_bytes,
                    status_detail=last_stage,
                    error=None,
                )
                last_persist_ts = now_ts

        async def _pump_stream(stream: asyncio.StreamReader | None) -> None:
            if stream is None:
                return
            buf = ""
            while True:
                chunk = await stream.read(1024)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", errors="replace")
                while True:
                    nl_idx = buf.find("\n")
                    cr_idx = buf.find("\r")
                    idxs = [i for i in (nl_idx, cr_idx) if i != -1]
                    if not idxs:
                        break
                    cut = min(idxs)
                    _record_line(buf[:cut])
                    buf = buf[cut + 1:]
            if buf.strip():
                _record_line(buf)

        async def _watch_control() -> str | None:
            while proc.returncode is None:
                if cancel_event.is_set():
                    self._terminate_active_proc(pack_id)
                    return "cancelled"
                if pause_event.is_set():
                    self._terminate_active_proc(pack_id)
                    return "paused"
                await asyncio.sleep(0.1)
            return None

        try:
            pump_out = asyncio.create_task(_pump_stream(proc.stdout))
            pump_err = asyncio.create_task(_pump_stream(proc.stderr))
            watcher = asyncio.create_task(_watch_control())
            try:
                await asyncio.wait_for(proc.wait(), timeout=600.0)
            except asyncio.TimeoutError:
                self._terminate_active_proc(pack_id)
                raise
            finally:
                if not watcher.done():
                    watcher.cancel()
                control_outcome = None
                try:
                    control_outcome = await watcher
                except asyncio.CancelledError:
                    pass
                await asyncio.gather(pump_out, pump_err, return_exceptions=True)
        finally:
            self._active_procs.pop(pack_id, None)

        if cancel_event.is_set() or control_outcome == "cancelled":
            return "cancelled", -1, "\n".join(output_tail[-10:])
        if pause_event.is_set() or control_outcome == "paused":
            return "paused", -1, "\n".join(output_tail[-10:])
        return "completed", int(proc.returncode or 0), "\n".join(output_tail[-10:])

    async def _install_via_playwright_cli(self, pack_id: str, spec: dict[str, Any]) -> dict[str, Any]:
        """Install Playwright Chromium with live stdout/stderr progress streaming and Pause/Cancel support."""
        install_dir = (self.packs_root / pack_id).resolve()
        install_dir.mkdir(parents=True, exist_ok=True)
        expected_bytes = int(spec.get("expected_bytes") or 0)

        pause_event = self._pause_flags.setdefault(pack_id, asyncio.Event())
        cancel_event = self._cancel_flags.setdefault(pack_id, asyncio.Event())
        pause_event.clear()
        cancel_event.clear()

        self._update_pack_state(
            pack_id,
            status="downloading",
            bytes_downloaded=0,
            total_bytes=expected_bytes,
            status_detail="Starting Playwright Chromium download…",
            error=None,
        )

        env = prepend_bundled_node_to_env(dict(os.environ))
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(install_dir)

        try:
            outcome, rc, err_text = await self._run_playwright_subprocess(
                pack_id,
                [sys.executable, "-m", "playwright", "install", "chromium"],
                env,
                expected_bytes,
                pause_event,
                cancel_event,
            )
        except asyncio.TimeoutError as exc:
            raise PackError("Playwright Chromium installation timed out after 10 minutes.") from exc
        except OSError as exc:
            raise PackError(f"Could not launch bundled Python to install Playwright Chromium: {exc}") from exc

        if outcome == "cancelled":
            shutil.rmtree(install_dir, ignore_errors=True)
            return self._update_pack_state(
                pack_id,
                status="not_installed",
                bytes_downloaded=0,
                status_detail=None,
                error=None,
            )
        if outcome == "paused":
            return self._update_pack_state(
                pack_id,
                status="paused",
                status_detail="Paused — click Resume to restart Playwright install",
                error=None,
            )

        if rc != 0:
            missing_py_pw = (
                "No module named playwright" in err_text
                or "no module named 'playwright'" in err_text.lower()
            )
            npx_cmd = resolve_npx_command(["--yes", "playwright", "install", "chromium"])
            if missing_py_pw and npx_cmd is not None:
                npx_exe, npx_args = npx_cmd
                try:
                    npx_outcome, npx_rc, npx_err = await self._run_playwright_subprocess(
                        pack_id,
                        [npx_exe, *npx_args],
                        env,
                        expected_bytes,
                        pause_event,
                        cancel_event,
                    )
                except asyncio.TimeoutError as exc:
                    raise PackError("Playwright Chromium installation via npx timed out after 10 minutes.") from exc
                except OSError as exc:
                    raise PackError(f"Could not launch npx to install Playwright Chromium: {exc}") from exc

                if npx_outcome == "cancelled":
                    shutil.rmtree(install_dir, ignore_errors=True)
                    return self._update_pack_state(
                        pack_id,
                        status="not_installed",
                        bytes_downloaded=0,
                        status_detail=None,
                        error=None,
                    )
                if npx_outcome == "paused":
                    return self._update_pack_state(
                        pack_id,
                        status="paused",
                        status_detail="Paused — click Resume to restart Playwright install",
                        error=None,
                    )
                if npx_rc != 0:
                    short_err = npx_err.splitlines()[-1] if npx_err else f"exit code {npx_rc}"
                    raise PackError(f"Playwright Chromium install via npx failed: {short_err}")
            elif missing_py_pw:
                raise PackError(
                    "Playwright is not installed in the Python runtime and Node/npx was not found. Install Node.js or run `pip install playwright`, then retry."
                )
            else:
                short_err = err_text.splitlines()[-1] if err_text else f"exit code {rc}"
                raise PackError(f"Playwright Chromium install failed: {short_err}")

        if not await asyncio.to_thread(self._has_playwright_chromium_binary, install_dir):
            raise PackError(
                "Playwright CLI completed but no Chromium browser binary was found in the pack directory."
            )

        marker = {
            "pack_id": pack_id,
            "install_method": "playwright_cli",
            "installed_at": _utc_now_iso(),
            "license": spec.get("license"),
        }
        (install_dir / ".installed.json").write_text(
            json.dumps(marker, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        updated = self._update_pack_state(
            pack_id,
            status="installed",
            bytes_downloaded=expected_bytes,
            total_bytes=expected_bytes,
            status_detail="Ready",
            error=None,
        )
        # Immediately bring the Playwright MCP connector online when enabled
        try:
            from app.services.mcp.manager import mcp_manager

            mcp_manager._ensure_loaded()
            pw_server = mcp_manager._servers.get("playwright")
            if pw_server is not None and pw_server.enabled:
                await mcp_manager.reconnect_server("playwright")
        except Exception as exc:
            logger.debug("Auto-reconnect of Playwright MCP after pack install skipped: %s", exc)
        return updated

    @staticmethod
    def _collect_extracted_executable_hashes(extracted_dir: Path) -> dict[str, str]:
        """Compute SHA-256 digests for extracted `.exe` binaries inside *extracted_dir*."""
        hashes: dict[str, str] = {}
        resolved_root = extracted_dir.resolve()
        for root, _dirs, files in os.walk(resolved_root):
            for fname in files:
                if fname.lower().endswith(".exe"):
                    fp = (Path(root) / fname).resolve()
                    if fp.is_relative_to(resolved_root):
                        rel_posix = fp.relative_to(resolved_root).as_posix()
                        hashes[rel_posix] = compute_file_sha256(fp)
        return hashes

    async def _extract_asset_into_dir(
        self,
        part_path: Path,
        extracted_dir: Path,
        *,
        asset_url: str,
        archive_format: str,
        explicit_filename: str | None = None,
    ) -> None:
        url_path_lower = urlsplit(asset_url).path.lower()
        fmt = (archive_format or "").strip().lower()
        if fmt in ("onnx", "raw", "file") or (not fmt and url_path_lower.endswith(".onnx")):
            filename = explicit_filename or Path(urlsplit(asset_url).path).name or "model.onnx"
            safe_name = _validate_archive_member_path(filename)
            dest = (extracted_dir / Path(*safe_name.split("/"))).resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.move, str(part_path), str(dest))
        elif fmt == "zip" or url_path_lower.endswith(".zip"):
            await asyncio.to_thread(extract_pack_zip_safely, part_path, extracted_dir)
        elif fmt.startswith("tar") or any(
            url_path_lower.endswith(ext)
            for ext in (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")
        ):
            await asyncio.to_thread(extract_pack_tar_safely, part_path, extracted_dir)
        else:
            filename = explicit_filename or Path(urlsplit(asset_url).path).name or "model.bin"
            safe_name = _validate_archive_member_path(filename)
            dest = (extracted_dir / Path(*safe_name.split("/"))).resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.copy2, part_path, dest)

    async def download_and_install(
        self,
        pack_id: str,
        *,
        override_spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Download, verify SHA-256, safely extract, verify executables, and atomically install a pack."""
        spec = dict(override_spec) if override_spec is not None else self.get_pack_spec(pack_id)
        expected_bytes = int(spec.get("expected_bytes") or 0)
        expected_sha256 = str(spec.get("sha256") or "").strip().lower()
        download_url = str(spec.get("download_url") or "").strip()
        archive_format = str(spec.get("archive_format") or "zip").strip().lower()
        install_method = str(spec.get("install_method") or "").strip().lower()
        verified_exes = dict(spec.get("verified_executables") or {})
        raw_files = spec.get("files") if isinstance(spec.get("files"), list) else None

        # 1. Disk-space guard BEFORE starting download
        self.check_disk_space(expected_bytes)

        if install_method == "playwright_cli":
            try:
                return await self._install_via_playwright_cli(pack_id, spec)
            except Exception as exc:
                self._update_pack_state(pack_id, status="failed", status_detail=None, error=str(exc))
                raise

        # 2. Prepare staging paths & control events
        staging_dir = (self.staging_root / pack_id).resolve()
        staging_dir.mkdir(parents=True, exist_ok=True)
        part_path = staging_dir / "archive.part"
        extracted_dir = staging_dir / "extracted"

        pause_event = self._pause_flags.setdefault(pack_id, asyncio.Event())
        cancel_event = self._cancel_flags.setdefault(pack_id, asyncio.Event())
        pause_event.clear()
        cancel_event.clear()

        self._update_pack_state(
            pack_id,
            status="queued",
            total_bytes=expected_bytes,
            status_detail=None,
            error=None,
        )

        # Build unified asset list (1 asset for single-file packs, N assets for multi-file packs)
        assets: list[dict[str, Any]] = []
        if raw_files:
            for idx, entry in enumerate(raw_files):
                if not isinstance(entry, dict):
                    continue
                asset_url = str(entry.get("url") or "").strip()
                if not asset_url and entry.get("relative_url"):
                    asset_url = urljoin(download_url, str(entry["relative_url"]).strip())
                assets.append(
                    {
                        "name": str(entry.get("name") or entry.get("filename") or f"asset_{idx + 1}"),
                        "url": asset_url,
                        "sha256": str(entry.get("sha256") or "").strip().lower(),
                        "expected_bytes": int(entry.get("expected_bytes") or 0),
                        "archive_format": str(entry.get("archive_format") or "raw").strip().lower(),
                        "filename": entry.get("filename"),
                        "part_path": staging_dir / f"asset_{idx}.part",
                    }
                )
        else:
            assets.append(
                {
                    "name": Path(urlsplit(download_url).path).name or pack_id,
                    "url": download_url,
                    "sha256": expected_sha256,
                    "expected_bytes": expected_bytes,
                    "archive_format": archive_format,
                    "filename": None,
                    "part_path": part_path,
                }
            )

        total_expected_all = sum(int(a["expected_bytes"]) for a in assets) or expected_bytes
        downloaded_parts: list[tuple[dict[str, Any], str, int]] = []

        try:
            cumulative_bytes = 0
            for idx, asset in enumerate(assets):
                a_part: Path = asset["part_path"]
                a_detail = (
                    f"Downloading {asset['name']} ({idx + 1}/{len(assets)})…"
                    if len(assets) > 1
                    else None
                )
                outcome, written = await self._resolve_and_stream_download(
                    pack_id,
                    asset["url"],
                    a_part,
                    total_expected=int(asset["expected_bytes"]),
                    pause_event=pause_event,
                    cancel_event=cancel_event,
                    progress_base_bytes=cumulative_bytes,
                    progress_total_bytes=total_expected_all if len(assets) > 1 else None,
                    status_detail=a_detail,
                )

                if outcome == "paused":
                    return self._update_pack_state(
                        pack_id,
                        status="paused",
                        bytes_downloaded=cumulative_bytes + written,
                        status_detail=a_detail,
                    )

                if outcome == "cancelled":
                    shutil.rmtree(staging_dir, ignore_errors=True)
                    return self._update_pack_state(
                        pack_id,
                        status="cancelled",
                        bytes_downloaded=0,
                        status_detail=None,
                        error=None,
                    )

                cumulative_bytes += written
                # 3. Verify asset SHA-256 BEFORE extracting a single byte
                self._update_pack_state(
                    pack_id,
                    status="verifying",
                    bytes_downloaded=cumulative_bytes,
                    status_detail=f"Verifying {asset['name']}…" if len(assets) > 1 else None,
                )
                actual_sha256 = await asyncio.to_thread(compute_file_sha256, a_part)
                exp_sha = str(asset["sha256"] or "").strip().lower()
                if not exp_sha or actual_sha256 != exp_sha:
                    try:
                        a_part.unlink()
                    except OSError:
                        pass
                    raise PackIntegrityError(
                        f"Archive SHA-256 mismatch for pack '{pack_id}' ({asset['name']}) "
                        f"(expected {exp_sha}, got {actual_sha256})."
                    )
                downloaded_parts.append((asset, actual_sha256, written))

            # 4. Extract all verified assets safely into staging/extracted
            self._update_pack_state(pack_id, status="extracting", status_detail="Extracting files…")
            if extracted_dir.exists():
                shutil.rmtree(extracted_dir, ignore_errors=True)
            extracted_dir.mkdir(parents=True, exist_ok=True)

            for asset, _sha, _sz in downloaded_parts:
                await self._extract_asset_into_dir(
                    asset["part_path"],
                    extracted_dir,
                    asset_url=asset["url"],
                    archive_format=asset["archive_format"],
                    explicit_filename=asset.get("filename"),
                )

            # 5. Verify EVERY pinned executable SHA-256 BEFORE atomic install
            if verified_exes:
                await asyncio.to_thread(
                    self.verify_executables_in_dir,
                    pack_id,
                    extracted_dir,
                    expected_map=verified_exes,
                )

            # Record SHA-256 of extracted executables in .installed.json for pre-spawn verification
            discovered_exes = await asyncio.to_thread(
                self._collect_extracted_executable_hashes, extracted_dir
            )
            recorded_exes = {**discovered_exes, **verified_exes}
            primary_sha256 = downloaded_parts[0][1] if downloaded_parts else expected_sha256

            marker = {
                "pack_id": pack_id,
                "sha256": primary_sha256,
                "asset_sha256s": {a["name"]: sha for a, sha, _ in downloaded_parts},
                "verified_executables": recorded_exes,
                "installed_at": _utc_now_iso(),
                "license": spec.get("license"),
            }
            marker_text = json.dumps(marker, indent=2, sort_keys=True)
            install_dir = (self.packs_root / pack_id).resolve()

            def _finalize_install_dir() -> None:
                (extracted_dir / ".installed.json").write_text(marker_text, encoding="utf-8")
                if install_dir.exists():
                    shutil.rmtree(install_dir, ignore_errors=True)
                try:
                    os.replace(extracted_dir, install_dir)
                except OSError:
                    shutil.move(str(extracted_dir), str(install_dir))
                shutil.rmtree(staging_dir, ignore_errors=True)

            # 6. Atomic move into <app_data_dir>/packs/<pack_id>
            await asyncio.to_thread(_finalize_install_dir)
            self._notify_voice_pack_changed(pack_id, spec)

            return self._update_pack_state(
                pack_id,
                status="installed",
                bytes_downloaded=cumulative_bytes,
                total_bytes=cumulative_bytes,
                sha256=primary_sha256,
                status_detail="Ready",
                error=None,
            )

        except Exception as exc:
            # Clean extracted staging dir on failure; wipe entire staging_dir on
            # integrity/security errors so 1-click Retry starts completely clean.
            if extracted_dir.exists():
                shutil.rmtree(extracted_dir, ignore_errors=True)
            reset_progress = isinstance(exc, (PackSecurityError, PackIntegrityError))
            if reset_progress:
                shutil.rmtree(staging_dir, ignore_errors=True)
            update_kwargs: dict[str, Any] = {
                "status": "failed",
                "status_detail": None,
                "error": str(exc),
            }
            if reset_progress:
                update_kwargs["bytes_downloaded"] = 0
            self._update_pack_state(pack_id, **update_kwargs)
            raise

    async def _run_install_task(self, pack_id: str) -> None:
        try:
            await self.download_and_install(pack_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Optional pack '%s' install failed: %s", pack_id, exc)

    def start_install(self, pack_id: str) -> dict[str, Any]:
        """Validate pack_id + disk space and launch background download task."""
        spec = self.get_pack_spec(pack_id)
        self.check_disk_space(int(spec.get("expected_bytes") or 0))
        existing_task = self._active_tasks.get(pack_id)
        if existing_task is not None and not existing_task.done():
            return self._load_state().get(pack_id, {"pack_id": pack_id, "status": "downloading"})

        state = self._update_pack_state(
            pack_id,
            status="queued",
            total_bytes=int(spec.get("expected_bytes") or 0),
            status_detail=None,
            error=None,
        )
        task = asyncio.create_task(self._run_install_task(pack_id))
        self._active_tasks[pack_id] = task
        return state

    def pause(self, pack_id: str) -> dict[str, Any]:
        spec = self.get_pack_spec(pack_id)
        ev = self._pause_flags.setdefault(pack_id, asyncio.Event())
        ev.set()
        if str(spec.get("install_method") or "").strip().lower() == "playwright_cli":
            self._terminate_active_proc(pack_id)
        return self._update_pack_state(pack_id, status="paused")

    def resume(self, pack_id: str) -> dict[str, Any]:
        spec = self.get_pack_spec(pack_id)
        self.check_disk_space(int(spec.get("expected_bytes") or 0))
        self._pause_flags.setdefault(pack_id, asyncio.Event()).clear()
        self._cancel_flags.setdefault(pack_id, asyncio.Event()).clear()
        existing_task = self._active_tasks.get(pack_id)
        if existing_task is not None and existing_task.done():
            self._active_tasks.pop(pack_id, None)
        return self.start_install(pack_id)

    def cancel(self, pack_id: str) -> dict[str, Any]:
        spec = self.get_pack_spec(pack_id)
        ev = self._cancel_flags.setdefault(pack_id, asyncio.Event())
        ev.set()
        self._terminate_active_proc(pack_id)
        task = self._active_tasks.pop(pack_id, None)
        if task is not None and not task.done():
            task.cancel()
        staging_dir = (self.staging_root / pack_id).resolve()
        shutil.rmtree(staging_dir, ignore_errors=True)
        is_playwright = str(spec.get("install_method") or "").strip().lower() == "playwright_cli"
        if is_playwright and not self.is_installed(pack_id):
            install_dir = (self.packs_root / pack_id).resolve()
            shutil.rmtree(install_dir, ignore_errors=True)
        return self._update_pack_state(
            pack_id,
            status="not_installed" if is_playwright else "cancelled",
            bytes_downloaded=0,
            status_detail=None,
            error=None,
        )

    def uninstall(self, pack_id: str) -> dict[str, Any]:
        spec = self.get_pack_spec(pack_id)
        self.cancel(pack_id)
        install_dir = (self.packs_root / pack_id).resolve()
        if install_dir.exists():
            shutil.rmtree(install_dir, ignore_errors=True)
        self._notify_voice_pack_changed(pack_id, spec)
        return self._update_pack_state(
            pack_id,
            status="not_installed",
            bytes_downloaded=0,
            status_detail=None,
            error=None,
        )


download_manager = PackDownloadManager()


def is_pack_installed(pack_id: str) -> bool:
    return download_manager.is_installed(pack_id)


def verify_pack_executable(
    pack_id: str,
    rel_path: str,
    *,
    expected_sha256: str | None = None,
) -> Path:
    return download_manager.verify_pack_executable(
        pack_id,
        rel_path,
        expected_sha256=expected_sha256,
    )
