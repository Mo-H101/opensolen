"""Hard release-blocking smoke gate for staged Windows Python runtime (M6.1 / SPEC_05 §1).

Invoked by `scripts/stage-windows-runtimes.ps1` using the staged embedded interpreter:
    staged/runtime/python/python.exe -I -s -E scripts/verify-staged-runtime.py

Checks enforced:
  1. SQLite version >= 3.53.2 (strict default; `--allow-dev-sqlite` relaxes ONLY for local dev `.venv` unit tests).
  2. `ENABLE_FTS5` present in `PRAGMA compile_options`.
  3. `SQLITE_DBCONFIG_DEFENSIVE` supported and activatable on SQLite connections.
  4. Native extension imports succeed: `onnxruntime`, `chromadb`, `sherpa_onnx`,
     `cryptography`, `argon2`, `pypdfium2`.
  5. `scripts/check_python_wheels.py` passes with 0 copyleft/banned violations.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Sequence

MIN_SQLITE_VERSION: tuple[int, int, int] = (3, 53, 2)
REQUIRED_NATIVE_MODULES: tuple[str, ...] = (
    "onnxruntime",
    "chromadb",
    "sherpa_onnx",
    "cryptography",
    "argon2",
    "pypdfium2",
)


def _check_sqlite(*, allow_dev_sqlite: bool) -> dict[str, Any]:
    version_info = tuple(int(x) for x in sqlite3.sqlite_version_info[:3])
    version_str = sqlite3.sqlite_version
    version_ok = version_info >= MIN_SQLITE_VERSION

    conn = sqlite3.connect(":memory:")
    try:
        compile_options = {
            str(row[0]).strip().upper()
            for row in conn.execute("PRAGMA compile_options").fetchall()
            if row and row[0]
        }
        fts5_ok = "ENABLE_FTS5" in compile_options

        defensive_flag = getattr(sqlite3, "SQLITE_DBCONFIG_DEFENSIVE", None)
        defensive_ok = False
        if defensive_flag is not None and hasattr(conn, "setconfig"):
            try:
                conn.setconfig(defensive_flag, True)
                defensive_ok = True
            except Exception:
                defensive_ok = False
    finally:
        conn.close()

    errors: list[str] = []
    if not version_ok and not allow_dev_sqlite:
        min_str = ".".join(str(x) for x in MIN_SQLITE_VERSION)
        errors.append(
            f"SQLite version {version_str} is below required minimum {min_str} "
            "(pass --allow-dev-sqlite only for local dev .venv testing)."
        )
    if not fts5_ok:
        errors.append("SQLite PRAGMA compile_options is missing ENABLE_FTS5.")
    if not defensive_ok:
        errors.append("SQLite SQLITE_DBCONFIG_DEFENSIVE is unavailable or failed to activate.")

    return {
        "sqlite_version": version_str,
        "version_meets_release_floor": version_ok,
        "allow_dev_sqlite": allow_dev_sqlite,
        "fts5_enabled": fts5_ok,
        "defensive_config_supported": defensive_ok,
        "passed": len(errors) == 0,
        "errors": errors,
    }


def _check_native_imports(modules: Sequence[str] = REQUIRED_NATIVE_MODULES) -> dict[str, Any]:
    import os
    import tempfile

    imported: list[str] = []
    failed: dict[str, str] = {}
    orig_cwd = os.getcwd()
    # Run native extension imports from a clean temp working directory so
    # pydantic-settings consumers (e.g. chromadb) never attempt to read a
    # repo-local `.env` file in the caller's cwd.
    with tempfile.TemporaryDirectory(prefix="opensolen-runtime-smoke-") as tmp_dir:
        os.chdir(tmp_dir)
        try:
            for mod_name in modules:
                try:
                    importlib.import_module(mod_name)
                    imported.append(mod_name)
                except Exception as exc:
                    failed[mod_name] = f"{type(exc).__name__}: {exc}"
        finally:
            os.chdir(orig_cwd)
    return {
        "imported": imported,
        "failed": failed,
        "passed": len(failed) == 0,
    }


def _check_python_wheels(check_script_path: Path) -> dict[str, Any]:
    if not check_script_path.is_file():
        return {
            "passed": False,
            "error": f"Wheel audit script not found: {check_script_path}",
            "violations": [],
        }

    spec = importlib.util.spec_from_file_location("_opensolen_check_python_wheels", check_script_path)
    if spec is None or spec.loader is None:
        return {
            "passed": False,
            "error": f"Unable to load wheel audit script: {check_script_path}",
            "violations": [],
        }

    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        report = module.audit_distributions(allowlist={})
    finally:
        sys.modules.pop(spec.name, None)

    violation_summaries = [
        f"{v.name}=={v.version} ({'; '.join(v.reasons)})"
        for v in report.violations
    ]
    return {
        "passed": len(violation_summaries) == 0,
        "total_distributions": report.total_distributions,
        "violations": violation_summaries,
        "missing_license_files_count": len(report.missing_license_files),
    }


def run_verification(
    *,
    allow_dev_sqlite: bool = False,
    check_wheels_script: Path | None = None,
) -> dict[str, Any]:
    script_path = (
        check_wheels_script
        if check_wheels_script is not None
        else Path(__file__).resolve().parent / "check_python_wheels.py"
    )
    sqlite_res = _check_sqlite(allow_dev_sqlite=allow_dev_sqlite)
    imports_res = _check_native_imports()
    wheels_res = _check_python_wheels(script_path)

    passed = bool(sqlite_res["passed"] and imports_res["passed"] and wheels_res["passed"])
    return {
        "passed": passed,
        "python_version": ".".join(str(x) for x in sys.version_info[:3]),
        "executable": sys.executable,
        "sqlite": sqlite_res,
        "native_imports": imports_res,
        "wheel_license_gate": wheels_res,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify staged Windows Python runtime (SQLite, FTS5, defensive config, native extensions, wheel licenses)."
    )
    parser.add_argument(
        "--allow-dev-sqlite",
        action="store_true",
        help="Allow SQLite < 3.53.2 ONLY for local dev .venv unit testing (disabled in staging/CI).",
    )
    parser.add_argument(
        "--check-wheels-script",
        type=Path,
        default=None,
        help="Optional explicit path to scripts/check_python_wheels.py.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="emit_json",
        help="Emit machine-readable JSON verification report.",
    )
    args = parser.parse_args(argv)

    result = run_verification(
        allow_dev_sqlite=args.allow_dev_sqlite,
        check_wheels_script=args.check_wheels_script,
    )

    if args.emit_json:
        print(json.dumps(result, indent=2))
    else:
        sq = result["sqlite"]
        ni = result["native_imports"]
        wl = result["wheel_license_gate"]
        print(
            f"[verify-staged-runtime] Python {result['python_version']} | "
            f"SQLite {sq['sqlite_version']} (FTS5={sq['fts5_enabled']}, "
            f"DEFENSIVE={sq['defensive_config_supported']}, "
            f"release_floor={sq['version_meets_release_floor']})"
        )
        print(
            f"[verify-staged-runtime] Native imports OK ({len(ni['imported'])}/{len(REQUIRED_NATIVE_MODULES)}): "
            f"{', '.join(ni['imported'])}"
        )
        if ni["failed"]:
            for mod, err in ni["failed"].items():
                print(f"[verify-staged-runtime] FAIL import {mod}: {err}", file=sys.stderr)
        for err in sq["errors"]:
            print(f"[verify-staged-runtime] FAIL sqlite: {err}", file=sys.stderr)
        if wl.get("error"):
            print(f"[verify-staged-runtime] FAIL wheel gate: {wl['error']}", file=sys.stderr)
        elif wl["violations"]:
            print(
                f"[verify-staged-runtime] FAIL wheel gate: {len(wl['violations'])} violation(s): "
                f"{'; '.join(wl['violations'])}",
                file=sys.stderr,
            )
        else:
            print(
                f"[verify-staged-runtime] Wheel license gate PASS "
                f"({wl.get('total_distributions', 0)} distributions, 0 violations)."
            )

    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
