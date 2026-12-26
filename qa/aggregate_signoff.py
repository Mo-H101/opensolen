#!/usr/bin/env python3
"""OpenSolen v2.0.0 Agentic QA Evidence & Go/No-Go Sign-Off Aggregator.

Reads all `*.evidence.json` files from a run directory (`qa/evidence/<run_id>/`),
validates schema integrity and SHA-256 hashes of referenced artifacts, emits:
  - `merged.sarif.json` (SARIF 2.1.0 with error / warning / note levels)
  - `RELEASE_SIGNOFF_v2.0.0.md` (human-readable Go/No-Go release gate report)

Exit codes:
  0 -> GO (all 9/9 skills present & unblocked, 0 P0 failures, 0 unwaived P1 failures)
  1 -> NO-GO (any P0 failure, missing/blocked skill, or schema/SHA-256 integrity error)
  2 -> CONDITIONAL HOLD (all 9/9 skills present & unblocked, 0 P0 failures, >= 1 unwaived P1)
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

SARIF_SCHEMA_URI = "https://json.schemastore.org/sarif-2.1.0.json"
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

EXPECTED_SKILLS: dict[str, dict[str, Any]] = {
    "QA-01": {"name": "opensolen-qa-tauri-native", "expected_checks": 6},
    "QA-02": {"name": "opensolen-qa-streaming-routing", "expected_checks": 4},
    "QA-03": {"name": "opensolen-qa-live-browser-hitl", "expected_checks": 4},
    "QA-04": {"name": "opensolen-qa-deep-research-export", "expected_checks": 5},
    "QA-05": {"name": "opensolen-qa-asi06-security-redteam", "expected_checks": 5},
    "QA-06": {"name": "opensolen-qa-bilingual-rtl-wcag", "expected_checks": 5},
    "QA-07": {"name": "opensolen-qa-offline-tts-remote-auth", "expected_checks": 4},
    "QA-08": {"name": "opensolen-qa-data-soak-perf", "expected_checks": 5},
    "QA-09": {"name": "opensolen-qa-packaging-compliance", "expected_checks": 3},
}

VALID_SKILL_STATUSES = {"PASS", "FAIL", "BLOCKED"}
VALID_CHECK_STATUSES = {"PASS", "FAIL", "SKIPPED", "BLOCKED"}
VALID_SEVERITIES = {"P0", "P1", "P2"}


@dataclass
class SkillSummary:
    skill_id: str
    skill_name: str
    status: str = "MISSING"
    total_checks: int = 0
    passed_checks: int = 0
    p0_failures: int = 0
    p1_failures: int = 0
    p1_waived: int = 0
    p2_failures: int = 0
    artifact_count: int = 0
    integrity_errors: list[str] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)


def compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_resolve_under(base_dir: Path, rel_path: str) -> Path | None:
    if not rel_path or Path(rel_path).is_absolute():
        return None
    resolved_base = base_dir.resolve()
    candidate = (resolved_base / rel_path).resolve()
    try:
        candidate.relative_to(resolved_base)
    except ValueError:
        return None
    return candidate


def validate_and_load_evidence(
    evidence_path: Path, run_dir: Path
) -> tuple[str | None, SkillSummary | None, list[str]]:
    errors: list[str] = []
    try:
        data = json.loads(evidence_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, None, [f"{evidence_path.name}: invalid JSON ({exc})"]

    if not isinstance(data, dict):
        return None, None, [f"{evidence_path.name}: root JSON must be an object"]

    for req_key in ("schema_version", "run_id", "skill_id", "skill_name", "status", "checks"):
        if req_key not in data:
            errors.append(f"{evidence_path.name}: missing required field '{req_key}'")

    skill_id = str(data.get("skill_id", "")).strip()
    skill_name = str(data.get("skill_name", "")).strip()
    status = str(data.get("status", "")).strip().upper()

    if skill_id not in EXPECTED_SKILLS:
        errors.append(f"{evidence_path.name}: unknown skill_id '{skill_id}'")
    else:
        expected_name = EXPECTED_SKILLS[skill_id]["name"]
        if skill_name != expected_name:
            errors.append(
                f"{evidence_path.name}: skill_name '{skill_name}' != expected '{expected_name}'"
            )

    if status not in VALID_SKILL_STATUSES:
        errors.append(f"{evidence_path.name}: invalid skill status '{status}'")

    checks = data.get("checks")
    if not isinstance(checks, list) or len(checks) == 0:
        errors.append(f"{evidence_path.name}: 'checks' must be a non-empty list")
        checks = []

    summary = SkillSummary(
        skill_id=skill_id or evidence_path.stem,
        skill_name=skill_name or "unknown",
        status=status if status in VALID_SKILL_STATUSES else "FAIL",
        integrity_errors=list(errors),
    )

    for idx, chk in enumerate(checks):
        if not isinstance(chk, dict):
            summary.integrity_errors.append(f"{evidence_path.name}: check[{idx}] must be an object")
            continue
        cid = str(chk.get("id", "")).strip()
        cname = str(chk.get("name", "")).strip()
        sev = str(chk.get("severity", "")).strip().upper()
        cstatus = str(chk.get("status", "")).strip().upper()
        waived = bool(chk.get("waived", False))

        if not cid or not cname:
            summary.integrity_errors.append(
                f"{evidence_path.name}: check[{idx}] missing 'id' or 'name'"
            )
        if sev not in VALID_SEVERITIES:
            summary.integrity_errors.append(
                f"{evidence_path.name}: check '{cid}' invalid severity '{sev}'"
            )
            sev = "P0"
        if cstatus not in VALID_CHECK_STATUSES:
            summary.integrity_errors.append(
                f"{evidence_path.name}: check '{cid}' invalid status '{cstatus}'"
            )
            cstatus = "FAIL"

        summary.total_checks += 1
        if cstatus == "PASS":
            summary.passed_checks += 1
        elif cstatus in ("FAIL", "BLOCKED"):
            if sev == "P0":
                summary.p0_failures += 1
            elif sev == "P1":
                if waived:
                    summary.p1_waived += 1
                else:
                    summary.p1_failures += 1
            else:
                summary.p2_failures += 1

        summary.checks.append(
            {
                "id": cid or f"{summary.skill_id}.{idx + 1}",
                "name": cname or "Unnamed check",
                "severity": sev,
                "status": cstatus,
                "waived": waived,
                "waiver_reason": str(chk.get("waiver_reason", "")).strip(),
                "details": str(chk.get("details", "")).strip(),
                "artifact": str(chk.get("artifact", "")).strip(),
            }
        )

    artifacts = data.get("artifacts", [])
    if not isinstance(artifacts, list):
        summary.integrity_errors.append(f"{evidence_path.name}: 'artifacts' must be a list")
        artifacts = []

    for art in artifacts:
        if not isinstance(art, dict):
            summary.integrity_errors.append(
                f"{evidence_path.name}: artifact entry must be an object"
            )
            continue
        rel = str(art.get("path", "")).strip()
        expected_hash = str(art.get("sha256", "")).strip().lower()
        summary.artifact_count += 1
        if not SHA256_RE.match(expected_hash):
            summary.integrity_errors.append(
                f"{evidence_path.name}: artifact '{rel}' has invalid sha256 '{expected_hash}'"
            )
            continue
        target = _safe_resolve_under(run_dir, rel)
        if target is None or not target.is_file():
            summary.integrity_errors.append(
                f"{evidence_path.name}: artifact '{rel}' missing or outside run_dir"
            )
            continue
        actual_hash = compute_sha256(target).lower()
        if actual_hash != expected_hash:
            summary.integrity_errors.append(
                f"{evidence_path.name}: SHA-256 mismatch for '{rel}' "
                f"(expected {expected_hash[:12]}..., got {actual_hash[:12]}...)"
            )

    return (skill_id if skill_id in EXPECTED_SKILLS else None), summary, summary.integrity_errors


def build_sarif(
    run_id: str, summaries: dict[str, SkillSummary], global_errors: list[str]
) -> dict[str, Any]:
    rules: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []

    for skill_id in sorted(EXPECTED_SKILLS.keys()):
        summary = summaries.get(skill_id)
        if summary is None:
            rule_id = f"{skill_id}.MISSING"
            rules[rule_id] = {
                "id": rule_id,
                "name": f"MissingSkill_{skill_id.replace('-', '_')}",
                "shortDescription": {"text": f"Missing evidence file for {skill_id}"},
                "defaultConfiguration": {"level": "error"},
            }
            results.append(
                {
                    "ruleId": rule_id,
                    "level": "error",
                    "message": {
                        "text": f"Required QA skill {skill_id} ({EXPECTED_SKILLS[skill_id]['name']}) "
                        f"did not produce an evidence file."
                    },
                }
            )
            continue

        if summary.status == "BLOCKED":
            rule_id = f"{skill_id}.BLOCKED"
            rules[rule_id] = {
                "id": rule_id,
                "name": f"BlockedSkill_{skill_id.replace('-', '_')}",
                "shortDescription": {"text": f"Skill {skill_id} reported BLOCKED status"},
                "defaultConfiguration": {"level": "error"},
            }
            results.append(
                {
                    "ruleId": rule_id,
                    "level": "error",
                    "message": {"text": f"Skill {skill_id} ({summary.skill_name}) is BLOCKED."},
                }
            )

        for err in summary.integrity_errors:
            rule_id = f"{skill_id}.INTEGRITY"
            rules.setdefault(
                rule_id,
                {
                    "id": rule_id,
                    "name": f"IntegrityError_{skill_id.replace('-', '_')}",
                    "shortDescription": {"text": f"Evidence schema or SHA-256 error in {skill_id}"},
                    "defaultConfiguration": {"level": "error"},
                },
            )
            results.append({"ruleId": rule_id, "level": "error", "message": {"text": err}})

        for chk in summary.checks:
            cid = chk["id"]
            sev = chk["severity"]
            cstatus = chk["status"]
            waived = chk["waived"]

            if cstatus == "PASS":
                level = "note"
            elif cstatus in ("FAIL", "BLOCKED"):
                if sev == "P0":
                    level = "error"
                elif sev == "P1":
                    level = "note" if waived else "warning"
                else:
                    level = "note"
            else:
                level = "note"

            rules.setdefault(
                cid,
                {
                    "id": cid,
                    "name": re.sub(r"[^A-Za-z0-9_]", "_", cid),
                    "shortDescription": {"text": chk["name"]},
                    "defaultConfiguration": {"level": level},
                    "properties": {"severity": sev, "skill": summary.skill_name},
                },
            )

            msg = f"[{sev}] {chk['name']}: {cstatus}"
            if waived and chk["waiver_reason"]:
                msg += f" (waived: {chk['waiver_reason']})"
            elif chk["details"]:
                msg += f" — {chk['details']}"

            result_entry: dict[str, Any] = {
                "ruleId": cid,
                "level": level,
                "message": {"text": msg},
                "properties": {
                    "skill_id": skill_id,
                    "severity": sev,
                    "status": cstatus,
                    "waived": waived,
                },
            }
            if chk["artifact"]:
                result_entry["locations"] = [
                    {"physicalLocation": {"artifactLocation": {"uri": chk["artifact"]}}}
                ]
            results.append(result_entry)

    for gerr in global_errors:
        rule_id = "QA.GLOBAL.INTEGRITY"
        rules.setdefault(
            rule_id,
            {
                "id": rule_id,
                "name": "GlobalEvidenceIntegrityError",
                "shortDescription": {"text": "Evidence file failed global validation"},
                "defaultConfiguration": {"level": "error"},
            },
        )
        results.append({"ruleId": rule_id, "level": "error", "message": {"text": gerr}})

    return {
        "$schema": SARIF_SCHEMA_URI,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "OpenSolen-QA-Aggregator",
                        "version": "2.0.0",
                        "informationUri": "https://github.com/Mo-H101/opensolen",
                        "rules": list(rules.values()),
                    }
                },
                "automationDetails": {"id": f"opensolen-v2.0.0/{run_id}"},
                "results": results,
            }
        ],
    }


def evaluate_verdict(
    summaries: dict[str, SkillSummary], global_errors: list[str]
) -> tuple[str, int, list[str]]:
    reasons: list[str] = []
    missing_skills = [sid for sid in sorted(EXPECTED_SKILLS) if sid not in summaries]
    blocked_skills = [
        sid for sid, s in sorted(summaries.items()) if s.status == "BLOCKED"
    ]
    total_p0 = sum(s.p0_failures for s in summaries.values())
    total_p1_unwaived = sum(s.p1_failures for s in summaries.values())
    integrity_count = len(global_errors) + sum(
        len(s.integrity_errors) for s in summaries.values()
    )

    if missing_skills:
        reasons.append(f"Missing skills ({len(missing_skills)}/9): {', '.join(missing_skills)}")
    if blocked_skills:
        reasons.append(f"Blocked skills: {', '.join(blocked_skills)}")
    if total_p0 > 0:
        reasons.append(f"P0 failures detected: {total_p0}")
    if integrity_count > 0:
        reasons.append(f"Schema or artifact SHA-256 integrity errors: {integrity_count}")

    if reasons:
        return "NO-GO", 1, reasons

    if total_p1_unwaived > 0:
        return (
            "CONDITIONAL HOLD",
            2,
            [f"All 9/9 skills completed with 0 P0 failures, but {total_p1_unwaived} unwaived P1 failure(s) remain."],
        )

    return "GO", 0, ["All 9/9 QA skills passed with 0 P0 failures and 0 unwaived P1 failures."]


def render_signoff_markdown(
    run_id: str,
    verdict: str,
    exit_code: int,
    reasons: list[str],
    summaries: dict[str, SkillSummary],
    global_errors: list[str],
) -> str:
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        "# OpenSolen v2.0.0 Release Sign-Off Report",
        "",
        f"- **Run ID:** `{run_id}`",
        f"- **Generated (UTC):** `{now_utc}`",
        f"- **Verdict:** **{verdict}** (exit code `{exit_code}`)",
        "",
        "## Gate Summary",
        "",
        "| Skill | Name | Status | Checks Passed | P0 Fail | P1 Fail (Waived) | Artifacts | Integrity |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]

    for sid in sorted(EXPECTED_SKILLS):
        meta = EXPECTED_SKILLS[sid]
        s = summaries.get(sid)
        if s is None:
            lines.append(
                f"| `{sid}` | `{meta['name']}` | MISSING | 0/{meta['expected_checks']} | - | - | 0 | Missing evidence |"
            )
        else:
            integrity = "OK" if not s.integrity_errors else f"{len(s.integrity_errors)} error(s)"
            lines.append(
                f"| `{sid}` | `{s.skill_name}` | {s.status} | {s.passed_checks}/{s.total_checks} "
                f"| {s.p0_failures} | {s.p1_failures} ({s.p1_waived}) | {s.artifact_count} | {integrity} |"
            )

    lines.extend(["", "## Decision Rationale", ""])
    for r in reasons:
        lines.append(f"- {r}")

    all_errors = list(global_errors)
    for sid in sorted(summaries):
        all_errors.extend(summaries[sid].integrity_errors)

    if all_errors:
        lines.extend(["", "## Integrity & Schema Errors", ""])
        for err in all_errors:
            lines.append(f"- {err}")

    failed_checks: list[str] = []
    for sid in sorted(summaries):
        for chk in summaries[sid].checks:
            if chk["status"] in ("FAIL", "BLOCKED"):
                waive_tag = f" [WAIVED: {chk['waiver_reason']}]" if chk["waived"] else ""
                detail_tag = f" — {chk['details']}" if chk["details"] else ""
                failed_checks.append(
                    f"- `{chk['id']}` ({chk['severity']}, {chk['status']}){waive_tag}: {chk['name']}{detail_tag}"
                )

    if failed_checks:
        lines.extend(["", "## Failed / Blocked Checks", ""])
        lines.extend(failed_checks)

    lines.append("")
    return "\n".join(lines)


def aggregate_run(run_dir: Path) -> tuple[str, int, Path, Path]:
    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        raise FileNotFoundError(f"Run directory does not exist: {run_dir}")

    run_id = run_dir.name
    summaries: dict[str, SkillSummary] = {}
    global_errors: list[str] = []

    for ev_file in sorted(run_dir.glob("*.evidence.json")):
        skill_id, summary, errs = validate_and_load_evidence(ev_file, run_dir)
        if skill_id is None or summary is None:
            global_errors.extend(errs)
            continue
        if skill_id in summaries:
            global_errors.append(f"Duplicate evidence file for {skill_id}: {ev_file.name}")
            continue
        summaries[skill_id] = summary

    verdict, exit_code, reasons = evaluate_verdict(summaries, global_errors)
    sarif_doc = build_sarif(run_id, summaries, global_errors)
    signoff_md = render_signoff_markdown(
        run_id, verdict, exit_code, reasons, summaries, global_errors
    )

    sarif_path = run_dir / "merged.sarif.json"
    signoff_path = run_dir / "RELEASE_SIGNOFF_v2.0.0.md"
    sarif_path.write_text(json.dumps(sarif_doc, indent=2) + "\n", encoding="utf-8")
    signoff_path.write_text(signoff_md, encoding="utf-8")
    return verdict, exit_code, sarif_path, signoff_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Aggregate OpenSolen v2.0.0 QA evidence into SARIF 2.1.0 + RELEASE_SIGNOFF_v2.0.0.md."
    )
    parser.add_argument(
        "run_dir",
        type=Path,
        help="Path to the QA evidence run directory (e.g., qa/evidence/<run_id>).",
    )
    args = parser.parse_args(argv)

    try:
        verdict, exit_code, sarif_path, signoff_path = aggregate_run(args.run_dir)
    except Exception as exc:
        print(f"NO-GO: aggregator error: {exc}", file=sys.stderr)
        return 1

    print(f"Verdict: {verdict} (exit {exit_code})")
    print(f"SARIF:   {sarif_path}")
    print(f"Signoff: {signoff_path}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
