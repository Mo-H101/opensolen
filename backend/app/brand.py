"""Single-source brand configuration loader backed by repository-root brand.json."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import sys
from typing import Iterable


@dataclass(frozen=True)
class BrandConfig:
    display_name: str
    slug: str
    env_prefix: str
    ipc_header: str
    health_proof_header: str
    bundle_id: str
    app_data_dir_name: str
    workspace_dir_name: str
    default_palette: str
    alternate_palette: str
    license: str
    version: str = "2.0.0"
    executable: str = "OpenSolen.exe"


_REQUIRED_FIELDS: tuple[str, ...] = (
    "display_name",
    "slug",
    "env_prefix",
    "ipc_header",
    "health_proof_header",
    "bundle_id",
    "app_data_dir_name",
    "workspace_dir_name",
    "default_palette",
    "alternate_palette",
    "license",
)


def _candidate_brand_paths() -> Iterable[Path]:
    here = Path(__file__).resolve()
    # Standard source-repo layout: <repo_root>/backend/app/brand.py -> <repo_root>/brand.json
    if len(here.parents) >= 3:
        yield here.parents[2] / "brand.json"
    # Packaged backend layout where brand.json sits beside app/ or backend root
    if len(here.parents) >= 2:
        yield here.parents[1] / "brand.json"
    yield here.parent / "brand.json"
    # Frozen / bundled executable layouts (PyInstaller / embedded runtime)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        yield Path(meipass) / "brand.json"
    exe_dir = Path(sys.executable).resolve().parent
    yield exe_dir / "brand.json"
    yield exe_dir.parent / "brand.json"
    # Working directory fallback
    yield Path.cwd() / "brand.json"


def resolve_brand_json_path(explicit_path: Path | None = None) -> Path:
    if explicit_path is not None:
        resolved = explicit_path.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"brand.json not found at {resolved}")
        return resolved

    seen: set[Path] = set()
    for candidate in _candidate_brand_paths():
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_file():
            return resolved

    raise FileNotFoundError("Could not locate brand.json in repository root or packaged runtime paths.")


def load_brand(path: Path | None = None) -> BrandConfig:
    brand_path = resolve_brand_json_path(path)
    raw = json.loads(brand_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid brand.json at {brand_path}: expected a JSON object.")

    missing = [field for field in _REQUIRED_FIELDS if not isinstance(raw.get(field), str) or not raw[field].strip()]
    if missing:
        raise ValueError(f"Invalid brand.json at {brand_path}: missing or empty string fields: {', '.join(missing)}")

    kwargs = {field: raw[field] for field in _REQUIRED_FIELDS}
    if isinstance(raw.get("version"), str) and raw["version"].strip():
        kwargs["version"] = raw["version"].strip()
    if isinstance(raw.get("executable"), str) and raw["executable"].strip():
        kwargs["executable"] = raw["executable"].strip()
    else:
        kwargs["executable"] = f"{kwargs['display_name']}.exe"
    return BrandConfig(**kwargs)


@lru_cache(maxsize=1)
def get_brand() -> BrandConfig:
    return load_brand()
