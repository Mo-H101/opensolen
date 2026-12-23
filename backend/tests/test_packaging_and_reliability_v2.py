"""
M6.1 Packaging & Windows Desktop Reliability Tests (SPEC_05 §1–§2, §4).

Covers:
  1. POST /internal/system-resume rejects missing/wrong X-OpenSolen-IPC-Token (401)
     and succeeds on valid token (200), waking APScheduler and recycling HTTP pools.
  2. APScheduler jobs enforce coalesce=True, max_instances=1, and explicit
     misfire_grace_time (60s for reminders, 300-3600s for maintenance).
  3. scripts/verify-staged-runtime.py --allow-dev-sqlite passes against backend/.venv
     (verifying FTS5, SQLITE_DBCONFIG_DEFENSIVE, native extension imports, and wheel license gate).
  4. app.core.dll_paths safely registers existing DLL directories and ignores missing optional dirs.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from app.brand import get_brand
from app.core.dll_paths import (
    discover_windows_dll_directories,
    register_windows_dll_directories,
)
from app.core.ipc import ipc_state
from app.main import app
from app.services.tasks.scheduler import (
    DEFAULT_MAINTENANCE_MISFIRE_GRACE_TIME,
    DEFAULT_REMINDER_MISFIRE_GRACE_TIME,
    TaskScheduler,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
VERIFY_STAGED_SCRIPT = REPO_ROOT / "scripts" / "verify-staged-runtime.py"


def test_internal_system_resume_rejects_missing_or_wrong_token():
    ipc_header = get_brand().ipc_header
    prev_active = ipc_state.is_ipc_mode_active()
    ipc_state.configure(ipc_token="test-m61-resume-token-secret")
    try:
        client = TestClient(app)

        # Missing header -> 401
        resp_missing = client.post("/internal/system-resume")
        assert resp_missing.status_code == 401

        # Wrong token -> 401
        resp_wrong = client.post(
            "/internal/system-resume",
            headers={ipc_header: "wrong-token-value"},
        )
        assert resp_wrong.status_code == 401
    finally:
        if not prev_active:
            ipc_state.configure(ipc_token=None)


def test_internal_system_resume_succeeds_and_wakes_scheduler_and_recycles_pools():
    ipc_header = get_brand().ipc_header
    token = "valid-m61-system-resume-token"
    prev_active = ipc_state.is_ipc_mode_active()
    ipc_state.configure(ipc_token=token)
    try:
        with (
            patch("app.main.freellmapi_client.recycle_pool", new_callable=AsyncMock) as mock_recycle,
            patch("app.main.task_scheduler.wakeup", return_value=True) as mock_wakeup,
        ):
            client = TestClient(app)
            resp = client.post(
                "/internal/system-resume",
                headers={ipc_header: token},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "resumed"
            assert body["http_pools_recycled"] is True
            assert body["scheduler_woken"] is True
            mock_recycle.assert_awaited_once()
            mock_wakeup.assert_called_once()
    finally:
        if not prev_active:
            ipc_state.configure(ipc_token=None)


def test_apscheduler_jobs_enforce_coalesce_max_instances_and_misfire_grace_time():
    sched = TaskScheduler()
    fake_apscheduler = MagicMock()
    fake_apscheduler.running = True
    fake_job = MagicMock()
    fake_job.next_run_time = None
    fake_apscheduler.add_job.return_value = fake_job
    sched._scheduler = fake_apscheduler

    with patch("app.services.tasks.scheduler.update_task"):
        # Standard reminder task -> 60s misfire_grace_time
        sched.sync_task(
            {
                "id": "task-reminder-1",
                "title": "Morning Reminder",
                "schedule_type": "interval",
                "schedule_expr": "15",
                "enabled": True,
            }
        )
        _, kwargs_rem = fake_apscheduler.add_job.call_args
        assert kwargs_rem["coalesce"] is True
        assert kwargs_rem["max_instances"] == 1
        assert kwargs_rem["misfire_grace_time"] == DEFAULT_REMINDER_MISFIRE_GRACE_TIME
        assert kwargs_rem["misfire_grace_time"] == 60

        # Maintenance task -> 300-3600s misfire_grace_time
        sched.sync_task(
            {
                "id": "task-maint-1",
                "title": "Nightly Maintenance Sweep",
                "category": "maintenance",
                "schedule_type": "cron",
                "schedule_expr": "0 3 * * *",
                "enabled": True,
            }
        )
        _, kwargs_maint = fake_apscheduler.add_job.call_args
        assert kwargs_maint["coalesce"] is True
        assert kwargs_maint["max_instances"] == 1
        assert 300 <= kwargs_maint["misfire_grace_time"] <= 3600
        assert kwargs_maint["misfire_grace_time"] == DEFAULT_MAINTENANCE_MISFIRE_GRACE_TIME

        # Wakeup forwards to underlying running scheduler
        assert sched.wakeup() is True
        fake_apscheduler.wakeup.assert_called_once()


def test_dll_paths_registers_existing_dirs_safely_and_ignores_missing(tmp_path: Path):
    py_root = tmp_path / "python"
    py_root.mkdir()
    sp = py_root / "Lib" / "site-packages"
    onnx_capi = sp / "onnxruntime" / "capi"
    onnx_capi.mkdir(parents=True)
    # Intentionally omit sherpa_onnx/lib and pypdfium2_raw to verify missing optional dirs never raise

    discovered = discover_windows_dll_directories(
        python_root=py_root,
        site_package_roots=[sp],
    )
    assert py_root.resolve() in discovered
    assert onnx_capi.resolve() in discovered
    assert len(discovered) == 2

    handles: list[object] = []
    registered: set[str] = set()
    recorded_calls: list[str] = []

    def fake_add_dll_dir(path_str: str) -> object:
        recorded_calls.append(path_str)
        return ("handle", path_str)

    # First registration on win32 registers both existing dirs and retains handles
    added = register_windows_dll_directories(
        python_root=py_root,
        site_package_roots=[sp],
        platform="win32",
        add_dll_directory_fn=fake_add_dll_dir,
        handles_sink=handles,
        registered_sink=registered,
    )
    assert len(added) == 2
    assert len(handles) == 2
    assert len(recorded_calls) == 2

    # Second call is idempotent
    added_again = register_windows_dll_directories(
        python_root=py_root,
        site_package_roots=[sp],
        platform="win32",
        add_dll_directory_fn=fake_add_dll_dir,
        handles_sink=handles,
        registered_sink=registered,
    )
    assert added_again == []
    assert len(handles) == 2

    # Non-Windows is a safe no-op
    added_linux = register_windows_dll_directories(
        python_root=py_root,
        site_package_roots=[sp],
        platform="linux",
        add_dll_directory_fn=fake_add_dll_dir,
        handles_sink=[],
        registered_sink=set(),
    )
    assert added_linux == []


def test_verify_staged_runtime_script_passes_with_allow_dev_sqlite():
    assert VERIFY_STAGED_SCRIPT.is_file(), f"Missing {VERIFY_STAGED_SCRIPT}"
    proc = subprocess.run(
        [sys.executable, str(VERIFY_STAGED_SCRIPT), "--allow-dev-sqlite", "--json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )
    assert proc.returncode == 0, f"verify-staged-runtime.py failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    payload = json.loads(proc.stdout)
    assert payload["passed"] is True
    assert payload["sqlite"]["fts5_enabled"] is True
    assert payload["sqlite"]["defensive_config_supported"] is True
    assert payload["native_imports"]["passed"] is True
    for mod in ("onnxruntime", "chromadb", "sherpa_onnx", "cryptography", "argon2", "pypdfium2"):
        assert mod in payload["native_imports"]["imported"]
    assert payload["wheel_license_gate"]["passed"] is True
    assert payload["wheel_license_gate"]["violations"] == []


def test_stage_windows_runtimes_dry_run_passes_on_clean_checkout_without_router(tmp_path: Path):
    """Simulates a fresh CI checkout where gitignored router/freellmapi/ is absent."""
    import re
    import shutil

    stage_script = REPO_ROOT / "scripts" / "stage-windows-runtimes.ps1"
    assert stage_script.is_file()
    script_text = stage_script.read_text(encoding="utf-8")

    sha_match = re.search(r'\$RouterCommitSha\s*=\s*"([0-9a-f]{40})"', script_text)
    assert sha_match is not None, "stage-windows-runtimes.ps1 must pin a 40-char FreeLLMAPI commit SHA"

    if sys.platform != "win32":
        pytest.skip("PowerShell staging dry-run test requires Windows")

    # Copy only git-tracked source inputs required by stage-windows-runtimes.ps1 (no router/freellmapi/)
    (tmp_path / "scripts").mkdir(parents=True)
    (tmp_path / "backend").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "brand.json", tmp_path / "brand.json")
    shutil.copy2(REPO_ROOT / "backend" / "pyproject.toml", tmp_path / "backend" / "pyproject.toml")
    shutil.copy2(stage_script, tmp_path / "scripts" / "stage-windows-runtimes.ps1")
    shutil.copy2(VERIFY_STAGED_SCRIPT, tmp_path / "scripts" / "verify-staged-runtime.py")
    shutil.copy2(REPO_ROOT / "scripts" / "check_python_wheels.py", tmp_path / "scripts" / "check_python_wheels.py")

    proc = subprocess.run(
        [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(tmp_path / "scripts" / "stage-windows-runtimes.ps1"),
            "-DryRun",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, (
        f"stage-windows-runtimes.ps1 -DryRun failed on clean checkout:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    assert sha_match.group(1) in proc.stdout
    assert "DryRun preflight PASSED." in proc.stdout


def test_packaged_staging_config_includes_frontend_dist_and_backend_assets():
    """Verify staging script, release workflow, services.rs, and backend paths align."""
    from app.core.config import BACKEND_ROOT, settings
    from app.services.profiles import PROFILE_DIR, PROMPT_DIR

    # 1. Backend path expectations match runtime/ layout
    assert settings.frontend_dist_path == (BACKEND_ROOT / ".." / "frontend" / "dist").resolve()
    assert settings.mcp_servers_config_path == (BACKEND_ROOT / "mcp_servers.json").resolve()
    assert PROFILE_DIR == BACKEND_ROOT / "profiles"
    assert PROMPT_DIR == BACKEND_ROOT / "prompts"

    # 2. stage-windows-runtimes.ps1 stages prompts, profiles, mcp_servers.json, and frontend/dist
    stage_text = (REPO_ROOT / "scripts" / "stage-windows-runtimes.ps1").read_text(encoding="utf-8")
    assert 'foreach ($assetDir in @("prompts", "profiles"))' in stage_text
    assert 'backend\\mcp_servers.json' in stage_text
    assert 'runtime' in stage_text and 'frontend\\dist' in stage_text
    assert 'Copy-Item -LiteralPath $McpConfigSrc -Destination (Join-Path $BackendStageDir "mcp_servers.json")' in stage_text
    assert 'Copy-Item -Path (Join-Path $FrontendDistSrc "*") -Destination $FrontendStageDir' in stage_text
    # Ensure we never stage secrets, databases, venv, or tests
    assert 'Copy-Item -LiteralPath (Join-Path $RepoRoot "backend\\.env")' not in stage_text
    assert 'Copy-Item -Path (Join-Path $RepoRoot "backend\\.venv")' not in stage_text
    assert 'Copy-Item -Path (Join-Path $RepoRoot "backend\\tests")' not in stage_text

    # 3. release.yml Job 1 stages frontend/dist and repacks runtime.tar after npm run build
    release_text = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    build_idx = release_text.index("npm run build")
    repack_idx = release_text.index("Stage built frontend/dist into runtime & repack runtime.tar")
    assert repack_idx > build_idx
    assert "staged\\runtime\\frontend\\dist" in release_text
    assert "tar.exe" in release_text and "--format=pax" in release_text

    # 4. services.rs has_frontend_dist checks packaged runtime/frontend/dist/index.html
    services_text = (REPO_ROOT / "desktop" / "src-tauri" / "src" / "services.rs").read_text(encoding="utf-8")
    fn_start = services_text.index("pub fn has_frontend_dist(")
    fn_body = services_text[fn_start : fn_start + 450]
    assert 'root.join("runtime")' in fn_body
    assert '.join("frontend")' in fn_body
    assert '.join("dist")' in fn_body
    assert '.join("index.html")' in fn_body
