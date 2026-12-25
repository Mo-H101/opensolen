"""Tests for Task V — 9 Modular Agent QA Skills (.agents/skills/) & Go/No-Go Aggregator."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_ROOT = REPO_ROOT / ".agents" / "skills"
AGGREGATOR_SCRIPT = REPO_ROOT / "qa" / "aggregate_signoff.py"
SANDBOX_SCRIPT = REPO_ROOT / "qa" / "sandbox-scripts" / "verify-clean-machine.ps1"
SANDBOX_TEMPLATE = REPO_ROOT / "qa" / "sandbox-scripts" / "opensolen-qa.wsb.template"

EXPECTED_SKILLS = [
    ("QA-01", "opensolen-qa-tauri-native", 6),
    ("QA-02", "opensolen-qa-streaming-routing", 4),
    ("QA-03", "opensolen-qa-live-browser-hitl", 4),
    ("QA-04", "opensolen-qa-deep-research-export", 5),
    ("QA-05", "opensolen-qa-asi06-security-redteam", 5),
    ("QA-06", "opensolen-qa-bilingual-rtl-wcag", 5),
    ("QA-07", "opensolen-qa-offline-tts-remote-auth", 4),
    ("QA-08", "opensolen-qa-data-soak-perf", 5),
    ("QA-09", "opensolen-qa-packaging-compliance", 3),
]


def _parse_frontmatter(skill_md: Path) -> tuple[dict, str]:
    text = skill_md.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{skill_md} must start with YAML frontmatter"
    parts = text.split("---\n", 2)
    assert len(parts) == 3, f"{skill_md} missing closing frontmatter delimiter"
    meta = yaml.safe_load(parts[1])
    assert isinstance(meta, dict), f"{skill_md} frontmatter must parse to a dict"
    return meta, parts[2]


def _write_full_evidence_run(
    run_dir: Path,
    overrides: dict[str, dict] | None = None,
    skip_skills: set[str] | None = None,
) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    overrides = overrides or {}
    skip_skills = skip_skills or set()

    log_file = run_dir / "sample.log"
    log_file.write_text("ok\n", encoding="utf-8")
    log_sha = hashlib.sha256(log_file.read_bytes()).hexdigest()

    for qa_id, skill_name, check_count in EXPECTED_SKILLS:
        if qa_id in skip_skills:
            continue
        checks = [
            {
                "id": f"{qa_id}.{i}",
                "name": f"Check {qa_id}.{i}",
                "severity": "P0" if i == 1 else "P1",
                "status": "PASS",
                "waived": False,
                "waiver_reason": "",
                "details": "verified",
                "artifact": "sample.log",
            }
            for i in range(1, check_count + 1)
        ]
        payload = {
            "schema_version": "1.0.0",
            "run_id": run_dir.name,
            "skill_id": qa_id,
            "skill_name": skill_name,
            "status": "PASS",
            "checks": checks,
            "artifacts": [{"path": "sample.log", "sha256": log_sha}],
        }
        if qa_id in overrides:
            payload.update(overrides[qa_id])
        (run_dir / f"{qa_id}.evidence.json").write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )


def _run_aggregator(run_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(AGGREGATOR_SCRIPT), str(run_dir)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_all_9_qa_skills_have_valid_frontmatter_and_41_checks() -> None:
    total_checks = 0
    for qa_id, skill_name, expected_count in EXPECTED_SKILLS:
        skill_md = SKILLS_ROOT / skill_name / "SKILL.md"
        assert skill_md.is_file(), f"Missing skill file: {skill_md}"
        meta, body = _parse_frontmatter(skill_md)

        assert meta.get("name") == skill_name
        assert isinstance(meta.get("description"), str) and len(meta["description"]) > 20
        assert isinstance(meta.get("compatibility"), str) and len(meta["compatibility"]) > 5
        assert isinstance(meta.get("allowed-tools"), str) and len(meta["allowed-tools"]) > 3
        assert meta.get("metadata", {}).get("qa-id") == qa_id
        assert meta.get("metadata", {}).get("check-count") == expected_count

        for idx in range(1, expected_count + 1):
            assert f"### {qa_id}.{idx}" in body, f"Missing check heading {qa_id}.{idx} in {skill_md}"
        total_checks += expected_count

    assert total_checks == 41


def test_sandbox_harness_and_gitignore_configured() -> None:
    assert SANDBOX_SCRIPT.is_file()
    assert SANDBOX_TEMPLATE.is_file()
    template_text = SANDBOX_TEMPLATE.read_text(encoding="utf-8")
    assert "<Networking>Disable</Networking>" in template_text
    assert "verify-clean-machine.ps1" in template_text

    gitignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "qa/evidence/" in gitignore_text


def test_aggregator_go_exit_0(tmp_path: Path) -> None:
    run_dir = tmp_path / "run-go"
    _write_full_evidence_run(run_dir)
    proc = _run_aggregator(run_dir)
    assert proc.returncode == 0, f"Expected GO (0), got {proc.returncode}:\n{proc.stdout}\n{proc.stderr}"

    sarif = json.loads((run_dir / "merged.sarif.json").read_text(encoding="utf-8"))
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"]) == 1
    assert len(sarif["runs"][0]["results"]) == 41

    signoff = (run_dir / "RELEASE_SIGNOFF_v2.0.0.md").read_text(encoding="utf-8")
    assert "**GO**" in signoff
    assert "QA-01" in signoff and "QA-09" in signoff


def test_aggregator_nogo_on_p0_fail_and_missing_skill_and_bad_hash(tmp_path: Path) -> None:
    # 1. P0 failure -> exit 1
    p0_dir = tmp_path / "run-p0-fail"
    _write_full_evidence_run(
        p0_dir,
        overrides={
            "QA-05": {
                "status": "FAIL",
                "checks": [
                    {
                        "id": "QA-05.1",
                        "name": "Secret scrubbing",
                        "severity": "P0",
                        "status": "FAIL",
                        "waived": False,
                        "details": "leaked token",
                    }
                ],
            }
        },
    )
    proc_p0 = _run_aggregator(p0_dir)
    assert proc_p0.returncode == 1
    assert "**NO-GO**" in (p0_dir / "RELEASE_SIGNOFF_v2.0.0.md").read_text(encoding="utf-8")
    sarif_p0 = json.loads((p0_dir / "merged.sarif.json").read_text(encoding="utf-8"))
    assert any(r["level"] == "error" and r["ruleId"] == "QA-05.1" for r in sarif_p0["runs"][0]["results"])

    # 2. Missing skill -> exit 1
    missing_dir = tmp_path / "run-missing"
    _write_full_evidence_run(missing_dir, skip_skills={"QA-09"})
    proc_missing = _run_aggregator(missing_dir)
    assert proc_missing.returncode == 1
    assert "MISSING" in (missing_dir / "RELEASE_SIGNOFF_v2.0.0.md").read_text(encoding="utf-8")

    # 3. Tampered SHA-256 artifact hash -> exit 1
    tamper_dir = tmp_path / "run-tamper"
    _write_full_evidence_run(tamper_dir)
    (tamper_dir / "sample.log").write_text("tampered!\n", encoding="utf-8")
    proc_tamper = _run_aggregator(tamper_dir)
    assert proc_tamper.returncode == 1
    assert "SHA-256 mismatch" in (tamper_dir / "RELEASE_SIGNOFF_v2.0.0.md").read_text(encoding="utf-8")


def test_aggregator_conditional_hold_exit_2_on_unwaived_p1(tmp_path: Path) -> None:
    hold_dir = tmp_path / "run-hold"
    _write_full_evidence_run(
        hold_dir,
        overrides={
            "QA-06": {
                "status": "FAIL",
                "checks": [
                    {
                        "id": "QA-06.1",
                        "name": "CSS logical properties",
                        "severity": "P1",
                        "status": "FAIL",
                        "waived": False,
                        "details": "1 minor RTL margin drift",
                    }
                ],
            }
        },
    )
    proc = _run_aggregator(hold_dir)
    assert proc.returncode == 2, f"Expected CONDITIONAL HOLD (2), got {proc.returncode}:\n{proc.stdout}"
    signoff = (hold_dir / "RELEASE_SIGNOFF_v2.0.0.md").read_text(encoding="utf-8")
    assert "**CONDITIONAL HOLD**" in signoff
    sarif = json.loads((hold_dir / "merged.sarif.json").read_text(encoding="utf-8"))
    assert any(r["level"] == "warning" and r["ruleId"] == "QA-06.1" for r in sarif["runs"][0]["results"])
