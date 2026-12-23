"""
Windows package-private DLL directory registration for OpenSolen FastAPI backend (M6.1 / SPEC_05).

On clean Windows machines without a global Visual C++ Redistributable installed,
embedded Python (`python-build-standalone`) ships unmodified MSVC CRT DLLs
(`msvcp140.dll >= 14.42`, `vcruntime140.dll`) beside `python.exe`, and native
wheels (`onnxruntime`, `sherpa_onnx`, `pypdfium2_raw`) ship package-private DLLs.

Registering these directories via `os.add_dll_directory()` at earliest startup
(and keeping the returned handle objects alive for the process lifetime) prevents
Win32 Error 1114 (`DLL initialization routine failed`) when importing `onnxruntime`
and other native extensions.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import site
import sys
from typing import Any, Callable, Iterable, Sequence

logger = logging.getLogger("opensolen.dll_paths")

# Relative subdirectories inside site-packages that contain native runtime DLLs.
PACKAGE_PRIVATE_DLL_SUBDIRS: tuple[Path, ...] = (
    Path("onnxruntime") / "capi",
    Path("sherpa_onnx") / "lib",
    Path("pypdfium2_raw"),
)

# Keep returned Windows directory handles alive for the entire process lifetime.
# Closing or garbage-collecting a handle removes the directory from the DLL search order.
_DLL_DIR_HANDLES: list[Any] = []
_REGISTERED_DIRS: set[str] = set()


def _default_site_package_roots() -> list[Path]:
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(candidate: Path) -> None:
        key = os.path.normcase(str(candidate))
        if key not in seen:
            seen.add(key)
            roots.append(candidate)

    try:
        for sp in site.getsitepackages():
            _add(Path(sp))
    except Exception:
        pass

    for entry in sys.path:
        if not entry:
            continue
        p = Path(entry)
        if p.name.lower() == "site-packages":
            _add(p)

    exe_dir = Path(sys.executable).resolve().parent
    _add(exe_dir / "Lib" / "site-packages")
    return roots


def discover_windows_dll_directories(
    *,
    python_root: Path | None = None,
    site_package_roots: Iterable[Path] | None = None,
    extra_dirs: Iterable[Path] | None = None,
) -> list[Path]:
    """Return existing candidate DLL directories in priority order (deduplicated)."""
    candidates: list[Path] = []

    py_root = python_root if python_root is not None else Path(sys.executable).resolve().parent
    candidates.append(py_root)

    sp_roots = (
        list(site_package_roots)
        if site_package_roots is not None
        else _default_site_package_roots()
    )
    for sp_root in sp_roots:
        for rel in PACKAGE_PRIVATE_DLL_SUBDIRS:
            candidates.append(sp_root / rel)

    if extra_dirs is not None:
        candidates.extend(extra_dirs)

    existing: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        try:
            if not path.is_dir():
                continue
            resolved = path.resolve()
        except OSError:
            continue
        key = os.path.normcase(str(resolved))
        if key not in seen:
            seen.add(key)
            existing.append(resolved)
    return existing


def register_windows_dll_directories(
    *,
    python_root: Path | None = None,
    site_package_roots: Iterable[Path] | None = None,
    extra_dirs: Iterable[Path] | None = None,
    platform: str | None = None,
    add_dll_directory_fn: Callable[[str], Any] | None = None,
    handles_sink: list[Any] | None = None,
    registered_sink: set[str] | None = None,
) -> list[Path]:
    """Register existing Windows DLL search directories and keep handles alive.

    Safe no-op on non-Windows platforms or when optional package directories are absent.
    Returns the list of newly registered directory paths.
    """
    active_platform = (platform or sys.platform).lower()
    if active_platform != "win32":
        return []

    adder = add_dll_directory_fn if add_dll_directory_fn is not None else getattr(os, "add_dll_directory", None)
    if adder is None:
        return []

    sink_handles = _DLL_DIR_HANDLES if handles_sink is None else handles_sink
    sink_registered = _REGISTERED_DIRS if registered_sink is None else registered_sink

    newly_registered: list[Path] = []
    for directory in discover_windows_dll_directories(
        python_root=python_root,
        site_package_roots=site_package_roots,
        extra_dirs=extra_dirs,
    ):
        key = os.path.normcase(str(directory))
        if key in sink_registered:
            continue
        try:
            handle = adder(str(directory))
            sink_handles.append(handle)
            sink_registered.add(key)
            newly_registered.append(directory)
        except OSError as exc:
            logger.debug("Skipping DLL directory registration for %s: %s", directory, exc)

    return newly_registered


def get_registered_dll_directories() -> Sequence[str]:
    """Return a snapshot of currently registered DLL directory keys."""
    return tuple(sorted(_REGISTERED_DIRS))
