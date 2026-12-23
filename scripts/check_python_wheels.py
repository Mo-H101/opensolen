"""Automated Python wheel license & copyleft gate for OpenSolen v2.0 (Apache-2.0).

Inspects `importlib.metadata.distributions()` in the active Python environment and:
  1. Flags any package whose license metadata matches copyleft/restricted tokens
     (GPL, AGPL, LGPL, SSPL, BUSL, CPAL, EUPL) OR whose normalized name is in the
     banned list.
  2. Reports `.dist-info` packages missing license files (`LICENSE*`, `COPYING*`,
     `NOTICE*`), failing when `--strict-license-files` is passed (for M6 staging).
  3. Supports optional `--allowlist <path>` for temporary retirement tracking;
     runs with zero allowlist in CI so any copyleft/banned package fails
     immediately with exit code 1.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import importlib.metadata as importlib_metadata
import json
from pathlib import Path
import re
import sys
from typing import Iterable, Sequence


BANNED_PACKAGES: frozenset[str] = frozenset(
    {
        "pymupdf",
        "pymupdf-layout",
        "pymupdf4llm",
        "fitz",
        "basic-memory",
        "piper-tts",
        "phonemizer",
        "phonemizer-fork",
        "espeakng-loader",
        "edge-tts",
        "fpdf2",
        "python-bidi",
        "num2words",
        "misaki",
    }
)

RESTRICTED_LICENSE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AGPL", re.compile(r"\bAGPL(?:V?\d+(?:\.\d+)?)?\b|GNU\s+AFFERO\s+G(?:ENERAL\s+PUBLIC\s+LICENSE|PL)", re.IGNORECASE)),
    ("LGPL", re.compile(r"\bLGPL(?:V?\d+(?:\.\d+)?)?\b|GNU\s+(?:LESSER|LIBRARY)\s+GENERAL\s+PUBLIC\s+LICENSE", re.IGNORECASE)),
    ("GPL", re.compile(r"\bGPL(?:V?\d+(?:\.\d+)?)?\b|GNU\s+GENERAL\s+PUBLIC\s+LICENSE", re.IGNORECASE)),
    ("SSPL", re.compile(r"\bSSPL\b|SERVER\s+SIDE\s+PUBLIC\s+LICENSE", re.IGNORECASE)),
    ("BUSL", re.compile(r"\bBUSL\b|BUSINESS\s+SOURCE\s+LICENSE", re.IGNORECASE)),
    ("CPAL", re.compile(r"\bCPAL\b|COMMON\s+PUBLIC\s+ATTRIBUTION\s+LICENSE", re.IGNORECASE)),
    ("EUPL", re.compile(r"\bEUPL\b|EUROPEAN\s+UNION\s+PUBLIC\s+LICENCE", re.IGNORECASE)),
)

_LICENSE_FILE_PREFIXES: tuple[str, ...] = ("LICENSE", "LICENCE", "COPYING", "NOTICE")


@dataclass(frozen=True)
class PackageFinding:
    name: str
    normalized_name: str
    version: str
    reasons: tuple[str, ...]
    license_summary: str
    target_milestone: str | None = None


@dataclass(frozen=True)
class AuditReport:
    total_distributions: int
    violations: tuple[PackageFinding, ...]
    allowlisted: tuple[PackageFinding, ...]
    missing_license_files: tuple[str, ...]


def normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _extract_license_header(raw_license: str) -> str:
    """Return the package's primary license header lines (avoiding deep third-party notices)."""
    non_empty = [line.strip() for line in raw_license.splitlines() if line.strip()]
    if len(non_empty) <= 12:
        return "\n".join(non_empty)
    return "\n".join(non_empty[:12])


def detect_copyleft_tokens(
    *,
    license_field: str = "",
    license_expression: str = "",
    classifiers: Sequence[str] = (),
) -> tuple[str, ...]:
    """Detect restricted/copyleft license tokens from structured metadata and header text."""
    license_classifiers = [c for c in classifiers if "license" in c.lower()]
    header_text = _extract_license_header(license_field)
    haystack = "\n".join(part for part in (license_expression, *license_classifiers, header_text) if part)

    matched: list[str] = []
    for token, pattern in RESTRICTED_LICENSE_PATTERNS:
        if pattern.search(haystack):
            matched.append(token)
    return tuple(matched)


def has_license_file(dist: importlib_metadata.Distribution) -> bool:
    files = dist.files or ()
    for rel_path in files:
        parts = Path(str(rel_path)).parts
        if not parts:
            continue
        filename_upper = parts[-1].upper()
        if any(filename_upper.startswith(prefix) for prefix in _LICENSE_FILE_PREFIXES):
            return True
    return False


def load_allowlist(path: Path) -> dict[str, str]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    entries = raw.get("packages", []) if isinstance(raw, dict) else raw
    result: dict[str, str] = {}
    for item in entries:
        if isinstance(item, str):
            result[normalize_name(item)] = "M1"
        elif isinstance(item, dict) and item.get("name"):
            result[normalize_name(str(item["name"]))] = str(item.get("target_milestone") or "M1")
    return result


def audit_distributions(
    distributions: Iterable[importlib_metadata.Distribution] | None = None,
    *,
    allowlist: dict[str, str] | None = None,
) -> AuditReport:
    dists = list(importlib_metadata.distributions() if distributions is None else distributions)
    allowed = allowlist or {}

    violations: list[PackageFinding] = []
    allowlisted: list[PackageFinding] = []
    missing_license_files: list[str] = []

    seen: set[str] = set()
    for dist in sorted(dists, key=lambda d: normalize_name(str(d.metadata.get("Name") or ""))):
        raw_name = str(dist.metadata.get("Name") or "").strip()
        if not raw_name:
            continue
        norm = normalize_name(raw_name)
        if norm in seen:
            continue
        seen.add(norm)

        version = str(dist.version or "unknown")
        lic_field = str(dist.metadata.get("License") or "")
        lic_expr = str(dist.metadata.get("License-Expression") or "")
        classifiers = list(dist.metadata.get_all("Classifier") or ())

        if not has_license_file(dist):
            missing_license_files.append(f"{raw_name}=={version}")

        tokens = detect_copyleft_tokens(
            license_field=lic_field,
            license_expression=lic_expr,
            classifiers=classifiers,
        )
        reasons: list[str] = []
        if norm in BANNED_PACKAGES:
            reasons.append("banned-package")
        if tokens:
            reasons.append(f"restricted-license:{','.join(tokens)}")

        if reasons:
            summary = lic_expr or next((c.split("::")[-1].strip() for c in classifiers if "License ::" in c), "") or _extract_license_header(lic_field).splitlines()[0][:80] if (lic_expr or classifiers or lic_field.strip()) else "unspecified"
            if norm in allowed:
                allowlisted.append(
                    PackageFinding(
                        name=raw_name,
                        normalized_name=norm,
                        version=version,
                        reasons=tuple(reasons),
                        license_summary=summary,
                        target_milestone=allowed[norm],
                    )
                )
            else:
                violations.append(
                    PackageFinding(
                        name=raw_name,
                        normalized_name=norm,
                        version=version,
                        reasons=tuple(reasons),
                        license_summary=summary,
                    )
                )

    return AuditReport(
        total_distributions=len(seen),
        violations=tuple(violations),
        allowlisted=tuple(allowlisted),
        missing_license_files=tuple(missing_license_files),
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit installed Python wheels for copyleft/banned packages and license files."
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=None,
        help="Path to JSON allowlist of known M1 retirement packages.",
    )
    parser.add_argument(
        "--strict-license-files",
        action="store_true",
        help="Fail with exit code 1 if any distribution is missing LICENSE*/COPYING*/NOTICE* files.",
    )
    args = parser.parse_args(argv)

    allowlist: dict[str, str] = {}
    if args.allowlist is not None:
        if not args.allowlist.is_file():
            print(f"[ERROR] Allowlist file not found: {args.allowlist}", file=sys.stderr)
            return 2
        allowlist = load_allowlist(args.allowlist)

    report = audit_distributions(allowlist=allowlist)
    print(f"[license-gate] Audited {report.total_distributions} installed Python distributions.")

    if report.allowlisted:
        print(
            f"[license-gate] WARNING: {len(report.allowlisted)} allowlisted v1.9 copyleft package(s) "
            "remaining for M1.2/M1.3 retirement:"
        )
        for item in report.allowlisted:
            print(
                f"  - {item.name}=={item.version} "
                f"[target={item.target_milestone}] ({'; '.join(item.reasons)}; license={item.license_summary})"
            )

    if report.missing_license_files:
        level = "ERROR" if args.strict_license_files else "INFO"
        print(
            f"[license-gate] {level}: {len(report.missing_license_files)} distribution(s) missing "
            "LICENSE*/COPYING*/NOTICE* files in .dist-info:"
        )
        for pkg in report.missing_license_files:
            print(f"  - {pkg}")

    if report.violations:
        print(
            f"[license-gate] FAIL: {len(report.violations)} unapproved copyleft/banned package(s) detected:",
            file=sys.stderr,
        )
        for item in report.violations:
            print(
                f"  - {item.name}=={item.version} ({'; '.join(item.reasons)}; license={item.license_summary})",
                file=sys.stderr,
            )
        return 1

    if args.strict_license_files and report.missing_license_files:
        print(
            "[license-gate] FAIL: --strict-license-files enabled and missing license files were found.",
            file=sys.stderr,
        )
        return 1

    print("[license-gate] PASS: Zero unapproved copyleft or banned Python packages found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
