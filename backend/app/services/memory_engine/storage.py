"""
Windows NTFS crash-safe atomic storage, filename sanitization, and self-echo cache (SPEC_06).
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import threading
import time
import uuid

WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)

_FORBIDDEN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_BACKOFF_DELAYS_SECONDS: tuple[float, ...] = (0.02, 0.04, 0.08, 0.16, 0.32, 0.32)
MAX_REL_PATH_LEN = 179


def compute_sha256(content: str | bytes) -> str:
    data = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(data).hexdigest()


def sanitize_filename_segment(segment: str, *, fallback: str = "note") -> str:
    """
    Sanitize a single path segment for Windows NTFS:
    - Strip `< > : " / \\ | ? *` and ASCII control bytes `0x00-0x1F`
    - Strip trailing dots and spaces (and leading whitespace)
    - Prefix reserved DOS device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`)
    """
    cleaned = _FORBIDDEN_CHARS_RE.sub("", str(segment or ""))
    cleaned = cleaned.strip().rstrip(". ")
    if not cleaned or cleaned in (".", ".."):
        cleaned = fallback

    stem = cleaned.split(".", 1)[0].strip().lower()
    if stem in WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def sanitize_rel_path(rel_path: str, *, max_len: int = MAX_REL_PATH_LEN) -> str:
    """
    Sanitize a relative Markdown path and clamp its length strictly below 180 chars.
    Ensures `.md` suffix and POSIX `/` separators.
    """
    raw = (rel_path or "").strip().replace("\\", "/").lstrip("/")
    raw_parts = [p for p in raw.split("/") if p and p not in (".", "..")]
    if not raw_parts:
        raw_parts = ["note.md"]

    safe_parts: list[str] = []
    for idx, part in enumerate(raw_parts):
        is_last = idx == len(raw_parts) - 1
        if is_last:
            if part.lower().endswith(".md"):
                base = part[:-3]
            else:
                base = part
            clean_base = sanitize_filename_segment(base, fallback="note")
            safe_parts.append(f"{clean_base}.md")
        else:
            safe_parts.append(sanitize_filename_segment(part, fallback="folder"))

    joined = "/".join(safe_parts)
    if len(joined) <= max_len:
        return joined

    # Clamp relative path below 180 chars while preserving directory prefix and `.md`
    digest = hashlib.sha1(joined.encode("utf-8")).hexdigest()[:8]
    suffix = f"-{digest}.md"
    filename = safe_parts[-1]
    dirs = safe_parts[:-1]

    # Trim directories if needed so filename keeps at least 24 chars
    while dirs and (len("/".join(dirs)) + 1 + 24 + len(suffix)) > max_len:
        # Shorten longest dir segment or pop
        longest_idx = max(range(len(dirs)), key=lambda i: len(dirs[i]))
        if len(dirs[longest_idx]) > 16:
            dirs[longest_idx] = dirs[longest_idx][:16].rstrip(". ") or "d"
        else:
            dirs.pop()

    prefix = ("/".join(dirs) + "/") if dirs else ""
    avail_base = max(1, max_len - len(prefix) - len(suffix))
    stem = filename[:-3] if filename.lower().endswith(".md") else filename
    trimmed_stem = stem[:avail_base].rstrip(". -") or "note"
    trimmed_stem = sanitize_filename_segment(trimmed_stem, fallback="note")
    if len(prefix) + len(trimmed_stem) + len(suffix) > max_len:
        trimmed_stem = trimmed_stem[: max(1, max_len - len(prefix) - len(suffix))]
    return f"{prefix}{trimmed_stem}{suffix}"


def resolve_safe_memory_path(memories_root: Path, note_path: str) -> tuple[Path, str]:
    """
    Strictly validate and resolve a user-supplied relative `.md` path inside `memories_root`.
    Raises `ValueError` on traversal, absolute/UNC paths, colons, control chars,
    reserved DOS names, non-`.md` suffix, or symlink escape.
    """
    raw = (note_path or "").strip().replace("\\", "/")
    if not raw or "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        raise ValueError("Invalid note path.")
    if raw.startswith("/") or ":" in raw:
        raise ValueError("Absolute or drive-qualified paths are not allowed.")

    posix = PurePosixPath(raw)
    if any(part in ("..", ".", "") for part in posix.parts):
        raise ValueError("Path traversal is not allowed.")

    for part in posix.parts:
        stem = Path(part).stem.strip().lower()
        if stem in WINDOWS_RESERVED_NAMES:
            raise ValueError("Reserved system path segment is not allowed.")

    if posix.suffix.lower() != ".md":
        raise ValueError("Only .md files are allowed.")

    root = memories_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    resolved = (root / Path(*posix.parts)).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("Path escapes memory directory.") from exc

    rel_posix = resolved.relative_to(root).as_posix()
    return resolved, rel_posix


class SelfEchoCache:
    """
    2-second TTL `(rel_path, sha256)` cache preventing the live file watcher from
    re-indexing our own writes while never swallowing rapid external edits.
    """

    def __init__(self, ttl_seconds: float = 2.0) -> None:
        self._ttl = max(0.1, float(ttl_seconds))
        self._entries: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def _prune_locked(self, now: float) -> None:
        expired = [k for k, (_, exp) in self._entries.items() if exp < now]
        for k in expired:
            self._entries.pop(k, None)

    def record(self, rel_path: str, sha256: str) -> None:
        key = rel_path.replace("\\", "/").lstrip("/")
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            self._entries[key] = (sha256, now + self._ttl)

    def is_self_echo(self, rel_path: str, sha256: str) -> bool:
        key = rel_path.replace("\\", "/").lstrip("/")
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            entry = self._entries.get(key)
            if entry is None:
                return False
            cached_sha, exp = entry
            return now <= exp and cached_sha == sha256

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


def atomic_write_text(
    target: Path,
    content: str,
    *,
    memories_root: Path | None = None,
    echo_cache: SelfEchoCache | None = None,
    sleep_fn=time.sleep,
) -> str:
    """
    Windows NTFS crash-safe atomic UTF-8 write:
    1. Write UTF-8 to `.tmp.<uuid>` in the same parent directory.
    2. `flush()` + `os.fsync(f.fileno())` + close.
    3. Record `(rel_path, sha256)` in `echo_cache` before replacing.
    4. `os.replace(tmp, target)` with 6-attempt exponential backoff
       (20ms, 40ms, 80ms, 160ms, 320ms, 320ms) retrying `PermissionError`
       when `getattr(exc, "winerror", None) in (5, 32)`.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    sha256 = compute_sha256(content)
    tmp_path = target.parent / f".tmp.{uuid.uuid4().hex}"

    if echo_cache is not None and memories_root is not None:
        try:
            rel = target.resolve().relative_to(memories_root.resolve()).as_posix()
            echo_cache.record(rel, sha256)
        except ValueError:
            pass

    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())

        last_exc: PermissionError | None = None
        for attempt, delay in enumerate(_BACKOFF_DELAYS_SECONDS):
            try:
                os.replace(tmp_path, target)
                return sha256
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
