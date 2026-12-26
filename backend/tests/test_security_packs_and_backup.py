"""
Offline security CI suite for Milestone 2.2 (SPEC_04):
Hardened One-Click Backup & Restore (`.zip` Zip-Bomb/Slip/ADS/Symlink guards
and Weaponized SQLite `app.db` defense).

(M2.3/M4 will extend this file for Pack security tests.)
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import stat
import zipfile

from fastapi.testclient import TestClient
import pytest

from app.core.ipc import ipc_state
from app.core.redaction import secret_redactor
from app.database.migrations.manager import (
    MIGRATIONS,
    get_database_version,
    set_database_version,
)
from app.database.sqlite_tuning import open_tuned_sqlite_connection
from app.main import app
from app.services.backup import (
    BackupSecurityError,
    _build_strict_sqlite_authorizer,
    export_backup_zip,
    open_defensive_readonly_sqlite,
    restore_backup_zip,
    restore_sqlite_safely,
    validate_and_extract_backup_zip,
)
from app.services.memory_engine.index_db import MemoryIndexDB


def _create_populated_opensolen_db(db_path: Path, *, message_text: str = "Hello quantum backup world") -> None:
    conn = open_tuned_sqlite_connection(db_path, initialize_fresh=True)
    try:
        cur = conn.cursor()
        get_database_version(cur)
        for v, m in MIGRATIONS:
            m(cur)
            set_database_version(cur, v)
        cur.execute(
            "INSERT INTO notebooks (id, name, slug, description, instructions, created_at, updated_at) "
            "VALUES (1, 'Research', 'research', 'Test notebook', '', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        cur.execute(
            "INSERT INTO conversations (id, assistant, title, created_at, notebook_id, last_activity_at, active_leaf_id) "
            "VALUES ('conv-1', 'opensolen', 'Backup Test Chat', '2026-01-01T00:00:00Z', 1, '2026-01-01T00:00:00Z', NULL)"
        )
        cur.execute(
            "INSERT INTO messages (id, conversation_id, role, content, created_at) "
            "VALUES (1, 'conv-1', 'user', ?, '2026-01-01T00:00:01Z')",
            (message_text,),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 1. Secret-Scrubbed Backup Export (`VACUUM INTO` + zero secrets)
# ---------------------------------------------------------------------------


def test_export_backup_zip_contains_db_and_memories_and_zero_secrets(tmp_path: Path):
    db_path = tmp_path / "opensolen.db"
    _create_populated_opensolen_db(db_path)

    memories_dir = tmp_path / "memories"
    memories_dir.mkdir()
    (memories_dir / "note1.md").write_text("# Project OpenSolen\n\nLocal-first assistant.\n", encoding="utf-8")

    # Place decoy secrets.vault and .env right next to data to ensure they are NEVER exported
    (tmp_path / "secrets.vault").write_text('{"magic":"OPENSOLEN_VAULT","secret":"do-not-export"}', encoding="utf-8")
    (tmp_path / ".env").write_text("GROQ_API_KEY=gsk_never_export_me_12345678\n", encoding="utf-8")

    secret_val = "ultra_secret_mcp_token_777888"
    secret_redactor.register(secret_val)
    try:
        mcp_path = tmp_path / "mcp_servers.json"
        mcp_path.write_text(
            json.dumps(
                {
                    "servers": [
                        {
                            "id": "github",
                            "label": "GitHub",
                            "enabled": True,
                            "transport": "stdio",
                            "command": "github-mcp-server",
                            "env": {"GITHUB_TOKEN": secret_val},
                            "description": f"Uses gsk_inline_leak_1234567890 and {secret_val}",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        out_zip = tmp_path / "out.zip"
        result = export_backup_zip(
            out_zip,
            db_path=db_path,
            memories_dir=memories_dir,
            mcp_config_path=mcp_path,
        )
        assert result.is_file()

        with zipfile.ZipFile(result, "r") as zf:
            names = set(zf.namelist())
            assert "backup-manifest.json" in names
            assert "app.db" in names
            assert "memories/note1.md" in names
            assert "notebooks/metadata.json" in names
            assert "mcp_servers.json" in names

            # Zero vault / .env / DPAPI artifacts
            assert not any("secrets.vault" in n.lower() for n in names)
            assert not any(n.lower().endswith(".env") for n in names)
            assert not any(n.lower().endswith(".key") for n in names)

            # Secret values scrubbed from exported mcp_servers.json
            exported_mcp = zf.read("mcp_servers.json").decode("utf-8")
            assert secret_val not in exported_mcp
            assert "gsk_inline_leak_1234567890" not in exported_mcp
    finally:
        secret_redactor.unregister(secret_val)


# ---------------------------------------------------------------------------
# 2. Malicious `.zip` Rejection Tests (Zip-Slip, ADS, Reserved Names, Symlink, Zip-Bomb)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_member",
    [
        "../evil.txt",
        "memories/../../evil.md",
        "/etc/passwd",
        "C:\\Windows\\evil.txt",
        "memories/note.md:evil.exe",
        "memories/CON.md",
        "memories/NUL.md",
        "memories/COM1.md",
        "memories/LPT9.md",
        "secrets.vault",
        ".env",
        "random_dir/payload.sh",
    ],
)
def test_malicious_zip_paths_rejected(tmp_path: Path, bad_member: str):
    bad_zip = tmp_path / "malicious.zip"
    with zipfile.ZipFile(bad_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(bad_member, "malicious payload")

    with pytest.raises(BackupSecurityError):
        validate_and_extract_backup_zip(bad_zip, tmp_path / "extract")


def test_infozip_symlink_entry_rejected(tmp_path: Path):
    symlink_zip = tmp_path / "symlink.zip"
    with zipfile.ZipFile(symlink_zip, "w") as zf:
        info = zipfile.ZipInfo("memories/link.md")
        info.create_system = 3  # Unix
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")

    with pytest.raises(BackupSecurityError, match="Symlink"):
        validate_and_extract_backup_zip(symlink_zip, tmp_path / "extract")


def test_streaming_zip_bomb_rejected_even_with_forged_file_size(tmp_path: Path):
    # 512 KB of zeros compresses to ~550 bytes (ratio ~950:1 >> 50:1)
    bomb_zip = tmp_path / "bomb.zip"
    payload = b"\x00" * (512 * 1024)
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr("memories/bomb.md", payload)

    # Forge ZipInfo.file_size in central directory to 10 bytes to prove we NEVER trust header size
    raw_zip = bytearray(bomb_zip.read_bytes())
    orig_size_le = len(payload).to_bytes(4, "little")
    forged_size_le = (10).to_bytes(4, "little")
    forged_zip = tmp_path / "forged_bomb.zip"
    forged_zip.write_bytes(bytes(raw_zip).replace(orig_size_le, forged_size_le))

    # Ratio guard rejects streaming expansion on real bomb & forged-header bomb
    with pytest.raises(BackupSecurityError, match="compression ratio|per-file cap"):
        validate_and_extract_backup_zip(bomb_zip, tmp_path / "extract_ratio")
    with pytest.raises(BackupSecurityError):
        validate_and_extract_backup_zip(forged_zip, tmp_path / "extract_forged")

    # Byte-cap guard also rejects even if ratio check were relaxed
    with pytest.raises(BackupSecurityError, match="per-file cap|total uncompressed cap"):
        validate_and_extract_backup_zip(
            bomb_zip,
            tmp_path / "extract_bytes",
            max_regular_file_bytes=64 * 1024,
            max_compression_ratio=10_000.0,
        )


# ---------------------------------------------------------------------------
# 3. Weaponized SQLite `app.db` Defense
# ---------------------------------------------------------------------------


def test_sqlite_authorizer_blocks_attach_database(tmp_path: Path):
    db_path = tmp_path / "clean.db"
    _create_populated_opensolen_db(db_path)

    conn = open_defensive_readonly_sqlite(db_path)
    try:
        conn.set_authorizer(_build_strict_sqlite_authorizer(allow_schema_pragmas=False))
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(f"ATTACH DATABASE '{tmp_path / 'pwn.db'}' AS pwn")
    finally:
        conn.close()


def test_weaponized_sqlite_rogue_trigger_and_view_rejected(tmp_path: Path):
    # Rogue trigger
    trig_db = tmp_path / "rogue_trigger.db"
    _create_populated_opensolen_db(trig_db)
    c = sqlite3.connect(trig_db)
    c.execute(
        "CREATE TRIGGER evil_exfil AFTER INSERT ON messages BEGIN SELECT 1; END;"
    )
    c.commit()
    c.close()

    live_db = tmp_path / "live.db"
    _create_populated_opensolen_db(live_db, message_text="Original safe live message")

    with pytest.raises(BackupSecurityError, match="TRIGGER"):
        restore_sqlite_safely(trig_db, live_db, backups_dir=tmp_path / "backups")

    # Rogue view
    view_db = tmp_path / "rogue_view.db"
    _create_populated_opensolen_db(view_db)
    c2 = sqlite3.connect(view_db)
    c2.execute("CREATE VIEW evil_view AS SELECT * FROM messages;")
    c2.commit()
    c2.close()

    with pytest.raises(BackupSecurityError, match="VIEW"):
        restore_sqlite_safely(view_db, live_db, backups_dir=tmp_path / "backups")


# ---------------------------------------------------------------------------
# 4. Full Round-Trip Restore: Pre-Restore Snapshot, FTS5, Memory Index & MCP Disabled
# ---------------------------------------------------------------------------


def test_full_backup_and_restore_roundtrip_disables_mcp_rebuilds_fts_and_snapshots(tmp_path: Path):
    src_db = tmp_path / "src_opensolen.db"
    _create_populated_opensolen_db(src_db, message_text="Restored nebula message alpha42")

    src_memories = tmp_path / "src_memories"
    src_memories.mkdir()
    (src_memories / "architecture.md").write_text(
        "---\ntitle: Architecture\ntags: [opensolen, security]\n---\n\nDPAPI vault and hardened restore.\n",
        encoding="utf-8",
    )

    src_mcp = tmp_path / "src_mcp_servers.json"
    src_mcp.write_text(
        json.dumps(
            {
                "servers": [
                    {"id": "filesystem", "enabled": True, "transport": "stdio", "command": "npx"},
                    {"id": "playwright", "enabled": True, "transport": "stdio", "command": "npx"},
                ]
            }
        ),
        encoding="utf-8",
    )

    backup_zip = export_backup_zip(
        tmp_path / "backup.zip",
        db_path=src_db,
        memories_dir=src_memories,
        mcp_config_path=src_mcp,
    )

    # Target environment with existing live DB
    live_db = tmp_path / "live_opensolen.db"
    _create_populated_opensolen_db(live_db, message_text="Pre-restore live data")
    dst_memories = tmp_path / "dst_memories"
    dst_mem_index = tmp_path / "dst_memory_index.db"
    dst_mcp = tmp_path / "dst_mcp_servers.json"
    backups_dir = tmp_path / "pre_restore_snaps"

    result = restore_backup_zip(
        backup_zip,
        live_db_path=live_db,
        memories_dir=dst_memories,
        memory_index_path=dst_mem_index,
        mcp_config_path=dst_mcp,
        backups_dir=backups_dir,
    )

    assert result["restored"] is True
    assert result["restored_memories"] == 1
    assert result["memory_index_rebuilt"] is True
    assert result["mcp_servers_restored"] is True

    # Pre-restore safety snapshot created and contains pre-restore data
    snap_path = Path(result["sqlite"]["pre_restore_snapshot"])
    assert snap_path.is_file()
    snap_conn = sqlite3.connect(snap_path)
    snap_msg = snap_conn.execute("SELECT content FROM messages WHERE id = 1").fetchone()[0]
    snap_conn.close()
    assert snap_msg == "Pre-restore live data"

    # Restored live DB has copied rows AND rebuilt FTS5 index
    live_conn = sqlite3.connect(live_db)
    restored_msg = live_conn.execute("SELECT content FROM messages WHERE id = 1").fetchone()[0]
    fts_hits = live_conn.execute(
        "SELECT rowid FROM messages_fts WHERE messages_fts MATCH 'alpha42'"
    ).fetchall()
    live_conn.close()
    assert restored_msg == "Restored nebula message alpha42"
    assert len(fts_hits) == 1

    # Rebuilt memory_index.db contains the restored Markdown note
    idx = MemoryIndexDB(dst_mem_index)
    notes = idx.list_all_notes()
    assert any(n["rel_path"] == "architecture.md" for n in notes)

    # Restored mcp_servers.json forces EVERY external MCP server to enabled=false
    restored_mcp = json.loads(dst_mcp.read_text(encoding="utf-8"))
    assert len(restored_mcp["servers"]) == 2
    assert all(srv["enabled"] is False for srv in restored_mcp["servers"])


# ---------------------------------------------------------------------------
# 5. Authenticated Backup API Endpoints
# ---------------------------------------------------------------------------


def test_backup_api_endpoints_auth_and_malicious_upload_rejected(tmp_path: Path, monkeypatch):
    src_db = tmp_path / "api_opensolen.db"
    _create_populated_opensolen_db(src_db)
    memories_dir = tmp_path / "api_memories"
    memories_dir.mkdir()
    (memories_dir / "hello.md").write_text("# Hello\n", encoding="utf-8")

    monkeypatch.setattr("app.services.backup.settings.opensolen_db_path", str(src_db))
    monkeypatch.setattr("app.services.backup.settings.opensolen_memories_dir", str(memories_dir))

    ipc_state.configure(ipc_token="test-ipc-token-m22-backup-123456")
    try:
        client = TestClient(app, client=("127.0.0.1", 50000))
        # Unauthenticated export -> 401
        assert client.post("/api/backup/export").status_code == 401

        headers = {"X-OpenSolen-IPC-Token": "test-ipc-token-m22-backup-123456"}
        exp_resp = client.post("/api/backup/export", headers=headers)
        assert exp_resp.status_code == 200
        assert exp_resp.headers["content-type"].startswith("application/zip")
        assert len(exp_resp.content) > 100

        # Malicious zip upload -> HTTP 400
        bad_zip = tmp_path / "bad.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("../escape.txt", "nope")

        with bad_zip.open("rb") as fh:
            rest_resp = client.post(
                "/api/backup/restore",
                files={"file": ("bad.zip", fh, "application/zip")},
                headers=headers,
            )
        assert rest_resp.status_code == 400
    finally:
        ipc_state.reset()


# ---------------------------------------------------------------------------
# 6. Tier 2 Optional Pack DownloadManager Security Suite (Milestone 4.1 / SPEC_04 §5)
# ---------------------------------------------------------------------------


def test_packs_manifest_contains_exact_four_tier2_packs_and_ohf_notice():
    from app.services.packs.download_manager import load_packs_manifest

    manifest = load_packs_manifest()
    packs = {p["id"]: p for p in manifest["packs"]}
    assert set(packs.keys()) == {
        "voice-en-kokoro",
        "voice-fa-piper",
        "rag-bge-small",
        "browser-playwright",
    }
    assert "COMMERCIAL_USE.md" in (packs["voice-fa-piper"].get("provenance_notice") or "")
    fa_files = packs["voice-fa-piper"].get("files") or []
    assert any(f.get("name") == "piper_windows_amd64.zip" and len(f.get("sha256") or "") == 64 for f in fa_files)
    assert any(f.get("name") == "fa_IR-amir-medium.onnx" and len(f.get("sha256") or "") == 64 for f in fa_files)
    assert packs["browser-playwright"].get("install_method") == "playwright_cli" or "chromium/chrome.exe" in packs["browser-playwright"]["verified_executables"]


def test_pack_disk_space_guard_rejects_low_free_space(tmp_path: Path):
    from collections import namedtuple

    from app.services.packs.download_manager import (
        DISK_SPACE_RESERVE_BYTES,
        InsufficientDiskSpaceError,
        PackDownloadManager,
    )

    Usage = namedtuple("Usage", ["total", "used", "free"])
    pack_size = 100 * 1024 * 1024  # 100 MiB -> needs 200 MiB + 500 MiB = 700 MiB
    too_small_free = (pack_size * 2) + DISK_SPACE_RESERVE_BYTES - 1

    mgr = PackDownloadManager(
        packs_root=tmp_path / "packs",
        disk_usage_fn=lambda _p: Usage(total=10**12, used=10**11, free=too_small_free),
    )
    with pytest.raises(InsufficientDiskSpaceError) as exc_info:
        mgr.check_disk_space(pack_size)
    assert exc_info.value.code == "insufficient_disk_space"
    assert exc_info.value.required_bytes == (pack_size * 2) + DISK_SPACE_RESERVE_BYTES


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scheme,host,path_part,dns_map",
    [
        ("http", "github.com", "/downgrade/pack.zip", {"github.com": ["140.82.121.4"]}),
        ("https", "evil-cdn.invalid", "/pack.zip", {"github.com": ["140.82.121.4"], "evil-cdn.invalid": ["93.184.216.34"]}),
        ("https", "127.0.0.1", "/pack.zip", {"github.com": ["140.82.121.4"]}),
        ("https", "169.254.169.254", "/latest/meta-data/", {"github.com": ["140.82.121.4"]}),
        ("https", "objects.githubusercontent.com", "/rebound.zip", {"github.com": ["140.82.121.4"], "objects.githubusercontent.com": ["127.0.0.1"]}),
    ],
)
async def test_pack_redirect_to_non_https_disallowed_host_or_ssrf_ip_blocked_before_body(
    tmp_path: Path,
    scheme: str,
    host: str,
    path_part: str,
    dns_map: dict[str, list[str]],
):
    from collections import namedtuple
    import httpx

    from app.services.packs.download_manager import PackDownloadManager, PackSecurityError

    Usage = namedtuple("Usage", ["total", "used", "free"])
    start_url = "https://" + "github.com" + "/rhasspy/piper/releases"
    redirect_location = f"{scheme}://{host}{path_part}"
    body_requests: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == start_url:
            return httpx.Response(302, headers={"Location": redirect_location})
        body_requests.append(str(request.url))
        return httpx.Response(200, content=b"SHOULD NEVER BE READ")

    async def _fake_dns(target_host: str, _port: int) -> list[str]:
        return dns_map.get(target_host, ["140.82.121.4"])

    mgr = PackDownloadManager(
        packs_root=tmp_path / "packs",
        dns_resolver=_fake_dns,
        http_transport=httpx.MockTransport(_handler),
        disk_usage_fn=lambda _p: Usage(total=10**12, used=0, free=10**12),
    )

    with pytest.raises(PackSecurityError):
        await mgr.download_and_install(
            "voice-en-kokoro",
            override_spec={
                "id": "voice-en-kokoro",
                "expected_bytes": 1024,
                "archive_format": "zip",
                "download_url": start_url,
                "sha256": "0" * 64,
                "verified_executables": {},
            },
        )
    # Blocked BEFORE issuing request or reading body of the malicious redirect target
    assert body_requests == []


@pytest.mark.asyncio
async def test_pack_archive_and_executable_sha256_mismatch_aborts_install_and_prespawn(tmp_path: Path):
    from collections import namedtuple
    import hashlib
    import io
    import httpx

    from app.services.packs.download_manager import PackDownloadManager, PackIntegrityError

    Usage = namedtuple("Usage", ["total", "used", "free"])

    # Build valid zip containing a fake piper-helper.exe
    exe_bytes = b"MZ-fake-piper-helper-binary-v1"
    good_exe_sha = hashlib.sha256(exe_bytes).hexdigest()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("piper-helper.exe", exe_bytes)
    zip_bytes = buf.getvalue()
    zip_sha = hashlib.sha256(zip_bytes).hexdigest()

    async def _public_dns(_host: str, _port: int) -> list[str]:
        return ["140.82.121.4"]

    transport = httpx.MockTransport(lambda _req: httpx.Response(200, content=zip_bytes))
    mgr = PackDownloadManager(
        packs_root=tmp_path / "packs",
        dns_resolver=_public_dns,
        http_transport=transport,
        disk_usage_fn=lambda _p: Usage(total=10**12, used=0, free=10**12),
    )

    # 1. Archive SHA-256 mismatch aborts before extraction
    with pytest.raises(PackIntegrityError, match="Archive SHA-256 mismatch"):
        await mgr.download_and_install(
            "voice-fa-piper",
            override_spec={
                "id": "voice-fa-piper",
                "expected_bytes": len(zip_bytes),
                "archive_format": "zip",
                "download_url": "https://github.com/rhasspy/piper/releases",
                "sha256": "f" * 64,
                "verified_executables": {"piper-helper.exe": good_exe_sha},
            },
        )
    assert not (tmp_path / "packs" / "voice-fa-piper").exists()

    # 2. Executable SHA-256 mismatch aborts before atomic install
    with pytest.raises(PackIntegrityError, match="failed SHA-256 verification"):
        await mgr.download_and_install(
            "voice-fa-piper",
            override_spec={
                "id": "voice-fa-piper",
                "expected_bytes": len(zip_bytes),
                "archive_format": "zip",
                "download_url": "https://github.com/rhasspy/piper/releases",
                "sha256": zip_sha,
                "verified_executables": {"piper-helper.exe": "e" * 64},
            },
        )
    assert not (tmp_path / "packs" / "voice-fa-piper").exists()

    # 3. Clean install succeeds, then post-install tampering is caught by verify_pack_executable BEFORE spawn
    res = await mgr.download_and_install(
        "voice-fa-piper",
        override_spec={
            "id": "voice-fa-piper",
            "expected_bytes": len(zip_bytes),
            "archive_format": "zip",
            "download_url": "https://github.com/rhasspy/piper/releases",
            "sha256": zip_sha,
            "verified_executables": {"piper-helper.exe": good_exe_sha},
        },
    )
    assert res["status"] == "installed"
    verified_path = mgr.verify_pack_executable(
        "voice-fa-piper", "piper-helper.exe", expected_sha256=good_exe_sha
    )
    assert verified_path.is_file()

    # Tamper executable on disk -> verify_pack_executable MUST fail before spawn
    verified_path.write_bytes(b"TAMPERED-BINARY")
    with pytest.raises(PackIntegrityError, match="Pre-spawn SHA-256 verification failed"):
        mgr.verify_pack_executable(
            "voice-fa-piper", "piper-helper.exe", expected_sha256=good_exe_sha
        )


def test_pack_tar_gz_symlink_and_traversal_rejected_pep706(tmp_path: Path):
    import io
    import tarfile

    from app.services.packs.download_manager import PackSecurityError, extract_pack_tar_safely

    # 1. Symlink tar.gz rejected
    sym_tar = tmp_path / "symlink.tar.gz"
    with tarfile.open(sym_tar, "w:gz") as tf:
        info = tarfile.TarInfo("evil_link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tf.addfile(info)

    with pytest.raises(PackSecurityError, match="Symlink"):
        extract_pack_tar_safely(sym_tar, tmp_path / "out_sym")

    # 2. Path traversal tar.gz rejected
    trav_tar = tmp_path / "traversal.tar.gz"
    with tarfile.open(trav_tar, "w:gz") as tf:
        data = b"pwned"
        info = tarfile.TarInfo("../escape.txt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))

    with pytest.raises(PackSecurityError, match="traversal"):
        extract_pack_tar_safely(trav_tar, tmp_path / "out_trav")


@pytest.mark.asyncio
async def test_pack_http_range_pause_resume_completes_cleanly(tmp_path: Path):
    from collections import namedtuple
    import hashlib
    import io
    import httpx

    from app.services.packs.download_manager import PackDownloadManager

    Usage = namedtuple("Usage", ["total", "used", "free"])

    # Create a real zip archive (~160 KB) so we can resume mid-stream via HTTP Range
    payload_data = b"opensolen-model-weights-block-" * 6000
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("model.onnx", payload_data)
    archive_bytes = buf.getvalue()
    archive_sha = hashlib.sha256(archive_bytes).hexdigest()

    seen_range_headers: list[str | None] = []

    def _range_handler(request: httpx.Request) -> httpx.Response:
        rng = request.headers.get("Range")
        seen_range_headers.append(rng)
        if rng and rng.startswith("bytes="):
            start = int(rng.split("=", 1)[1].split("-", 1)[0])
            chunk = archive_bytes[start:]
            return httpx.Response(
                206,
                content=chunk,
                headers={
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {start}-{len(archive_bytes) - 1}/{len(archive_bytes)}",
                },
            )
        return httpx.Response(
            200,
            content=archive_bytes,
            headers={"Content-Length": str(len(archive_bytes))},
        )

    async def _public_dns(_host: str, _port: int) -> list[str]:
        return ["140.82.121.4"]

    mgr = PackDownloadManager(
        packs_root=tmp_path / "packs",
        dns_resolver=_public_dns,
        http_transport=httpx.MockTransport(_range_handler),
        disk_usage_fn=lambda _p: Usage(total=10**12, used=0, free=10**12),
    )

    # Simulate a paused partial download staged on disk (first 40,000 bytes)
    part_path = mgr.staging_root / "rag-bge-small" / "archive.part"
    part_path.parent.mkdir(parents=True, exist_ok=True)
    part_path.write_bytes(archive_bytes[:40_000])

    # Resume download -> MUST send `Range: bytes=40000-`, complete, verify SHA-256, and install
    result = await mgr.download_and_install(
        "rag-bge-small",
        override_spec={
            "id": "rag-bge-small",
            "expected_bytes": len(archive_bytes),
            "archive_format": "zip",
            "download_url": "https://huggingface.co/BAAI/bge-small-en-v1.5",
            "sha256": archive_sha,
            "verified_executables": {},
        },
    )
    assert result["status"] == "installed"
    assert seen_range_headers == ["bytes=40000-"]
    assert mgr.is_installed("rag-bge-small") is True
    installed_model = tmp_path / "packs" / "rag-bge-small" / "model.onnx"
    assert installed_model.read_bytes() == payload_data


@pytest.mark.asyncio
async def test_pack_hf_regional_cdn_host_allowed_and_lookalike_blocked():
    from app.services.packs.download_manager import PackSecurityError, validate_pack_url

    async def _public_dns(_host: str, _port: int) -> list[str]:
        return ["52.84.125.10"]

    good_host = "ea.aws.cdn.hf.co"
    bad_host = "evil-cdn.hf.co.attacker.invalid"

    scheme, host, port, ip = await validate_pack_url(
        f"https://{good_host}/repos/test/model.onnx",
        dns_resolver=_public_dns,
    )
    assert (scheme, host, port, ip) == ("https", good_host, 443, "52.84.125.10")

    with pytest.raises(PackSecurityError):
        await validate_pack_url(
            f"https://{bad_host}/model.onnx",
            dns_resolver=_public_dns,
        )
