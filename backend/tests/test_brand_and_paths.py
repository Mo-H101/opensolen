from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.brand import BrandConfig, get_brand, load_brand
from app.core.config import (
    REPO_ROOT,
    Settings,
    is_source_repo_root,
    resolve_app_data_dir,
    resolve_workspace_dir,
)


def _sample_brand(
    *,
    env_prefix: str = "OPENSOLEN",
    slug: str = "opensolen",
    app_data_dir_name: str = "OpenSolen",
    workspace_dir_name: str = "OpenSolen Workspace",
) -> BrandConfig:
    return BrandConfig(
        display_name="OpenSolen",
        slug=slug,
        env_prefix=env_prefix,
        ipc_header="X-OpenSolen-IPC-Token",
        health_proof_header="X-OpenSolen-Health-Proof",
        bundle_id="app.opensolen.desktop",
        app_data_dir_name=app_data_dir_name,
        workspace_dir_name=workspace_dir_name,
        default_palette="atelier-clay",
        alternate_palette="doomsday-parchment",
        license="Apache-2.0",
    )


def test_brand_loader_matches_repo_brand_json() -> None:
    brand_json = json.loads((REPO_ROOT / "brand.json").read_text(encoding="utf-8"))
    cfg = get_brand()
    assert cfg.display_name == brand_json["display_name"] == "OpenSolen"
    assert cfg.slug == brand_json["slug"] == "opensolen"
    assert cfg.version == brand_json["version"]
    assert cfg.version and cfg.version.count(".") >= 2
    assert cfg.executable == brand_json["executable"] == "OpenSolen.exe"
    assert cfg.env_prefix == brand_json["env_prefix"] == "OPENSOLEN"
    assert cfg.ipc_header == brand_json["ipc_header"] == "X-OpenSolen-IPC-Token"
    assert cfg.health_proof_header == brand_json["health_proof_header"] == "X-OpenSolen-Health-Proof"
    assert cfg.bundle_id == brand_json["bundle_id"] == "app.opensolen.desktop"
    assert cfg.app_data_dir_name == brand_json["app_data_dir_name"] == "OpenSolen"
    assert cfg.workspace_dir_name == brand_json["workspace_dir_name"] == "OpenSolen Workspace"
    assert cfg.default_palette == brand_json["default_palette"] == "atelier-clay"
    assert cfg.alternate_palette == brand_json["alternate_palette"] == "doomsday-parchment"
    assert cfg.license == brand_json["license"] == "Apache-2.0"


def test_load_brand_custom_path_and_validation(tmp_path: Path) -> None:
    custom = tmp_path / "brand.json"
    custom.write_text(
        json.dumps(
            {
                "display_name": "Solstice",
                "slug": "solstice",
                "env_prefix": "SOLSTICE",
                "ipc_header": "X-Solstice-IPC-Token",
                "health_proof_header": "X-Solstice-Health-Proof",
                "bundle_id": "com.solstice.desktop",
                "app_data_dir_name": "Solstice",
                "workspace_dir_name": "Solstice Workspace",
                "default_palette": "atelier-clay",
                "alternate_palette": "doomsday-parchment",
                "license": "Apache-2.0",
            }
        ),
        encoding="utf-8",
    )
    cfg = load_brand(custom)
    assert cfg.display_name == "Solstice"
    assert cfg.env_prefix == "SOLSTICE"

    bad = tmp_path / "bad_brand.json"
    bad.write_text(json.dumps({"display_name": "OnlyOneField"}), encoding="utf-8")
    with pytest.raises(ValueError, match="missing or empty string fields"):
        load_brand(bad)


def test_app_data_precedence_env_override_beats_portable_and_repo(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "backend" / "app").mkdir(parents=True)
    (repo / "backend" / "app" / "main.py").write_text("# stub\n", encoding="utf-8")
    (repo / ".portable").write_text("", encoding="utf-8")
    (repo / "portable-data").mkdir()

    override_dir = tmp_path / "explicit_data"
    resolved = resolve_app_data_dir(
        runtime_root=repo,
        brand=_sample_brand(),
        env={"OPENSOLEN_DATA_DIR": str(override_dir)},
        platform="win32",
    )
    assert resolved == override_dir.resolve()


def test_app_data_precedence_portable_marker_beats_source_repo(tmp_path: Path) -> None:
    runtime = tmp_path / "app_bundle"
    (runtime / "backend" / "app").mkdir(parents=True)
    (runtime / "backend" / "app" / "main.py").write_text("# stub\n", encoding="utf-8")
    (runtime / ".portable").write_text("", encoding="utf-8")

    resolved = resolve_app_data_dir(
        runtime_root=runtime,
        brand=_sample_brand(),
        env={},
        platform="win32",
    )
    assert resolved == (runtime / "portable-data").resolve()


def test_app_data_precedence_portable_dir_beats_source_repo(tmp_path: Path) -> None:
    runtime = tmp_path / "app_bundle"
    (runtime / "portable-data").mkdir(parents=True)

    resolved = resolve_app_data_dir(
        runtime_root=runtime,
        brand=_sample_brand(),
        env={},
        platform="win32",
    )
    assert resolved == (runtime / "portable-data").resolve()


def test_app_data_and_workspace_source_repo_dev_mode(tmp_path: Path) -> None:
    repo = tmp_path / "opensolen_repo"
    (repo / "backend" / "app").mkdir(parents=True)
    (repo / "backend" / "app" / "main.py").write_text("# stub\n", encoding="utf-8")

    assert is_source_repo_root(repo) is True
    assert resolve_app_data_dir(
        runtime_root=repo,
        brand=_sample_brand(),
        env={},
        platform="win32",
    ) == (repo / "data").resolve()
    assert resolve_workspace_dir(
        runtime_root=repo,
        brand=_sample_brand(),
        env={},
        platform="win32",
    ) == (repo / "workspace").resolve()


def test_installed_windows_default_separates_app_data_and_workspace(tmp_path: Path) -> None:
    installed_root = tmp_path / "ProgramFiles" / "OpenSolen"
    installed_root.mkdir(parents=True)
    local_app_data = tmp_path / "AppData" / "Local"
    user_profile = tmp_path / "Users" / "Alex"

    env = {
        "LOCALAPPDATA": str(local_app_data),
        "USERPROFILE": str(user_profile),
    }
    app_data = resolve_app_data_dir(
        runtime_root=installed_root,
        brand=_sample_brand(),
        env=env,
        platform="win32",
    )
    workspace = resolve_workspace_dir(
        runtime_root=installed_root,
        brand=_sample_brand(),
        env=env,
        platform="win32",
    )

    assert app_data == (local_app_data / "OpenSolen").resolve()
    assert workspace == (user_profile / "Documents" / "OpenSolen Workspace").resolve()
    assert app_data != workspace
    assert app_data not in workspace.parents
    assert workspace not in app_data.parents


def test_installed_linux_default_uses_xdg_and_documents(tmp_path: Path) -> None:
    installed_root = tmp_path / "opt" / "opensolen"
    installed_root.mkdir(parents=True)
    xdg_data = tmp_path / "xdg_data"
    home_dir = tmp_path / "home" / "alex"

    env = {"XDG_DATA_HOME": str(xdg_data), "HOME": str(home_dir)}
    app_data = resolve_app_data_dir(
        runtime_root=installed_root,
        brand=_sample_brand(),
        env=env,
        platform="linux",
    )
    workspace = resolve_workspace_dir(
        runtime_root=installed_root,
        brand=_sample_brand(),
        env=env,
        platform="linux",
    )

    assert app_data == (xdg_data / "opensolen").resolve()
    assert workspace == (home_dir / "Documents" / "OpenSolen Workspace").resolve()


def test_workspace_env_override_respects_custom_brand_prefix(tmp_path: Path) -> None:
    installed_root = tmp_path / "opt" / "solstice"
    installed_root.mkdir(parents=True)
    custom_ws = tmp_path / "my_projects"

    brand = _sample_brand(
        env_prefix="SOLSTICE",
        slug="solstice",
        app_data_dir_name="Solstice",
        workspace_dir_name="Solstice Workspace",
    )
    resolved = resolve_workspace_dir(
        runtime_root=installed_root,
        brand=brand,
        env={"SOLSTICE_WORKSPACE_DIR": str(custom_ws)},
        platform="win32",
    )
    assert resolved == custom_ws.resolve()


def test_settings_derives_subpaths_from_opensolen_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom_data = tmp_path / "custom_data"
    custom_ws = tmp_path / "custom_workspace"

    monkeypatch.setenv("OPENSOLEN_DATA_DIR", str(custom_data))
    monkeypatch.setenv("OPENSOLEN_WORKSPACE_DIR", str(custom_ws))
    for key in ("OPENSOLEN_DB_PATH", "BASIC_MEMORY_DIR", "OPENSOLEN_UPLOADS_DIR", "OPENSOLEN_VECTOR_DB_DIR", "TTS_MODELS_DIR"):
        monkeypatch.delenv(key, raising=False)

    cfg = Settings(_env_file=None)
    assert cfg.app_data_path == custom_data.resolve()
    assert cfg.database_path == (custom_data / "opensolen.db").resolve()
    assert cfg.basic_memory_path == (custom_data / "basic-memory").resolve()
    assert cfg.uploads_path == (custom_data / "uploads").resolve()
    assert cfg.vector_db_path == (custom_data / "vector_db").resolve()
    assert cfg.tts_models_path == (custom_data / "tts_models").resolve()
    assert cfg.workspace_path == custom_ws.resolve()


def test_opensolen_db_and_env_override_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom_data = tmp_path / "opensolen_v2_data"
    custom_data.mkdir(parents=True)
    expected_db = custom_data / "opensolen.db"
    expected_db.write_bytes(b"SQLite format 3\x00")

    monkeypatch.delenv("OPENSOLEN_DB_PATH", raising=False)
    monkeypatch.setenv("OPENSOLEN_DATA_DIR", str(custom_data))

    cfg = Settings(_env_file=None)
    assert cfg.app_data_path == custom_data.resolve()
    assert cfg.database_path == expected_db.resolve()
