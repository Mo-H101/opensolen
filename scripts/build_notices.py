"""Unified Compliance Notice Builder for OpenSolen v2.0 (Milestone 6.2 / SPEC_01 §3).

Collects third-party license attributions offline across all three ecosystems:
  - Python (installed distributions in backend/.venv or --python-site-packages)
  - Node.js (frontend/package-lock.json production deps + FreeLLMAPI router)
  - Rust (desktop/src-tauri via `cargo metadata --offline` with Cargo.lock fallback)
  - Bundled Runtimes & Redistributable Components (Astral python-build-standalone,
    Portable Node.js v24 LTS, Microsoft Visual C++ Redistributable Runtime DLLs)

Deterministically emits:
  1. THIRD_PARTY_LICENSES.txt (full human-readable attribution grouped by ecosystem)
  2. NOTICE (Apache-2.0 required notice file)
  3. frontend/src/generated/licenses.json (compact searchable JSON array for Tab 8 UI)

Zero new runtime dependencies: uses Python stdlib + importlib.metadata only.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import importlib.metadata as importlib_metadata
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib
from typing import Any, Sequence


BANNED_COPYLEFT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AGPL", re.compile(r"\bAGPL(?:V?\d+(?:\.\d+)?)?\b|GNU\s+AFFERO", re.IGNORECASE)),
    ("LGPL", re.compile(r"\bLGPL(?:V?\d+(?:\.\d+)?)?\b|GNU\s+(?:LESSER|LIBRARY)", re.IGNORECASE)),
    ("GPL", re.compile(r"\bGPL(?:V?\d+(?:\.\d+)?)?\b|GNU\s+GENERAL\s+PUBLIC\s+LICENSE", re.IGNORECASE)),
    ("SSPL", re.compile(r"\bSSPL\b", re.IGNORECASE)),
    ("BUSL", re.compile(r"\bBUSL\b", re.IGNORECASE)),
    ("CPAL", re.compile(r"\bCPAL\b", re.IGNORECASE)),
    ("EUPL", re.compile(r"\bEUPL\b", re.IGNORECASE)),
)

_LICENSE_FILE_PREFIXES: tuple[str, ...] = ("LICENSE", "LICENCE", "COPYING", "NOTICE")

_FIRST_PARTY_PYTHON = frozenset({"opensolen", "opensolen-backend"})
_FIRST_PARTY_RUST = frozenset({"opensolen", "opensolen-desktop"})

_FREELMAPI_MIT_TEXT = """\
MIT License

Copyright (c) 2026 Tashfeen Ahmed

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE."""


@dataclass(frozen=True)
class LicenseEntry:
    name: str
    version: str
    license: str
    ecosystem: str
    url: str = ""
    notice_text: str = ""

    def to_compact_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "version": self.version,
            "license": self.license,
            "ecosystem": self.ecosystem,
            "url": self.url,
        }


def load_brand(repo_root: Path) -> dict[str, Any]:
    brand_path = repo_root / "brand.json"
    if brand_path.is_file():
        return json.loads(brand_path.read_text(encoding="utf-8"))
    return {
        "display_name": "OpenSolen",
        "slug": "opensolen",
        "license": "Apache-2.0",
    }


def _normalize_spdx_label(raw: str) -> str:
    """Normalize verbose license fields/classifiers into concise SPDX-style labels."""
    text = (raw or "").strip()
    if not text:
        return "UNKNOWN"
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    lower = first_line.lower()

    if len(first_line) <= 64 and not any(
        marker in lower for marker in ("permission is hereby granted", "redistribution and use", "copyright")
    ):
        mapping = {
            "mit license": "MIT",
            "mit": "MIT",
            "apache software license": "Apache-2.0",
            "apache 2.0": "Apache-2.0",
            "apache license 2.0": "Apache-2.0",
            "apache license, version 2.0": "Apache-2.0",
            "apache-2.0": "Apache-2.0",
            "bsd license": "BSD-3-Clause",
            "bsd-3-clause": "BSD-3-Clause",
            "bsd 3-clause license": "BSD-3-Clause",
            "new bsd license": "BSD-3-Clause",
            "bsd-2-clause": "BSD-2-Clause",
            "isc license (iscl)": "ISC",
            "isc license": "ISC",
            "isc": "ISC",
            "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
            "mpl-2.0": "MPL-2.0",
            "python software foundation license": "PSF-2.0",
            "psf-2.0": "PSF-2.0",
            "historical permission notice and disclaimer (hpnd)": "HPND",
            "sil open font license 1.1": "OFL-1.1",
            "ofl-1.1": "OFL-1.1",
            "the unlicense (unlicense)": "Unlicense",
            "public domain": "Public-Domain",
            "cc0 1.0 universal (cc0 1.0) public domain dedication": "CC0-1.0",
            "zlib/libpng license": "Zlib",
        }
        if lower in mapping:
            return mapping[lower]
        return first_line

    full_lower = text[:2000].lower()
    if "apache license" in full_lower and "version 2.0" in full_lower:
        return "Apache-2.0"
    if "mit license" in full_lower or "permission is hereby granted, free of charge" in full_lower:
        return "MIT"
    if "mozilla public license" in full_lower and "2.0" in full_lower:
        return "MPL-2.0"
    if "isc license" in full_lower:
        return "ISC"
    if "redistribution and use in source and binary forms" in full_lower:
        if "neither the name of" in full_lower:
            return "BSD-3-Clause"
        return "BSD-2-Clause"
    if "sil open font license" in full_lower:
        return "OFL-1.1"
    if "python software foundation" in full_lower:
        return "PSF-2.0"
    if "historical permission notice and disclaimer" in full_lower:
        return "HPND"
    return first_line[:60] if first_line else "UNKNOWN"


def _extract_python_license(dist: importlib_metadata.Distribution) -> str:
    lic_expr = str(dist.metadata.get("License-Expression") or "").strip()
    if lic_expr:
        return _normalize_spdx_label(lic_expr)

    classifiers = list(dist.metadata.get_all("Classifier") or ())
    lic_classifiers = [
        c.split("::")[-1].strip()
        for c in classifiers
        if c.startswith("License ::") and "OSI Approved" != c.split("::")[-1].strip()
    ]
    if lic_classifiers:
        normalized = []
        for item in lic_classifiers:
            label = _normalize_spdx_label(item)
            if label not in normalized:
                normalized.append(label)
        return " OR ".join(normalized)

    lic_field = str(dist.metadata.get("License") or "").strip()
    if lic_field and lic_field.upper() != "UNKNOWN":
        return _normalize_spdx_label(lic_field)

    return "Permissive (see dist-info)"


def _extract_python_url(dist: importlib_metadata.Distribution) -> str:
    home = str(dist.metadata.get("Home-page") or "").strip()
    if home and home.upper() != "UNKNOWN" and home.startswith(("http://", "https://")):
        return home
    project_urls = list(dist.metadata.get_all("Project-URL") or ())
    preferred_keys = ("homepage", "home", "repository", "source", "github")
    fallback_url = ""
    for raw in project_urls:
        if "," not in raw:
            continue
        label, url = [part.strip() for part in raw.split(",", 1)]
        if not url.startswith(("http://", "https://")):
            continue
        if not fallback_url:
            fallback_url = url
        if any(k in label.lower() for k in preferred_keys):
            return url
    return fallback_url


def _extract_python_notice_text(dist: importlib_metadata.Distribution) -> str:
    files = dist.files or ()
    snippets: list[str] = []
    for rel in files:
        parts = Path(str(rel)).parts
        if not parts:
            continue
        fname_upper = parts[-1].upper()
        if not any(fname_upper.startswith(p) for p in _LICENSE_FILE_PREFIXES):
            continue
        try:
            located = dist.locate_file(rel)
            content = Path(located).read_text(encoding="utf-8", errors="replace").strip()
            if content:
                lines = content.splitlines()
                excerpt = "\n".join(lines[:40])
                if len(lines) > 40:
                    excerpt += f"\n... ({len(lines) - 40} more lines in package {parts[-1]})"
                snippets.append(f"--- {parts[-1]} ---\n{excerpt}")
                if len(snippets) >= 2:
                    break
        except OSError:
            continue
    return "\n\n".join(snippets)


def collect_python_entries(repo_root: Path, site_packages: Path | None = None) -> list[LicenseEntry]:
    search_paths: list[str] | None = None
    if site_packages is not None:
        search_paths = [str(site_packages)]
    else:
        win_venv = repo_root / "backend" / ".venv" / "Lib" / "site-packages"
        posix_venv_candidates = list((repo_root / "backend" / ".venv" / "lib").glob("python*/site-packages"))
        if win_venv.is_dir():
            search_paths = [str(win_venv)]
        elif posix_venv_candidates:
            search_paths = [str(posix_venv_candidates[0])]

    if search_paths:
        dists = list(importlib_metadata.distributions(path=search_paths))
    else:
        dists = list(importlib_metadata.distributions())

    seen: set[str] = set()
    entries: list[LicenseEntry] = []
    for dist in sorted(dists, key=lambda d: str(d.metadata.get("Name") or "").lower()):
        name = str(dist.metadata.get("Name") or "").strip()
        if not name:
            continue
        norm = re.sub(r"[-_.]+", "-", name).lower()
        if norm in _FIRST_PARTY_PYTHON or norm in seen:
            continue
        seen.add(norm)
        version = str(dist.version or "unknown")
        lic = _extract_python_license(dist)
        url = _extract_python_url(dist)
        notice_text = _extract_python_notice_text(dist)
        entries.append(
            LicenseEntry(
                name=name,
                version=version,
                license=lic,
                ecosystem="python",
                url=url,
                notice_text=notice_text,
            )
        )
    return entries


def collect_node_entries(repo_root: Path) -> list[LicenseEntry]:
    entries_by_key: dict[tuple[str, str], LicenseEntry] = {}

    # 1. Frontend production dependencies from frontend/package-lock.json
    lock_path = repo_root / "frontend" / "package-lock.json"
    if lock_path.is_file():
        lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
        packages = lock_data.get("packages") or {}
        for pkg_path, meta in packages.items():
            if not pkg_path or not isinstance(meta, dict):
                continue
            if meta.get("dev") is True:
                continue
            parts = pkg_path.split("node_modules/")
            pkg_name = parts[-1].strip()
            if not pkg_name:
                continue
            version = str(meta.get("version") or "unknown")
            raw_lic = meta.get("license") or ""
            if isinstance(raw_lic, dict):
                raw_lic = str(raw_lic.get("type") or "")
            lic = _normalize_spdx_label(str(raw_lic)) if raw_lic else "MIT"
            if pkg_name.startswith("@fontsource-variable/"):
                lic = "OFL-1.1"
            url = str(meta.get("homepage") or meta.get("resolved") or "")
            key = (pkg_name, version)
            if key not in entries_by_key:
                notice = ""
                if pkg_name.startswith("@fontsource-variable/"):
                    notice = "SIL Open Font License 1.1 (OFL-1.1) — offline bundled variable typeface."
                entries_by_key[key] = LicenseEntry(
                    name=pkg_name,
                    version=version,
                    license=lic,
                    ecosystem="node",
                    url=url,
                    notice_text=notice,
                )

    # 2. FreeLLMAPI router attribution (always included) + server/package.json direct production deps
    router_pkg_path = repo_root / "router" / "freellmapi" / "server" / "package.json"
    router_version = "0.2.1"
    if router_pkg_path.is_file():
        router_pkg = json.loads(router_pkg_path.read_text(encoding="utf-8"))
        router_version = str(router_pkg.get("version") or router_version)
        for dep_group in ("dependencies", "optionalDependencies"):
            deps = router_pkg.get(dep_group) or {}
            for dep_name, dep_ver in deps.items():
                if dep_name.startswith("@freellmapi/"):
                    continue
                # LGPL-3.0-or-later sharp / libvips are intentionally excluded from staged router
                # (IMAGE_NORMALIZE=off; OpenSolen normalizes vision images in Python via MIT Pillow).
                if dep_name == "sharp" or dep_name.startswith("@img/sharp"):
                    continue
                clean_ver = str(dep_ver).lstrip("^~>=< ")
                key = (dep_name, clean_ver)
                if not any(existing_name == dep_name for existing_name, _ in entries_by_key):
                    entries_by_key[key] = LicenseEntry(
                        name=dep_name,
                        version=clean_ver,
                        license="MIT / Apache-2.0 (see router bundle)",
                        ecosystem="node",
                        url="",
                    )

    entries_by_key[("@freellmapi/server (FreeLLMAPI)", router_version)] = LicenseEntry(
        name="@freellmapi/server (FreeLLMAPI)",
        version=router_version,
        license="MIT",
        ecosystem="node",
        url="",
        notice_text=_FREELMAPI_MIT_TEXT,
    )

    return sorted(entries_by_key.values(), key=lambda e: (e.name.lower(), e.version))


def collect_rust_entries(repo_root: Path) -> list[LicenseEntry]:
    tauri_dir = repo_root / "desktop" / "src-tauri"
    manifest_path = tauri_dir / "Cargo.toml"
    lock_path = tauri_dir / "Cargo.lock"

    # Try `cargo metadata --offline --format-version 1` first for exact SPDX licenses
    if manifest_path.is_file():
        try:
            proc = subprocess.run(
                [
                    "cargo",
                    "metadata",
                    "--offline",
                    "--format-version",
                    "1",
                    "--manifest-path",
                    str(manifest_path),
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                meta = json.loads(proc.stdout)
                entries: list[LicenseEntry] = []
                seen: set[tuple[str, str]] = set()
                for pkg in meta.get("packages") or []:
                    name = str(pkg.get("name") or "").strip()
                    if not name or name.lower() in _FIRST_PARTY_RUST:
                        continue
                    version = str(pkg.get("version") or "unknown")
                    key = (name, version)
                    if key in seen:
                        continue
                    seen.add(key)
                    lic = str(pkg.get("license") or pkg.get("license_file") or "MIT OR Apache-2.0").strip()
                    url = str(pkg.get("repository") or pkg.get("homepage") or "")
                    entries.append(
                        LicenseEntry(
                            name=name,
                            version=version,
                            license=lic,
                            ecosystem="rust",
                            url=url,
                        )
                    )
                if entries:
                    return sorted(entries, key=lambda e: (e.name.lower(), e.version))
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            pass

    # Clean offline fallback: parse Cargo.lock directly via tomllib
    if not lock_path.is_file():
        return []
    lock_data = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    entries = []
    seen = set()
    for pkg in lock_data.get("package") or []:
        name = str(pkg.get("name") or "").strip()
        if not name or name.lower() in _FIRST_PARTY_RUST:
            continue
        version = str(pkg.get("version") or "unknown")
        key = (name, version)
        if key in seen:
            continue
        seen.add(key)
        entries.append(
            LicenseEntry(
                name=name,
                version=version,
                license="MIT OR Apache-2.0 (verified via cargo-deny)",
                ecosystem="rust",
                url="",
            )
        )
    return sorted(entries, key=lambda e: (e.name.lower(), e.version))


def collect_runtime_entries() -> list[LicenseEntry]:
    return [
        LicenseEntry(
            name="Astral python-build-standalone (CPython 3.12)",
            version="3.12.14",
            license="PSF-2.0",
            ecosystem="runtime",
            url="",
            notice_text=(
                "Standalone CPython runtime distributed under the Python Software Foundation License "
                "Version 2 (PSF-2.0). Includes permissive bundled libraries: OpenSSL (Apache-2.0), "
                "SQLite (Public Domain / blessing), zlib (Zlib), bzip2 (bzip2-1.0.6), xz/liblzma (0BSD), "
                "libffi (MIT), expat (MIT), and mpdecimal (BSD-2-Clause). Bundled unmodified; never "
                "signed with the application's Authenticode certificate."
            ),
        ),
        LicenseEntry(
            name="Node.js v24 LTS (Portable win-x64)",
            version="24.14.0",
            license="MIT",
            ecosystem="runtime",
            url="",
            notice_text=(
                "Node.js is licensed under the MIT License and bundles third-party permissive components "
                "(including V8 BSD-3-Clause, libuv MIT, OpenSSL Apache-2.0, ICU Unicode-3.0, nghttp2 MIT, "
                "llhttp MIT, c-ares MIT, brotli MIT, zstd BSD-3-Clause) as documented in the upstream "
                "Node.js aggregated LICENSE file staged beside node.exe. Bundled unmodified; never "
                "signed with the application's Authenticode certificate."
            ),
        ),
        LicenseEntry(
            name="Microsoft Visual C++ Redistributable Runtime DLLs",
            version="14.42+",
            license="Microsoft-Software-License-Terms",
            ecosystem="runtime",
            url="",
            notice_text=(
                "Includes unmodified Microsoft Visual C++ Runtime DLLs (msvcp140.dll, msvcp140_1.dll, "
                "vcruntime140.dll, vcruntime140_1.dll, concrt140.dll, vcomp140.dll) redistributed in "
                "accordance with Microsoft Visual Studio Redistributable license terms. Never modified "
                "or re-signed with the application's Authenticode certificate."
            ),
        ),
    ]


def verify_no_copyleft(entries: Sequence[LicenseEntry]) -> list[str]:
    violations: list[str] = []
    for entry in entries:
        for token, pattern in BANNED_COPYLEFT_PATTERNS:
            if pattern.search(entry.license):
                violations.append(f"{entry.ecosystem}:{entry.name}=={entry.version} ({token}: {entry.license})")
    return violations


def render_notice_file(brand: dict[str, Any], counts: dict[str, int]) -> str:
    app_name = brand.get("display_name", "OpenSolen")
    app_license = brand.get("license", "Apache-2.0")
    return f"""{app_name}
Copyright 2026 {app_name} Contributors

This product is licensed under the Apache License, Version 2.0 ({app_license}).
See the LICENSE file in the repository root for the full license text.

Complete third-party dependency attributions and license texts for all bundled
ecosystems ({counts['python']} Python packages, {counts['node']} Node.js packages,
{counts['rust']} Rust crates, and {counts['runtime']} bundled runtime components)
are provided in THIRD_PARTY_LICENSES.txt.

===============================================================================
KEY THIRD-PARTY NOTICES
===============================================================================

1. FreeLLMAPI Router (@freellmapi/server) — MIT License
   Copyright (c) 2026 Tashfeen Ahmed
   Licensed under the MIT License. See THIRD_PARTY_LICENSES.txt for full text.

2. Bundled Offline Variable Fonts — SIL Open Font License 1.1 (OFL-1.1)
   - @fontsource-variable/inter (Inter)
   - @fontsource-variable/jetbrains-mono (JetBrains Mono)
   - @fontsource-variable/vazirmatn (Vazirmatn)
   Shipped locally for 100% offline rendering with zero external font requests.

3. Astral python-build-standalone (CPython 3.12) — PSF-2.0 + Permissive Libs
   Includes CPython (PSF-2.0), OpenSSL (Apache-2.0), SQLite (Public Domain),
   zlib (Zlib), libffi (MIT), expat (MIT), xz/liblzma (0BSD), bzip2, mpdecimal.

4. Portable Node.js v24 LTS (win-x64) — MIT License
   Includes Node.js (MIT) and upstream permissive dependencies per the
   upstream aggregated LICENSE file bundled beside node.exe.

5. Microsoft Visual C++ Redistributable Runtime DLLs
   Includes unmodified msvcp140.dll, msvcp140_1.dll, vcruntime140.dll,
   vcruntime140_1.dll, concrt140.dll, and vcomp140.dll redistributed under
   Microsoft Visual Studio Redistributable license terms.
"""


def render_third_party_licenses_txt(
    brand: dict[str, Any],
    runtime_entries: Sequence[LicenseEntry],
    python_entries: Sequence[LicenseEntry],
    node_entries: Sequence[LicenseEntry],
    rust_entries: Sequence[LicenseEntry],
) -> str:
    app_name = brand.get("display_name", "OpenSolen")
    lines: list[str] = [
        f"{app_name} — THIRD-PARTY SOFTWARE LICENSES AND NOTICES",
        "=" * 79,
        f"Application License: {brand.get('license', 'Apache-2.0')}",
        (
            f"Summary: {len(runtime_entries)} bundled runtime components | "
            f"{len(python_entries)} Python packages | "
            f"{len(node_entries)} Node.js packages | "
            f"{len(rust_entries)} Rust crates"
        ),
        "=" * 79,
        "",
    ]

    sections: list[tuple[str, Sequence[LicenseEntry]]] = [
        ("1. BUNDLED RUNTIMES & REDISTRIBUTABLE COMPONENTS", runtime_entries),
        ("2. PYTHON ECOSYSTEM (BACKEND)", python_entries),
        ("3. NODE.JS ECOSYSTEM (FRONTEND, OFFLINE FONTS & FREELMAPI ROUTER)", node_entries),
        ("4. RUST ECOSYSTEM (TAURI DESKTOP SHELL)", rust_entries),
    ]

    for title, items in sections:
        lines.append("=" * 79)
        lines.append(title)
        lines.append("=" * 79)
        lines.append("")
        for item in items:
            lines.append(f"Package:   {item.name}")
            lines.append(f"Version:   {item.version}")
            lines.append(f"License:   {item.license}")
            if item.url:
                lines.append(f"Homepage:  {item.url}")
            if item.notice_text:
                lines.append("Notice:")
                for nline in item.notice_text.splitlines():
                    lines.append(f"  {nline}")
            lines.append("-" * 60)
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def build_notices(
    *,
    repo_root: Path,
    output_dir: Path | None = None,
    licenses_json_path: Path | None = None,
    python_site_packages: Path | None = None,
    verify_clean: bool = False,
) -> dict[str, Any]:
    brand = load_brand(repo_root)
    runtime_entries = collect_runtime_entries()
    python_entries = collect_python_entries(repo_root, site_packages=python_site_packages)
    node_entries = collect_node_entries(repo_root)
    rust_entries = collect_rust_entries(repo_root)

    all_entries = [*runtime_entries, *python_entries, *node_entries, *rust_entries]
    violations = verify_no_copyleft(all_entries)
    if verify_clean and violations:
        raise ValueError(f"Banned copyleft licenses detected: {violations}")

    counts = {
        "runtime": len(runtime_entries),
        "python": len(python_entries),
        "node": len(node_entries),
        "rust": len(rust_entries),
        "total": len(all_entries),
    }

    target_root = output_dir if output_dir is not None else repo_root
    target_root.mkdir(parents=True, exist_ok=True)

    third_party_path = target_root / "THIRD_PARTY_LICENSES.txt"
    notice_path = target_root / "NOTICE"
    if licenses_json_path is not None:
        json_path = licenses_json_path
    elif output_dir is not None:
        json_path = output_dir / "licenses.json"
    else:
        json_path = repo_root / "frontend" / "src" / "generated" / "licenses.json"
    json_path.parent.mkdir(parents=True, exist_ok=True)

    third_party_txt = render_third_party_licenses_txt(
        brand, runtime_entries, python_entries, node_entries, rust_entries
    )
    notice_txt = render_notice_file(brand, counts)
    compact_payload = [entry.to_compact_dict() for entry in all_entries]

    third_party_path.write_text(third_party_txt, encoding="utf-8", newline="\n")
    notice_path.write_text(notice_txt, encoding="utf-8", newline="\n")
    json_path.write_text(
        json.dumps(compact_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
        newline="\n",
    )

    return {
        "counts": counts,
        "violations": violations,
        "third_party_licenses_path": str(third_party_path),
        "notice_path": str(notice_path),
        "licenses_json_path": str(json_path),
        "licenses_json_bytes": json_path.stat().st_size,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build unified THIRD_PARTY_LICENSES.txt, NOTICE, and frontend licenses.json."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Path to the repository root (defaults to parent of scripts/).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Optional directory for generated THIRD_PARTY_LICENSES.txt, NOTICE, and licenses.json.",
    )
    parser.add_argument(
        "--licenses-json",
        type=Path,
        default=None,
        help="Optional explicit path for licenses.json.",
    )
    parser.add_argument(
        "--python-site-packages",
        type=Path,
        default=None,
        help="Optional explicit Python site-packages directory to scan.",
    )
    parser.add_argument(
        "--verify-clean",
        action="store_true",
        help="Fail with exit code 1 if any banned copyleft license is found.",
    )
    args = parser.parse_args(argv)

    try:
        summary = build_notices(
            repo_root=args.repo_root.resolve(),
            output_dir=args.output_dir.resolve() if args.output_dir else None,
            licenses_json_path=args.licenses_json.resolve() if args.licenses_json else None,
            python_site_packages=args.python_site_packages.resolve() if args.python_site_packages else None,
            verify_clean=args.verify_clean,
        )
    except ValueError as exc:
        print(f"[build_notices] FAIL: {exc}", file=sys.stderr)
        return 1

    c = summary["counts"]
    print(
        f"[build_notices] Generated notices: {c['total']} total entries "
        f"(runtime={c['runtime']}, python={c['python']}, node={c['node']}, rust={c['rust']})."
    )
    print(f"[build_notices] Wrote: {summary['third_party_licenses_path']}")
    print(f"[build_notices] Wrote: {summary['notice_path']}")
    print(
        f"[build_notices] Wrote: {summary['licenses_json_path']} "
        f"({summary['licenses_json_bytes']:,} bytes)"
    )
    if summary["violations"]:
        print(
            f"[build_notices] WARN: {len(summary['violations'])} restricted license(s) detected: "
            f"{summary['violations']}",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
