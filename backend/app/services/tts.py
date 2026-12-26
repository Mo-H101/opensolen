"""100% Permissive Offline Neural TTS Service for OpenSolen v2.0 (M1.3).

- English: Lazy-loaded Kokoro-82M via `sherpa-onnx >= 2.0.4` (Apache-2.0, zero espeak-ng),
  compact permissive Python pre-normalizer, 0.89 peak normalization + 8 ms fade-in/out,
  sentence-chunked synthesis (`max_num_sentences=1`), thread-safe LRU cache, and 5-minute
  idle TTL session eviction (`del session; gc.collect()`).
- Persian (optional): Process-isolated `PiperStdioClient` communicating with a user-downloaded
  `piper-helper.exe --stdio` binary strictly over 4-byte big-endian length-prefixed binary
  stdin/stdout pipes (zero in-process piper/espeak imports, zero TCP ports, strict voice
  allowlist, optional SHA-256 verification, 5-minute idle `{"op": "shutdown"}` auto-reap,
  and clean `pack_not_installed` graceful degradation to browser `window.speechSynthesis`).
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
import ctypes
from dataclasses import dataclass
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable
import wave

from app.core.config import settings
from app.services.onnx_runtime import (
    DEFAULT_IDLE_TTL_SECONDS,
    IdleSessionEvictor,
    register_idle_evictor,
)

logger = logging.getLogger("opensolen.tts")

KOKORO_TTS_VOICES: list[dict[str, Any]] = [
    {
        "id": "af_heart",
        "sid": 3,
        "label": "Heart",
        "description": "Warm Natural Female (US)",
        "lang": "en-US",
        "gender": "Female",
        "engine": "kokoro",
    },
    {
        "id": "af_bella",
        "sid": 2,
        "label": "Bella",
        "description": "Clear Expressive Female (US)",
        "lang": "en-US",
        "gender": "Female",
        "engine": "kokoro",
    },
    {
        "id": "am_michael",
        "sid": 16,
        "label": "Michael",
        "description": "Natural Male (US)",
        "lang": "en-US",
        "gender": "Male",
        "engine": "kokoro",
    },
    {
        "id": "bm_george",
        "sid": 26,
        "label": "George",
        "description": "Natural Male (UK)",
        "lang": "en-GB",
        "gender": "Male",
        "engine": "kokoro",
    },
]

PIPER_TTS_VOICES: list[dict[str, str]] = [
    {
        "id": "fa_IR-amir-medium",
        "label": "Amir",
        "description": "Persian Male (Optional Isolated Pack)",
        "lang": "fa-IR",
        "gender": "Male",
        "engine": "piper",
    },
    {
        "id": "fa_IR-gyro-medium",
        "label": "Gyro",
        "description": "Persian (Optional Isolated Pack)",
        "lang": "fa-IR",
        "gender": "Male",
        "engine": "piper",
    },
]

CURATED_LOCAL_VOICES: list[dict[str, Any]] = KOKORO_TTS_VOICES + PIPER_TTS_VOICES
CURATED_TTS_VOICES: list[dict[str, Any]] = CURATED_LOCAL_VOICES

KOKORO_VOICE_MAP: dict[str, dict[str, Any]] = {v["id"]: v for v in KOKORO_TTS_VOICES}
PIPER_VOICE_MAP: dict[str, dict[str, str]] = {v["id"]: v for v in PIPER_TTS_VOICES}

KOKORO_VOICE_IDS: frozenset[str] = frozenset(KOKORO_VOICE_MAP)
PIPER_VOICE_IDS: frozenset[str] = frozenset(PIPER_VOICE_MAP)
CURATED_VOICE_IDS: frozenset[str] = KOKORO_VOICE_IDS | PIPER_VOICE_IDS

PERSIAN_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
VALID_TTS_PROVIDERS: frozenset[str] = frozenset({"local", "kokoro", "piper", "browser"})

MISSING_MODEL_MESSAGE = (
    "Local Kokoro TTS voice pack is not downloaded yet. "
    "Run backend/scripts/download_tts_models.py to install offline voices."
)
PIPER_PACK_NOT_INSTALLED_MESSAGE = (
    "Optional Persian Piper voice pack or piper-helper binary is not installed; "
    "falling back to browser speech synthesis."
)

TTS_CACHE_MAX_ENTRIES = 24
TTS_CACHE_MAX_CLIP_BYTES = 4 * 1024 * 1024  # 4 MB
_tts_cache_lock = threading.Lock()
_tts_cache: OrderedDict[tuple[str, str, str, str], tuple[bytes, str]] = OrderedDict()

# Curated technical vocabulary expansions (100% permissive pure Python)
_CURATED_TECH_VOCAB: dict[str, str] = {
    "FastAPI": "Fast A P I",
    "ChromaDB": "Chroma D B",
    "SQLite": "S Q Lite",
    "PostgreSQL": "Post gres Q L",
    "PyTorch": "Pie Torch",
    "WebView2": "Web View 2",
    "ONNX": "Onnix",
    "JSON": "Jason",
    "YAML": "Yammel",
    "OAuth": "O Auth",
    "TypeScript": "Type Script",
    "JavaScript": "Java Script",
    "GitHub": "Git Hub",
    "OpenAI": "Open A I",
    "macOS": "mac O S",
    "iOS": "i O S",
    "Next.js": "Next J S",
    "Node.js": "Node J S",
    "Vue.js": "Vue J S",
    "Uvicorn": "Uvicorn",
    "Tauri": "Tow ree",
    "NumPy": "Num Pie",
    "PyPI": "Pie P I",
    "kubectl": "kube control",
    "gRPC": "G R P C",
    "GraphQL": "Graph Q L",
    "WebSocket": "Web Socket",
    "WebSockets": "Web Sockets",
}

# Short uppercase words that should remain spoken as words rather than spelled out
_KEEP_UPPER_WORDS: frozenset[str] = frozenset(
    {"I", "A", "OK", "AM", "PM", "NO", "SO", "OR", "IN", "ON", "AT", "TO", "UP", "BY", "OF", "AS", "IS", "IT", "IF", "AN", "BE", "DO", "GO", "WE", "HE", "ME", "MY", "US"}
)

_CURATED_VOCAB_RE = re.compile(
    r"(?<![A-Za-z0-9_])("
    + "|".join(re.escape(k) for k in sorted(_CURATED_TECH_VOCAB, key=len, reverse=True))
    + r")(?![A-Za-z0-9_])"
)
_CAMEL_BOUNDARY_1_RE = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_BOUNDARY_2_RE = re.compile(r"([A-Z]+)([A-Z][a-z])")
_ALL_CAPS_ACRONYM_RE = re.compile(r"\b([A-Z]{2,6})\b")

# Binary framing constants for isolated Piper `--stdio` protocol
_FRAME_HEADER_STRUCT = struct.Struct(">I")
_MAX_FRAME_BYTES = 32 * 1024 * 1024  # 32 MB ceiling per frame


@dataclass(frozen=True)
class TTSSynthesisResult:
    audio_bytes: bytes
    media_type: str
    voice: str
    engine: str


@dataclass(frozen=True)
class KokoroPackPaths:
    model: Path
    voices: Path
    tokens: Path
    lexicon: Path | None = None
    rule_fsts: Path | None = None
    data_dir: Path | None = None


class EmptyTTSTextError(ValueError):
    """Raised when no speakable text remains after markdown/code stripping."""


class InvalidTTSVoiceError(ValueError):
    """Raised when a requested voice fails strict allowlist/pattern validation."""


class TTSSynthesisError(RuntimeError):
    """Raised when a TTS engine fails to produce audio."""


class TTSModelMissingError(TTSSynthesisError):
    """Raised when required local ONNX model weights are not present on disk."""


class TTSPackNotInstalledError(TTSModelMissingError):
    """Raised when an optional isolated TTS pack (e.g., Persian Piper helper) is absent."""

    code: str = "pack_not_installed"


def _kokoro_num_threads() -> int:
    return min(4, max(2, (os.cpu_count() or 2) // 2))


def _resolve_idle_ttl_seconds() -> float:
    try:
        val = float(getattr(settings, "tts_idle_ttl_seconds", DEFAULT_IDLE_TTL_SECONDS))
        return max(1.0, val)
    except (TypeError, ValueError):
        return DEFAULT_IDLE_TTL_SECONDS


_kokoro_evictor: IdleSessionEvictor[Any] = register_idle_evictor(
    IdleSessionEvictor(
        name="sherpa-onnx-kokoro",
        ttl_seconds=DEFAULT_IDLE_TTL_SECONDS,
    )
)


def _compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _write_length_prefixed_frame(stream: Any, payload: bytes) -> None:
    if len(payload) > _MAX_FRAME_BYTES:
        raise TTSSynthesisError("Piper stdio frame exceeds maximum allowed size.")
    stream.write(_FRAME_HEADER_STRUCT.pack(len(payload)))
    stream.write(payload)
    stream.flush()


def _read_exact(stream: Any, num_bytes: int) -> bytes:
    buf = bytearray()
    while len(buf) < num_bytes:
        chunk = stream.read(num_bytes - len(buf))
        if not chunk:
            raise EOFError("Unexpected EOF reading from piper-helper stdio pipe.")
        buf.extend(chunk)
    return bytes(buf)


def _read_length_prefixed_frame(stream: Any) -> bytes:
    header = _read_exact(stream, _FRAME_HEADER_STRUCT.size)
    (length,) = _FRAME_HEADER_STRUCT.unpack(header)
    if length > _MAX_FRAME_BYTES:
        raise TTSSynthesisError(f"Piper stdio response frame too large ({length} bytes).")
    if length == 0:
        return b""
    return _read_exact(stream, length)


def _wrap_pcm16_wav(pcm_bytes: bytes, sample_rate: int = 22050) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


_MSVC_CRT_MARKER_DLLS: tuple[str, ...] = (
    "msvcp140.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
)


def _dir_has_msvc_crt_dlls(directory: Path) -> bool:
    """Return True when *directory* contains bundled MSVC CRT DLLs (case-insensitive)."""
    if not directory.is_dir():
        return False
    for dll in _MSVC_CRT_MARKER_DLLS:
        if (directory / dll).is_file() or (directory / dll.upper()).is_file():
            return True
    return False


def _resolve_bundled_msvc_crt_dirs(exe_path: Path | None = None) -> list[Path]:
    """Locate bundled MSVC CRT DLL directories (e.g. `runtime/python/`, `runtime/msvc/`)."""
    py_dir = Path(sys.executable).resolve().parent
    file_path = Path(__file__).resolve()
    # backend/app/services/tts.py -> parents[2] is backend/, parents[3] is repo or runtime/ dir
    backend_dir = file_path.parents[2]
    parent_root = backend_dir.parent

    raw_candidates: list[Path] = [
        py_dir,
        py_dir / "DLLs",
        parent_root / "python",
        parent_root / "msvc",
        parent_root / "runtime" / "python",
        parent_root / "runtime" / "msvc",
    ]
    if exe_path is not None:
        raw_candidates.append(Path(exe_path).resolve().parent)

    crt_dirs: list[Path] = []
    fallback_dirs: list[Path] = []
    seen: set[str] = set()
    for cand in raw_candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        key = str(resolved).lower() if os.name == "nt" else str(resolved)
        if key in seen or not resolved.is_dir():
            continue
        seen.add(key)
        if _dir_has_msvc_crt_dlls(resolved):
            crt_dirs.append(resolved)
        elif resolved == py_dir:
            fallback_dirs.append(resolved)

    return crt_dirs + [d for d in fallback_dirs if d not in crt_dirs]


def _build_piper_subprocess_env(
    exe_path: Path | None = None,
    *,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build subprocess env for `piper.exe` with bundled MSVC CRT dirs prepended to PATH."""
    env = dict(os.environ if base_env is None else base_env)
    crt_dirs = _resolve_bundled_msvc_crt_dirs(exe_path)
    if not crt_dirs:
        return env

    # Preserve single canonical PATH key on Windows (avoid duplicate Path + PATH)
    path_key = "PATH"
    if os.name == "nt":
        for k in list(env.keys()):
            if k.upper() == "PATH":
                path_key = k
                break

    existing_raw = env.get(path_key, "")
    existing_parts = [p for p in existing_raw.split(os.pathsep) if p]
    existing_norm = {
        (p.lower() if os.name == "nt" else p) for p in existing_parts
    }
    prepend: list[str] = []
    for d in crt_dirs:
        d_str = str(d)
        norm = d_str.lower() if os.name == "nt" else d_str
        if norm not in existing_norm:
            prepend.append(d_str)
            existing_norm.add(norm)
    if prepend:
        env[path_key] = os.pathsep.join(prepend + existing_parts)
    return env


@contextmanager
def _suppress_windows_error_dialogs() -> Iterator[None]:
    """Suppress blocking Win32 missing-DLL / GP-fault modal dialogs for child processes."""
    if os.name != "nt":
        yield
        return
    # SEM_FAILCRITICALERRORS (0x0001) | SEM_NOGPFAULTERRORBOX (0x0002) | SEM_NOOPENFILEERRORBOX (0x8000)
    flags = 0x0001 | 0x0002 | 0x8000
    prev_mode: int | None = None
    try:
        kernel32 = getattr(ctypes, "windll", None)
        if kernel32 is not None:
            prev_mode = int(kernel32.kernel32.SetErrorMode(flags))
    except Exception:
        prev_mode = None
    try:
        yield
    finally:
        if prev_mode is not None:
            try:
                ctypes.windll.kernel32.SetErrorMode(prev_mode)
            except Exception:
                pass


class PiperStdioClient:
    """
    Process-isolated client for the optional user-downloaded `piper-helper.exe --stdio`
    binary. Communicates strictly over binary-mode 4-byte big-endian length-prefixed
    stdin/stdout pipes (zero TCP ports, zero in-process piper/espeak Python imports).
    """

    def __init__(
        self,
        *,
        command_provider: Callable[[], list[str] | None] | None = None,
        expected_sha256_provider: Callable[[], str] | None = None,
        idle_ttl_seconds: float = DEFAULT_IDLE_TTL_SECONDS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._command_provider = command_provider
        self._expected_sha256_provider = expected_sha256_provider
        self.idle_ttl_seconds = max(1.0, float(idle_ttl_seconds))
        self._clock: Callable[[], float] = clock or time.monotonic
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._last_used: float = 0.0
        self._shutdown_sent: bool = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def _resolve_command(self) -> list[str] | None:
        if self._command_provider is not None:
            return self._command_provider()
        helper = _resolve_piper_helper_binary()
        if helper is None:
            return None
        return [str(helper), "--stdio"]

    def _verify_binary_sha256(self, binary_path: Path) -> None:
        # Mandatory pre-spawn pack verification whenever binary lives inside packs/voice-fa-piper
        try:
            piper_pack_dir = (settings.packs_path / "voice-fa-piper").resolve()
            resolved_bin = Path(binary_path).resolve()
            if resolved_bin.is_relative_to(piper_pack_dir):
                from app.services.packs.download_manager import (
                    PackError,
                    verify_pack_executable,
                )

                rel_posix = resolved_bin.relative_to(piper_pack_dir).as_posix()
                try:
                    verify_pack_executable("voice-fa-piper", rel_posix)
                except PackError as exc:
                    raise TTSSynthesisError(
                        f"Piper helper binary failed pre-spawn pack SHA-256 verification: {exc}"
                    ) from exc
        except TTSSynthesisError:
            raise
        except Exception:
            pass

        expected = ""
        if self._expected_sha256_provider is not None:
            expected = (self._expected_sha256_provider() or "").strip().lower()
        else:
            expected = (getattr(settings, "tts_piper_helper_sha256", "") or "").strip().lower()
        if not expected:
            return
        actual = _compute_file_sha256(binary_path)
        if actual != expected:
            raise TTSSynthesisError(
                "Piper helper binary failed SHA-256 integrity verification."
            )

    def _ensure_process_locked(self) -> subprocess.Popen[bytes]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc

        cmd = self._resolve_command()
        if not cmd:
            raise TTSPackNotInstalledError(PIPER_PACK_NOT_INSTALLED_MESSAGE)

        exe_path = Path(cmd[0])
        if exe_path.is_file():
            self._verify_binary_sha256(exe_path)

        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.DEVNULL,
            "bufsize": 0,
            "env": _build_piper_subprocess_env(exe_path),
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

        try:
            with _suppress_windows_error_dialogs():
                self._proc = subprocess.Popen(cmd, **popen_kwargs)
            self._last_used = self._clock()
            self._shutdown_sent = False
            return self._proc
        except OSError as exc:
            self._proc = None
            raise TTSPackNotInstalledError(PIPER_PACK_NOT_INSTALLED_MESSAGE) from exc

    def _terminate_locked(self, *, graceful: bool = True) -> None:
        proc = self._proc
        self._proc = None
        self._last_used = 0.0
        if proc is None:
            return

        if graceful and proc.poll() is None and proc.stdin is not None:
            try:
                shutdown_payload = json.dumps({"op": "shutdown"}).encode("utf-8")
                _write_length_prefixed_frame(proc.stdin, shutdown_payload)
                self._shutdown_sent = True
            except Exception:
                pass
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                pass

        for pipe in (proc.stdin, proc.stdout):
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass

        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def synthesize(
        self,
        *,
        text: str,
        voice_id: str,
        model_path: Path,
        config_path: Path,
        length_scale: float = 1.0,
    ) -> bytes:
        if voice_id not in PIPER_VOICE_IDS:
            raise InvalidTTSVoiceError("Invalid or unsupported Persian Piper voice.")

        request_obj = {
            "op": "synthesize",
            "voice": voice_id,
            "model_path": str(model_path),
            "config_path": str(config_path),
            "text": text,
            "length_scale": float(length_scale),
        }
        request_bytes = json.dumps(request_obj, ensure_ascii=False).encode("utf-8")

        with self._lock:
            proc = self._ensure_process_locked()
            assert proc.stdin is not None and proc.stdout is not None
            try:
                _write_length_prefixed_frame(proc.stdin, request_bytes)
                header_raw = _read_length_prefixed_frame(proc.stdout)
                header = json.loads(header_raw.decode("utf-8"))
                if not isinstance(header, dict) or not header.get("ok"):
                    err_msg = str(
                        (header or {}).get("error") or "Piper helper returned synthesis error."
                    )
                    raise TTSSynthesisError(err_msg)

                audio_frame = _read_length_prefixed_frame(proc.stdout)
                self._last_used = self._clock()
            except TTSSynthesisError:
                raise
            except Exception as exc:
                self._terminate_locked(graceful=False)
                raise TTSSynthesisError(f"Piper stdio pipe communication failed: {exc}") from exc

        if not audio_frame:
            raise TTSSynthesisError("Piper helper returned empty audio frame.")

        fmt = str(header.get("format") or "wav").lower()
        if fmt == "pcm":
            sample_rate = int(header.get("sample_rate") or 22050)
            return _wrap_pcm16_wav(audio_frame, sample_rate=sample_rate)
        return audio_frame

    def reap_if_idle(self, now: float | None = None) -> bool:
        """Send graceful `{\"op\": \"shutdown\"}` and reap helper if idle past TTL."""
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._proc = None
                return False
            current = self._clock() if now is None else float(now)
            if (current - self._last_used) < self.idle_ttl_seconds:
                return False
            self._terminate_locked(graceful=True)
            return True

    def shutdown(self) -> None:
        with self._lock:
            self._terminate_locked(graceful=True)


_piper_client = PiperStdioClient(idle_ttl_seconds=DEFAULT_IDLE_TTL_SECONDS)


def clear_tts_cache() -> None:
    """Clear the in-memory TTS audio LRU cache (used by tests)."""
    with _tts_cache_lock:
        _tts_cache.clear()


def reset_tts_engines() -> None:
    """Release cached lazy-loaded Kokoro session and shut down any Piper helper process."""
    _kokoro_evictor.evict_now()
    _piper_client.shutdown()


def evict_idle_tts_engines(now: float | None = None) -> dict[str, bool]:
    """Evict idle Kokoro session and reap idle Piper helper process if past TTL."""
    _kokoro_evictor.ttl_seconds = _resolve_idle_ttl_seconds()
    _piper_client.idle_ttl_seconds = _resolve_idle_ttl_seconds()
    return {
        "kokoro": _kokoro_evictor.evict_if_idle(now=now),
        "piper": _piper_client.reap_if_idle(now=now),
    }


def get_active_provider() -> str:
    raw = (settings.tts_provider or "local").strip().lower()
    return raw if raw in VALID_TTS_PROVIDERS else "local"


def _is_non_empty_file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _iter_candidate_dirs(roots: list[Path]) -> list[Path]:
    """Return each existing root directory plus its immediate subdirectories."""
    out: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        try:
            resolved = root.resolve()
        except OSError:
            continue
        if not resolved.is_dir():
            continue
        if resolved not in seen:
            seen.add(resolved)
            out.append(resolved)
        try:
            for child in sorted(resolved.iterdir(), key=lambda p: p.name):
                if child.is_dir() and not child.name.startswith("."):
                    child_resolved = child.resolve()
                    if child_resolved not in seen:
                        seen.add(child_resolved)
                        out.append(child_resolved)
        except OSError:
            pass
    return out


def _kokoro_candidate_roots() -> list[Path]:
    """Return search roots for Kokoro weights (pack install dir first when not overridden)."""
    roots: list[Path] = []
    # If tts_models_dir is explicitly set (e.g. unit tests or custom override), still
    # check both the installed pack dir and tts_models_path/kokoro.
    explicit_models_dir = (getattr(settings, "tts_models_dir", "") or "").strip()
    if explicit_models_dir:
        roots.append(settings.tts_models_path / "kokoro")
        roots.append(settings.packs_path / "voice-en-kokoro")
    else:
        roots.append(settings.packs_path / "voice-en-kokoro")
        roots.append(settings.tts_models_path / "kokoro")
    return roots


def _piper_candidate_roots() -> list[Path]:
    explicit_models_dir = (getattr(settings, "tts_models_dir", "") or "").strip()
    if explicit_models_dir:
        return [settings.tts_models_path / "piper", settings.packs_path / "voice-fa-piper"]
    return [settings.packs_path / "voice-fa-piper", settings.tts_models_path / "piper"]


def _resolve_kokoro_model_files() -> KokoroPackPaths | None:
    """Resolve sherpa-onnx Kokoro-82M pack files under `<packs_path>/voice-en-kokoro` or `<tts_models_path>/kokoro`."""
    for kokoro_dir in _iter_candidate_dirs(_kokoro_candidate_roots()):
        model_path: Path | None = None
        for candidate_name in (
            "model.int8.onnx",
            "kokoro-v1.0.int8.onnx",
            "model.onnx",
            "kokoro-v1.0.onnx",
            "model_quantized.onnx",
        ):
            candidate = kokoro_dir / candidate_name
            if _is_non_empty_file(candidate):
                model_path = candidate
                break
        if model_path is None:
            continue

        voices_path: Path | None = None
        for candidate_name in ("voices.bin", "voices-v1.0.bin"):
            candidate = kokoro_dir / candidate_name
            if _is_non_empty_file(candidate):
                voices_path = candidate
                break
        if voices_path is None:
            continue

        tokens_path = kokoro_dir / "tokens.txt"
        if not _is_non_empty_file(tokens_path):
            continue

        lexicon_path: Path | None = None
        for lex_name in ("lexicon-us-en.txt", "lexicon-gb-en.txt", "lexicon.txt"):
            lex_candidate = kokoro_dir / lex_name
            if _is_non_empty_file(lex_candidate):
                lexicon_path = lex_candidate
                break

        fst_candidate = kokoro_dir / "english-tn.fst"
        rule_fsts_path = fst_candidate if _is_non_empty_file(fst_candidate) else None

        data_dir_candidate = kokoro_dir / "espeak-ng-data"
        data_dir_path = data_dir_candidate if data_dir_candidate.is_dir() else None

        return KokoroPackPaths(
            model=model_path,
            voices=voices_path,
            tokens=tokens_path,
            lexicon=lexicon_path,
            rule_fsts=rule_fsts_path,
            data_dir=data_dir_path,
        )
    return None


def _resolve_piper_helper_binary() -> Path | None:
    override = (getattr(settings, "tts_piper_helper_path", "") or "").strip()
    if override:
        p = Path(override).expanduser().resolve()
        return p if _is_non_empty_file(p) else None

    names = (
        ("piper-helper.exe", "piper-helper", "piper.exe", "piper")
        if os.name == "nt"
        else ("piper-helper", "piper-helper.exe", "piper", "piper.exe")
    )
    for piper_dir in _iter_candidate_dirs(_piper_candidate_roots()):
        for name in names:
            candidate = piper_dir / name
            if _is_non_empty_file(candidate):
                return candidate
    return None


def _is_standalone_piper_cli(binary_path: Path) -> bool:
    """Return True when *binary_path* is the official standalone `piper.exe` CLI (not `piper-helper.exe --stdio`)."""
    return binary_path.name.lower() in ("piper.exe", "piper")


def _resolve_piper_model_files(voice_id: str) -> tuple[Path, Path] | None:
    # Strict allowlist guard prevents any path traversal
    if voice_id not in PIPER_VOICE_IDS:
        return None
    for piper_dir in _iter_candidate_dirs(_piper_candidate_roots()):
        onnx_path = piper_dir / f"{voice_id}.onnx"
        config_path = piper_dir / f"{voice_id}.onnx.json"
        if _is_non_empty_file(onnx_path) and _is_non_empty_file(config_path):
            return onnx_path, config_path
    return None


def get_models_ready() -> dict[str, bool]:
    kokoro_ready = _resolve_kokoro_model_files() is not None
    helper_ready = _resolve_piper_helper_binary() is not None
    default_fa = (settings.tts_default_fa_voice or "fa_IR-amir-medium").strip()
    piper_weights_ready = _resolve_piper_model_files(default_fa) is not None or any(
        _resolve_piper_model_files(v["id"]) is not None for v in PIPER_TTS_VOICES
    )
    return {
        "kokoro": kokoro_ready,
        "piper_fa": helper_ready and piper_weights_ready,
    }


def get_tts_catalog() -> dict[str, Any]:
    provider = get_active_provider()
    models_ready = get_models_ready()
    helper_ready = _resolve_piper_helper_binary() is not None

    voices_out: list[dict[str, Any]] = []
    if provider in ("local", "kokoro"):
        for v in KOKORO_TTS_VOICES:
            voices_out.append(
                {
                    "id": v["id"],
                    "label": v["label"],
                    "description": v["description"],
                    "lang": v["lang"],
                    "language": v["lang"],
                    "gender": v["gender"],
                    "engine": "kokoro",
                    "available": models_ready["kokoro"],
                }
            )
    if provider in ("local", "piper"):
        for v in PIPER_TTS_VOICES:
            voices_out.append(
                {
                    "id": v["id"],
                    "label": v["label"],
                    "description": v["description"],
                    "lang": v["lang"],
                    "language": v["lang"],
                    "gender": v["gender"],
                    "engine": "piper",
                    "available": helper_ready and (_resolve_piper_model_files(v["id"]) is not None),
                }
            )

    return {
        "provider": provider,
        "default_voice": settings.tts_default_en_voice,
        "default_voice_fa": settings.tts_default_fa_voice,
        "models_ready": models_ready,
        "voices": voices_out,
    }


def _trim_cleanly(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    snippet = text[:max_chars]
    sentence_matches = list(re.finditer(r"[.!?؟۔]+(?=\s|$)", snippet))
    if sentence_matches:
        last_end = sentence_matches[-1].end()
        if last_end >= max_chars // 2:
            return snippet[:last_end].strip()
    last_space = snippet.rfind(" ")
    if last_space >= max_chars // 2:
        return snippet[:last_space].strip()
    return snippet.strip()


def clean_text_for_speech(text: str, max_chars: int | None = None) -> str:
    """Strip fenced code, URLs, markdown symbols, and LaTeX delimiters for natural speech."""
    if not text:
        return ""

    cleaned = text
    cleaned = re.sub(r"```[\s\S]*?```", " ", cleaned)
    cleaned = re.sub(r"<think(?:ing)?>[\s\S]*?</think(?:ing)?>", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = cleaned.replace("`", " ")
    cleaned = cleaned.replace("$$", " ")
    cleaned = re.sub(r"\$([^$\n]+)\$", r"\1", cleaned)
    cleaned = cleaned.replace("$", " ")
    cleaned = re.sub(r"</?[a-zA-Z][^>]*>", " ", cleaned)
    cleaned = re.sub(r"^\s{0,3}#{1,6}\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*>\s?", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*[-*_]{3,}\s*$", " ", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*[-*+]\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*\d+\.\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = cleaned.replace("|", " ")
    cleaned = re.sub(r"[*~]+", "", cleaned)
    cleaned = re.sub(r"(?<!\w)_+|_+(?!\w)", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    limit = settings.tts_max_chars if max_chars is None else max_chars
    return _trim_cleanly(cleaned, max(1, int(limit)))


def normalize_english_for_kokoro(text: str) -> str:
    """
    Compact, 100% permissive Python pre-normalizer run before `sherpa-onnx` Kokoro TTS:
      1. Expands curated tech vocabulary (`FastAPI`, `ChromaDB`, `SQLite`, `ONNX`, ...).
      2. Splits `camelCase` / `PascalCase` identifiers (`useLocalTTS` -> `use Local TTS`).
      3. Spaces unknown all-caps acronyms (`GPU` -> `G P U`, `TTS` -> `T T S`).
    """
    if not text:
        return ""

    # 1. Curated tech vocabulary (applied first so e.g. FastAPI -> Fast A P I)
    out = _CURATED_VOCAB_RE.sub(lambda m: _CURATED_TECH_VOCAB[m.group(1)], text)

    # 2. Split camelCase / PascalCase boundaries
    out = _CAMEL_BOUNDARY_2_RE.sub(r"\1 \2", out)
    out = _CAMEL_BOUNDARY_1_RE.sub(r"\1 \2", out)

    # 3. Space unknown all-caps acronyms (2-6 letters)
    def _space_acronym(match: re.Match[str]) -> str:
        word = match.group(1)
        if word in _KEEP_UPPER_WORDS:
            return word
        return " ".join(word)

    out = _ALL_CAPS_ACRONYM_RE.sub(_space_acronym, out)
    return re.sub(r"\s+", " ", out).strip()


def is_persian_text(cleaned_text: str) -> bool:
    """Return True when cleaned_text contains a meaningful ratio of Persian/Arabic script."""
    if not cleaned_text:
        return False
    persian_count = len(PERSIAN_ARABIC_CHAR_RE.findall(cleaned_text))
    if persian_count == 0:
        return False
    alpha_count = sum(1 for ch in cleaned_text if ch.isalpha())
    if alpha_count == 0:
        return False
    ratio = persian_count / alpha_count
    return ratio >= 0.25


def clamp_rate(rate: float) -> float:
    """Clamp speech rate multiplier to [0.5, 2.0]."""
    try:
        numeric = float(rate)
    except (TypeError, ValueError):
        numeric = 1.0
    if not math.isfinite(numeric):
        numeric = 1.0
    return min(2.0, max(0.5, numeric))


def resolve_voice_and_engine(
    requested_voice: str | None,
    cleaned_text: str,
    provider: str | None = None,
) -> tuple[str, str]:
    """
    Resolve 'auto'/None via EN/FA detection or strictly validate an explicit voice ID
    against the curated allowlist for the active provider.
    Returns (voice_id, engine).
    """
    active_provider = (provider or get_active_provider()).strip().lower()
    raw = (requested_voice or "").strip()

    if not raw or raw.lower() == "auto":
        persian = is_persian_text(cleaned_text)
        if active_provider == "kokoro":
            default_en = settings.tts_default_en_voice
            return (default_en if default_en in KOKORO_VOICE_IDS else "af_heart"), "kokoro"
        if active_provider == "piper":
            default_fa = settings.tts_default_fa_voice
            return (default_fa if default_fa in PIPER_VOICE_IDS else "fa_IR-amir-medium"), "piper"
        if persian:
            default_fa = settings.tts_default_fa_voice
            return (default_fa if default_fa in PIPER_VOICE_IDS else "fa_IR-amir-medium"), "piper"
        default_en = settings.tts_default_en_voice
        return (default_en if default_en in KOKORO_VOICE_IDS else "af_heart"), "kokoro"

    if any(ch in raw for ch in ("/", "\\", "..", ";", "|", "&", "<", ">", "\n", "\r", "\x00")):
        raise InvalidTTSVoiceError("Invalid or unsupported TTS voice.")

    if raw in KOKORO_VOICE_IDS and active_provider in ("local", "kokoro"):
        return raw, "kokoro"

    if raw in PIPER_VOICE_IDS and active_provider in ("local", "piper"):
        return raw, "piper"

    raise InvalidTTSVoiceError("Invalid or unsupported TTS voice.")


def resolve_voice(requested_voice: str | None, cleaned_text: str) -> str:
    """Backwards-compatible helper returning only the resolved voice ID."""
    voice_id, _engine = resolve_voice_and_engine(requested_voice, cleaned_text)
    return voice_id


def _cache_get(key: tuple[str, str, str, str]) -> tuple[bytes, str] | None:
    with _tts_cache_lock:
        cached = _tts_cache.get(key)
        if cached is not None:
            _tts_cache.move_to_end(key)
        return cached


def _cache_set(key: tuple[str, str, str, str], value: tuple[bytes, str]) -> None:
    audio_bytes, _media_type = value
    if len(audio_bytes) > TTS_CACHE_MAX_CLIP_BYTES:
        return
    with _tts_cache_lock:
        _tts_cache[key] = value
        _tts_cache.move_to_end(key)
        while len(_tts_cache) > TTS_CACHE_MAX_ENTRIES:
            _tts_cache.popitem(last=False)


def _postprocess_float32_audio(samples: Any, sample_rate: int) -> Any:
    """
    Apply 0.89 peak normalization (preventing int8/clipping distortion) and an
    8 ms linear fade-in / fade-out ramp to eliminate chunk boundary clicks.
    Pure numpy — zero copyleft dependencies.
    """
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32).reshape(-1).copy()
    if arr.size == 0:
        return arr

    # Replace any non-finite values safely
    if not np.all(np.isfinite(arr)):
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.89, neginf=-0.89)

    peak = float(np.max(np.abs(arr)))
    if peak > 0.89:
        arr *= 0.89 / peak

    fade_samples = min(arr.size // 2, max(1, int(round(sample_rate * 0.008))))
    if fade_samples > 0:
        ramp = np.linspace(0.0, 1.0, fade_samples, dtype=np.float32)
        arr[:fade_samples] *= ramp
        arr[-fade_samples:] *= ramp[::-1]

    return arr


def _encode_float32_pcm_wav(samples: Any, sample_rate: int) -> bytes:
    """Post-process and encode mono float32 audio samples into 16-bit PCM WAV bytes."""
    import numpy as np

    processed = _postprocess_float32_audio(samples, int(sample_rate))
    pcm16 = (np.clip(processed, -1.0, 1.0) * 32767.0).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def build_kokoro_tts_config(pack: KokoroPackPaths, sherpa_mod: Any | None = None) -> Any:
    """Construct a `sherpa_onnx.OfflineTtsConfig` for Kokoro-82M (lazy import)."""
    if sherpa_mod is None:
        try:
            import sherpa_onnx as sherpa_mod  # Lazy import to preserve cold-start budget
        except ImportError as exc:
            raise TTSModelMissingError(
                "sherpa-onnx is not installed. Install sherpa-onnx>=2.0.4 and download Kokoro models."
            ) from exc

    kokoro_kwargs: dict[str, Any] = {
        "model": str(pack.model),
        "voices": str(pack.voices),
        "tokens": str(pack.tokens),
        "lexicon": str(pack.lexicon) if pack.lexicon is not None else "",
        "lang": "en",
    }
    if pack.data_dir is not None:
        kokoro_kwargs["data_dir"] = str(pack.data_dir)
    try:
        kokoro_cfg = sherpa_mod.OfflineTtsKokoroModelConfig(**kokoro_kwargs)
    except TypeError:
        kokoro_kwargs.pop("data_dir", None)
        kokoro_cfg = sherpa_mod.OfflineTtsKokoroModelConfig(**kokoro_kwargs)
    model_cfg = sherpa_mod.OfflineTtsModelConfig(
        kokoro=kokoro_cfg,
        num_threads=_kokoro_num_threads(),
        debug=False,
        provider="cpu",
    )
    return sherpa_mod.OfflineTtsConfig(
        model=model_cfg,
        rule_fsts=str(pack.rule_fsts) if pack.rule_fsts is not None else "",
        max_num_sentences=1,
    )


def _get_kokoro_engine() -> Any:
    pack = _resolve_kokoro_model_files()
    if pack is None:
        raise TTSModelMissingError(MISSING_MODEL_MESSAGE)

    _kokoro_evictor.ttl_seconds = _resolve_idle_ttl_seconds()
    pack_key = (
        str(pack.model),
        str(pack.voices),
        str(pack.tokens),
        str(pack.lexicon) if pack.lexicon else "",
        str(pack.rule_fsts) if pack.rule_fsts else "",
        str(pack.data_dir) if pack.data_dir else "",
    )

    def _loader() -> Any:
        try:
            import sherpa_onnx
        except ImportError as exc:
            raise TTSModelMissingError(
                "sherpa-onnx is not installed. Install sherpa-onnx>=2.0.4 and download Kokoro models."
            ) from exc

        cfg = build_kokoro_tts_config(pack, sherpa_mod=sherpa_onnx)
        return sherpa_onnx.OfflineTts(cfg)

    return _kokoro_evictor.get_or_load(_loader, key=pack_key)


async def warmup_tts_engines() -> None:
    """Pre-load the local Kokoro sherpa-onnx session off-loop if weights exist."""
    if not settings.tts_warmup_on_startup:
        return
    if get_active_provider() not in ("local", "kokoro"):
        return
    if _resolve_kokoro_model_files() is None:
        return
    try:
        await asyncio.to_thread(_get_kokoro_engine)
    except asyncio.CancelledError:
        raise
    except Exception:
        return


def _synthesize_kokoro_sync(cleaned_text: str, voice_id: str, rate: float) -> bytes:
    engine = _get_kokoro_engine()
    normalized = normalize_english_for_kokoro(cleaned_text)
    meta = KOKORO_VOICE_MAP.get(voice_id, {})
    sid = int(meta.get("sid", 0))
    num_speakers = int(getattr(engine, "num_speakers", 0) or 0)
    if num_speakers > 0 and sid >= num_speakers:
        sid = sid % num_speakers

    generated = engine.generate(
        normalized,
        sid=sid,
        speed=clamp_rate(rate),
    )
    samples = getattr(generated, "samples", None)
    sample_rate = int(getattr(generated, "sample_rate", 24000) or 24000)
    if samples is None or len(samples) == 0:
        raise TTSSynthesisError("Kokoro TTS returned no audio data.")

    audio_bytes = _encode_float32_pcm_wav(samples, sample_rate)
    if not audio_bytes:
        raise TTSSynthesisError("Kokoro TTS returned no audio data.")
    return audio_bytes


def _prepare_piper_compat_config(config_path: Path) -> tuple[Path, bool]:
    """
    Standalone `piper.exe` (2023.11.14-2) rejects multi-codepoint keys in `phoneme_id_map`
    (such as English diphthongs `aɪ`, `aʊ`, `ɔɪ`, `eɪ`, `oʊ` bundled into Piper 1.5.0
    voice configs like `fa_IR-amir-medium.onnx.json`). When multi-codepoint keys exist,
    write a sanitized temporary JSON config without modifying the SHA-256-verified file.
    """
    try:
        cfg_data = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return config_path, False

    pmap = cfg_data.get("phoneme_id_map") if isinstance(cfg_data, dict) else None
    if not isinstance(pmap, dict) or not any(len(str(k)) != 1 for k in pmap):
        return config_path, False

    sanitized = dict(cfg_data)
    sanitized["phoneme_id_map"] = {k: v for k, v in pmap.items() if len(str(k)) == 1}
    with tempfile.NamedTemporaryFile(
        "w", suffix=".piper.compat.json", encoding="utf-8", delete=False
    ) as tf:
        json.dump(sanitized, tf, ensure_ascii=False)
        return Path(tf.name), True


def _synthesize_piper_cli_sync(
    *,
    exe_path: Path,
    cleaned_text: str,
    voice_id: str,
    model_path: Path,
    config_path: Path,
    length_scale: float,
) -> bytes:
    """Run standalone `piper.exe` out-of-process with stdin text and raw PCM16 stdout."""
    if voice_id not in PIPER_VOICE_IDS:
        raise InvalidTTSVoiceError("Invalid or unsupported Persian Piper voice.")

    # Pre-spawn SHA-256 verification when binary resides in packs/voice-fa-piper
    _piper_client._verify_binary_sha256(exe_path)

    sample_rate = 22050
    try:
        cfg_data = json.loads(config_path.read_text(encoding="utf-8"))
        sr = int(((cfg_data or {}).get("audio") or {}).get("sample_rate") or 22050)
        if 8000 <= sr <= 48000:
            sample_rate = sr
    except Exception:
        pass

    effective_config_path, is_temp_config = _prepare_piper_compat_config(config_path)
    try:
        cmd = [
            str(exe_path),
            "--model",
            str(model_path),
            "--config",
            str(effective_config_path),
            "--length_scale",
            f"{float(length_scale):.3f}",
            "--output_raw",
        ]
        espeak_data = exe_path.parent / "espeak-ng-data"
        if espeak_data.is_dir():
            cmd.extend(["--espeak_data", str(espeak_data)])

        run_kwargs: dict[str, Any] = {
            "input": cleaned_text.encode("utf-8"),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "cwd": str(exe_path.parent),
            "env": _build_piper_subprocess_env(exe_path),
            "timeout": max(5.0, float(settings.tts_timeout_seconds)),
        }
        if os.name == "nt":
            run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

        try:
            with _suppress_windows_error_dialogs():
                completed = subprocess.run(cmd, **run_kwargs)
        except subprocess.TimeoutExpired as exc:
            raise TTSSynthesisError("Piper synthesis timed out.") from exc
        except OSError as exc:
            raise TTSPackNotInstalledError(PIPER_PACK_NOT_INSTALLED_MESSAGE) from exc

        if completed.returncode != 0 or not completed.stdout:
            err_tail = (completed.stderr or b"").decode("utf-8", errors="replace").strip()[-240:]
            raise TTSSynthesisError(f"Piper CLI synthesis failed (exit {completed.returncode}): {err_tail}")

        return _wrap_pcm16_wav(completed.stdout, sample_rate=sample_rate)
    finally:
        if is_temp_config:
            try:
                effective_config_path.unlink(missing_ok=True)
            except OSError:
                pass


def _synthesize_piper_sync(cleaned_text: str, voice_id: str, rate: float) -> bytes:
    files = _resolve_piper_model_files(voice_id)
    if files is None:
        raise TTSPackNotInstalledError(PIPER_PACK_NOT_INSTALLED_MESSAGE)

    onnx_path, config_path = files
    clamped = clamp_rate(rate)
    length_scale = 1.0 / clamped

    # Use standalone piper.exe CLI when that is the resolved binary (and no custom stdio provider is wired)
    if _piper_client._command_provider is None:
        helper = _resolve_piper_helper_binary()
        if helper is None:
            raise TTSPackNotInstalledError(PIPER_PACK_NOT_INSTALLED_MESSAGE)
        if _is_standalone_piper_cli(helper):
            return _synthesize_piper_cli_sync(
                exe_path=helper,
                cleaned_text=cleaned_text,
                voice_id=voice_id,
                model_path=onnx_path,
                config_path=config_path,
                length_scale=length_scale,
            )

    _piper_client.idle_ttl_seconds = _resolve_idle_ttl_seconds()
    return _piper_client.synthesize(
        text=cleaned_text,
        voice_id=voice_id,
        model_path=onnx_path,
        config_path=config_path,
        length_scale=length_scale,
    )


async def synthesize_speech(
    text: str,
    voice: str | None = None,
    rate: float = 1.0,
) -> TTSSynthesisResult:
    """
    Synthesize speech using the configured offline provider pipeline (sherpa-onnx Kokoro
    for EN, optional isolated piper-helper --stdio for FA) with bounded thread-safe LRU
    caching and strict timeout.
    """
    cleaned = clean_text_for_speech(text)
    if not cleaned:
        raise EmptyTTSTextError("No speakable text provided.")

    provider = get_active_provider()
    resolved_voice, engine = resolve_voice_and_engine(voice, cleaned, provider=provider)
    clamped_rate = clamp_rate(rate)
    rate_key = f"{clamped_rate:.2f}"
    digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    cache_key = (engine, resolved_voice, rate_key, digest)

    cached = _cache_get(cache_key)
    if cached is not None:
        cached_bytes, cached_media_type = cached
        return TTSSynthesisResult(
            audio_bytes=cached_bytes,
            media_type=cached_media_type,
            voice=resolved_voice,
            engine=engine,
        )

    timeout_seconds = max(1.0, float(settings.tts_timeout_seconds))

    async def _run_engine(target_engine: str, target_voice: str) -> tuple[bytes, str]:
        if target_engine == "kokoro":
            wav_bytes = await asyncio.to_thread(
                _synthesize_kokoro_sync, cleaned, target_voice, clamped_rate
            )
            return wav_bytes, "audio/wav"
        if target_engine == "piper":
            wav_bytes = await asyncio.to_thread(
                _synthesize_piper_sync, cleaned, target_voice, clamped_rate
            )
            return wav_bytes, "audio/wav"
        raise TTSSynthesisError(f"Unsupported TTS engine: {target_engine}")

    audio_bytes, media_type = await asyncio.wait_for(
        _run_engine(engine, resolved_voice),
        timeout=timeout_seconds,
    )

    _cache_set(cache_key, (audio_bytes, media_type))
    return TTSSynthesisResult(
        audio_bytes=audio_bytes,
        media_type=media_type,
        voice=resolved_voice,
        engine=engine,
    )
