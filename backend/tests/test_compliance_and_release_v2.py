"""Tests for Milestone 6.2 — Unified Compliance Notice Builder, SignPath Policy Pack & 5-Job release.yml."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

import pytest
import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD_NOTICES_SCRIPT = REPO_ROOT / "scripts" / "build_notices.py"
RELEASE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"

BANNED_COPYLEFT_RE = re.compile(
    r"\b(?:AGPL|LGPL|GPL|SSPL|BUSL|CPAL|EUPL)(?:V?\d+(?:\.\d+)?)?\b",
    re.IGNORECASE,
)


def test_build_notices_generates_clean_artifacts(tmp_path: Path) -> None:
    """Running build_notices.py into tmp_path produces valid, copyleft-free notices and licenses.json."""
    proc = subprocess.run(
        [
            sys.executable,
            str(BUILD_NOTICES_SCRIPT),
            "--repo-root",
            str(REPO_ROOT),
            "--output-dir",
            str(tmp_path),
            "--verify-clean",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"build_notices.py failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    third_party_txt = tmp_path / "THIRD_PARTY_LICENSES.txt"
    notice_file = tmp_path / "NOTICE"
    licenses_json = tmp_path / "licenses.json"

    assert third_party_txt.is_file()
    assert notice_file.is_file()
    assert licenses_json.is_file()

    entries = json.loads(licenses_json.read_text(encoding="utf-8"))
    assert isinstance(entries, list)
    assert len(entries) > 50

    ecosystems = {item["ecosystem"] for item in entries}
    assert {"runtime", "python", "node", "rust"}.issubset(ecosystems)

    names = {item["name"] for item in entries}
    assert any("FreeLLMAPI" in n for n in names), "Missing FreeLLMAPI attribution in licenses.json"
    assert any("Visual C++" in n for n in names), "Missing MSVC CRT runtime entry in licenses.json"
    assert any("python-build-standalone" in n for n in names), "Missing Astral python-build-standalone entry"
    assert any("Node.js" in n for n in names), "Missing Portable Node.js entry"

    font_entries = [item for item in entries if item["name"].startswith("@fontsource-variable/")]
    assert len(font_entries) >= 3, "Expected @fontsource-variable offline fonts in licenses.json"
    assert all("OFL-1.1" in item["license"] for item in font_entries)

    for item in entries:
        assert set(item.keys()) == {"name", "version", "license", "ecosystem", "url"}
        assert not BANNED_COPYLEFT_RE.search(item["license"]), (
            f"Banned copyleft license in licenses.json: {item}"
        )

    notice_text = notice_file.read_text(encoding="utf-8")
    assert "THIRD_PARTY_LICENSES.txt" in notice_text
    assert "Tashfeen Ahmed" in notice_text
    assert "OFL-1.1" in notice_text
    assert "msvcp140.dll" in notice_text

    full_txt = third_party_txt.read_text(encoding="utf-8")
    assert "Tashfeen Ahmed" in full_txt
    assert "msvcp140.dll" in full_txt
    assert "vcruntime140.dll" in full_txt


def test_repo_policy_pack_files_and_signpath_invariants() -> None:
    """All 9 required repository policy files exist and satisfy SignPath Foundation invariants."""
    required_files = [
        "LICENSE",
        "NOTICE",
        "THIRD_PARTY_LICENSES.txt",
        "CODE_SIGNING_POLICY.md",
        "PRIVACY.md",
        "SECURITY.md",
        "DISCLAIMER.md",
        "CONTRIBUTING.md",
        "CODE_OF_CONDUCT.md",
    ]
    for filename in required_files:
        path = REPO_ROOT / filename
        assert path.is_file(), f"Missing required policy file: {filename}"
        assert path.stat().st_size > 200, f"Policy file unexpectedly small: {filename}"

    license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in license_text
    assert "Version 2.0, January 2004" in license_text
    assert "commercial license" not in license_text.lower()

    signing_policy = (REPO_ROOT / "CODE_SIGNING_POLICY.md").read_text(encoding="utf-8")
    assert "PRIVACY.md" in signing_policy
    assert "unsigned" in signing_policy.lower()
    assert "Free code signing provided by SignPath.io" not in signing_policy
    assert "Author" in signing_policy and "Reviewer" in signing_policy and "Approver" in signing_policy
    assert "MFA" in signing_policy
    assert "OpenSolen.exe" in signing_policy
    assert "OpenSolen-Setup.exe" in signing_policy
    assert "python.exe" in signing_policy
    assert "node.exe" in signing_policy
    assert "msvcp140.dll" in signing_policy
    assert "NEVER" in signing_policy or "never" in signing_policy

    privacy_policy = (REPO_ROOT / "PRIVACY.md").read_text(encoding="utf-8")
    assert "Free code signing provided by SignPath.io" not in privacy_policy
    assert "Telemetry: Disabled" in privacy_policy
    assert "CATALOG_SYNC_DISABLED=1" in privacy_policy
    assert "On-Device vs. Outbound Data Flow" in privacy_policy
    assert "Groq" in privacy_policy and "Google AI Studio" in privacy_policy and ":free" in privacy_policy
    assert "DuckDuckGo" in privacy_policy

    security_policy = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Private Vulnerability Reporting" in security_policy
    assert "DPAPI" in security_policy

    disclaimer = (REPO_ROOT / "DISCLAIMER.md").read_text(encoding="utf-8")
    assert "Playwright" in disclaimer
    assert "BYOK" in disclaimer
    assert "Piper" in disclaimer

    contributing = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "Signed-off-by:" in contributing

    coc = (REPO_ROOT / "CODE_OF_CONDUCT.md").read_text(encoding="utf-8")
    assert "Contributor Covenant" in coc and "3.0" in coc


def test_release_workflow_five_jobs_and_gates() -> None:
    """Parse .github/workflows/release.yml and verify 5-job pipeline, SignPath gates, <200MB gate & Draft publish."""
    assert RELEASE_WORKFLOW.is_file(), ".github/workflows/release.yml does not exist"
    raw_yaml = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(raw_yaml)
    assert isinstance(workflow, dict)

    jobs = workflow.get("jobs") or {}
    expected_jobs = [
        "stage-and-build",
        "sign-app-exe",
        "package-artifacts",
        "sign-installer",
        "publish-draft-release",
    ]
    for job_name in expected_jobs:
        assert job_name in jobs, f"Missing job '{job_name}' in release.yml"

    # Both signing jobs must be gated on vars.SIGNPATH_ENABLED == 'true'
    assert "vars.SIGNPATH_ENABLED == 'true'" in str(jobs["sign-app-exe"].get("if", ""))
    assert "vars.SIGNPATH_ENABLED == 'true'" in str(jobs["sign-installer"].get("if", ""))

    # Verify stage-and-build runs staging, notices, SBOM, and tauri build --no-bundle
    stage_steps_blob = "\n".join(str(s.get("run", "")) for s in jobs["stage-and-build"].get("steps", []))
    assert "stage-windows-runtimes.ps1" in stage_steps_blob
    assert "build_notices.py" in stage_steps_blob
    assert "@cdxgen/cdxgen" in stage_steps_blob
    assert "tauri build --no-bundle" in stage_steps_blob

    # Verify package-artifacts enforces the hard < 200 MB (209,715,200 bytes) Setup EXE gate
    pkg_steps_blob = "\n".join(str(s.get("run", "")) for s in jobs["package-artifacts"].get("steps", []))
    assert "209715200" in pkg_steps_blob
    assert "tauri bundle --bundles nsis" in pkg_steps_blob
    assert ".portable" in pkg_steps_blob

    # Verify publish-draft-release runs tauri signer sign --app-version AFTER sign-installer and publishes Draft
    pub_job = jobs["publish-draft-release"]
    assert "sign-installer" in pub_job.get("needs", [])
    pub_steps = pub_job.get("steps", [])
    pub_run_blob = "\n".join(str(s.get("run", "")) for s in pub_steps)
    assert "tauri signer sign --app-version" in pub_run_blob
    assert "SHA256SUMS.txt" in pub_run_blob
    assert "latest.json" in pub_run_blob

    release_step = next(
        (s for s in pub_steps if str(s.get("uses", "")).startswith("softprops/action-gh-release")),
        None,
    )
    assert release_step is not None, "Missing softprops/action-gh-release step"
    assert release_step.get("with", {}).get("draft") is True, "Release must be published with draft: true"


def test_m7_brand_cut_and_distribution_manifests() -> None:
    """Verify M7.1 OpenSolen brand cut, winget/Scoop manifests, and Clean-VM QA checklist."""
    brand_data = json.loads((REPO_ROOT / "brand.json").read_text(encoding="utf-8"))
    expected_version = brand_data["version"]
    assert brand_data["display_name"] == "OpenSolen"
    assert isinstance(expected_version, str) and expected_version.count(".") >= 2
    assert brand_data["executable"] == "OpenSolen.exe"
    assert brand_data["bundle_id"] == "app.opensolen.desktop"

    tauri_conf = json.loads((REPO_ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert tauri_conf["productName"] == "OpenSolen"
    assert tauri_conf["version"] == expected_version
    assert tauri_conf["identifier"] == "app.opensolen.desktop"

    scoop_path = REPO_ROOT / "packaging" / "scoop" / "opensolen.json"
    assert scoop_path.is_file(), "Missing packaging/scoop/opensolen.json"
    scoop_raw = scoop_path.read_text(encoding="utf-8")
    scoop_data = json.loads(scoop_raw)
    assert scoop_data["version"] == expected_version
    assert "portable-data" in scoop_data.get("persist", [])
    assert ".managed-by-scoop" in scoop_raw
    assert "SHA256SUMS.txt" in scoop_raw

    winget_manifest_path = REPO_ROOT / "packaging" / "winget" / "OpenSolen.yaml"
    assert winget_manifest_path.is_file(), "Missing packaging/winget/OpenSolen.yaml"
    winget_manifest = yaml.safe_load(winget_manifest_path.read_text(encoding="utf-8"))
    assert isinstance(winget_manifest, dict)
    assert winget_manifest["PackageVersion"] == expected_version
    assert winget_manifest["InstallerType"] == "nullsoft"
    assert winget_manifest["Scope"] == "user"
    assert winget_manifest["ManifestVersion"] == "1.12.0"

    winget_wf_path = REPO_ROOT / ".github" / "workflows" / "winget-release.yml"
    assert winget_wf_path.is_file(), "Missing .github/workflows/winget-release.yml"
    winget_wf = yaml.safe_load(winget_wf_path.read_text(encoding="utf-8"))
    assert isinstance(winget_wf, dict)
    assert "winget-publish" in (winget_wf.get("jobs") or {})

    qa_checklist = REPO_ROOT / "packaging" / "CLEAN_VM_QA_CHECKLIST.md"
    assert qa_checklist.is_file(), "Missing packaging/CLEAN_VM_QA_CHECKLIST.md"
    assert "OpenSolen-Setup.exe" in qa_checklist.read_text(encoding="utf-8")

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "OpenSolen" in readme
    assert "Get-FileHash" in readme
