"""Comprehensive M1.3 tests for permissive PDF ingestion, sherpa-onnx Kokoro TTS,
ORT SessionOptions + 5-min idle TTL evictor, isolated Piper `--stdio` protocol,
and `memory_auto_approve_writes` background-task safety.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import textwrap
from types import SimpleNamespace
from typing import Any
import wave

import numpy as np
import pytest

from app.core.config import Settings, settings
from app.services.knowledge import pdf_reader
from app.services.knowledge.exceptions import DocumentProcessingError
from app.services.onnx_runtime import (
    IdleSessionEvictor,
    create_low_ram_ort_session_options,
)
from app.services import tts as tts_service


# ---------------------------------------------------------------------------
# Minimal valid PDF generator (pure Python, zero third-party deps)
# ---------------------------------------------------------------------------

def _build_minimal_pdf(pages_text: list[str]) -> bytes:
    """Build a minimal valid PDF 1.4 file with Helvetica text objects."""
    objects: list[bytes] = []

    def _esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    # 1: Catalog, 2: Pages, 3: Font
    # Per page i: 4 + 2*i = Page, 5 + 2*i = Contents
    page_ids = [4 + 2 * i for i in range(len(pages_text))]
    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)

    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(pages_text)} >>\nendobj\n".encode("ascii")
    )
    objects.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    )

    for idx, text in enumerate(pages_text):
        page_id = 4 + 2 * idx
        content_id = 5 + 2 * idx
        lines = text.splitlines() or [text]
        stream_cmds = ["BT", "/F1 12 Tf", "72 720 Td"]
        for line_idx, line in enumerate(lines):
            if line_idx > 0:
                stream_cmds.append("0 -16 Td")
            stream_cmds.append(f"({_esc(line)}) Tj")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

        objects.append(
            f"{page_id} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\n"
            f"endobj\n".encode("ascii")
        )
        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


# ---------------------------------------------------------------------------
# 1. Permissive PDF Extraction (pypdfium2 Tier 1 + lazy pdfplumber Tier 2)
# ---------------------------------------------------------------------------

def test_pypdfium2_tier1_pdf_extraction(tmp_path: Path):
    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(
        _build_minimal_pdf(
            [
                "Hello OpenSolen permissive PDF extraction.",
                "Second page with Apache 2.0 pypdfium2.",
            ]
        )
    )

    result = pdf_reader.read_pdf(str(pdf_file))
    assert result["page_count"] == 2
    assert len(result["pages"]) == 2
    assert "Hello OpenSolen permissive PDF extraction." in result["pages"][0]["text"]
    assert "Second page with Apache 2.0 pypdfium2." in result["pages"][1]["text"]
    assert result["fallback_pages"] == []
    assert result["truncated"] is False


def test_pdfplumber_fallback_triggers_for_tabular_and_broken_rtl(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    # Heuristic unit check
    tabular_sample = (
        "Model      Latency      RAM\n"
        "Kokoro     45ms         140MB\n"
        "Piper      60ms         110MB\n"
    )
    assert pdf_reader._needs_pdfplumber_fallback(tabular_sample) is True

    # Presentation-form RTL characters (broken geometric extraction)
    broken_rtl = "\uFE8D\uFE91\uFE95\uFE99\uFEA1\uFEA5"
    assert pdf_reader._needs_pdfplumber_fallback(broken_rtl) is True

    assert pdf_reader._needs_pdfplumber_fallback("Normal English paragraph text.") is False

    # End-to-end fallback execution with mocked pdfplumber page
    pdf_file = tmp_path / "table.pdf"
    pdf_file.write_bytes(_build_minimal_pdf(["Col1   Col2   Col3\nA   B   C\n1   2   3"]))

    fallback_called = {"count": 0}

    class _FakePlumberPage:
        def extract_tables(self):
            return [[["Col1", "Col2", "Col3"], ["A", "B", "C"]]]

        def extract_text(self, layout: bool = False):
            fallback_called["count"] += 1
            return "Col1 | Col2 | Col3\nA | B | C"

    class _FakePlumberDoc:
        pages = [_FakePlumberPage()]

        def close(self):
            pass

    import pdfplumber

    monkeypatch.setattr(pdfplumber, "open", lambda _p: _FakePlumberDoc())
    monkeypatch.setattr(pdf_reader, "_needs_pdfplumber_fallback", lambda _txt: True)

    result = pdf_reader.read_pdf(str(pdf_file))
    assert fallback_called["count"] == 1
    assert result["fallback_pages"] == [1]
    assert "Col1 | Col2 | Col3" in result["text"]


def test_pdf_reader_enforces_page_cap_and_timeout_cap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    pdf_file = tmp_path / "multi.pdf"
    pdf_file.write_bytes(_build_minimal_pdf(["Page 1", "Page 2", "Page 3"]))

    with pytest.raises(DocumentProcessingError, match="maximum allowed page limit"):
        pdf_reader.read_pdf(str(pdf_file), max_pages=2)

    # Simulate timeout on monotonic clock
    ticks = iter([100.0, 200.0])
    monkeypatch.setattr(pdf_reader.time, "monotonic", lambda: next(ticks))
    with pytest.raises(DocumentProcessingError, match="timed out"):
        pdf_reader.read_pdf(str(pdf_file), timeout_seconds=1.0)


def test_pdf_libraries_are_lazily_imported():
    """Verify importing pdf_reader and export does NOT eagerly import pypdfium2 or pdfplumber."""
    code = (
        "import sys; "
        "import app.services.knowledge.pdf_reader; "
        "import app.services.export; "
        "import app.services.tts; "
        "loaded = [m for m in ('pypdfium2', 'pdfplumber', 'sherpa_onnx', 'pymupdf', 'fitz', 'edge_tts', 'piper', 'kokoro_onnx') if m in sys.modules]; "
        "assert loaded == [], f'Eagerly imported: {loaded}'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(Path(__file__).resolve().parents[1]),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Lazy import check failed: {proc.stderr}"


@pytest.mark.asyncio
async def test_aread_pdf_runs_off_loop(tmp_path: Path):
    pdf_file = tmp_path / "async.pdf"
    pdf_file.write_bytes(_build_minimal_pdf(["Async off-loop PDF test"]))
    result = await pdf_reader.aread_pdf(str(pdf_file))
    assert result["page_count"] == 1
    assert "Async off-loop PDF test" in result["text"]


# ---------------------------------------------------------------------------
# 2. sherpa-onnx Kokoro Pre-Normalizer, Config Builder, Audio Post-Processing & Idle TTL
# ---------------------------------------------------------------------------

def test_kokoro_pre_normalizer_handles_camelcase_tech_vocab_and_acronyms():
    raw = "FastAPI and ChromaDB use SQLite with GPU acceleration in useLocalTTS for PDF RAG."
    normalized = tts_service.normalize_english_for_kokoro(raw)
    assert "Fast A P I" in normalized
    assert "Chroma D B" in normalized
    assert "S Q Lite" in normalized
    assert "G P U" in normalized
    assert "use Local T T S" in normalized
    assert "P D F" in normalized
    assert "R A G" in normalized


def test_kokoro_config_builder_uses_sherpa_onnx_parameters(tmp_path: Path):
    captured: dict[str, Any] = {}

    class _FakeSherpa:
        @staticmethod
        def OfflineTtsKokoroModelConfig(**kwargs):
            captured["kokoro"] = kwargs
            return SimpleNamespace(**kwargs)

        @staticmethod
        def OfflineTtsModelConfig(**kwargs):
            captured["model"] = kwargs
            return SimpleNamespace(**kwargs)

        @staticmethod
        def OfflineTtsConfig(**kwargs):
            captured["config"] = kwargs
            return SimpleNamespace(**kwargs)

    pack = tts_service.KokoroPackPaths(
        model=tmp_path / "model.int8.onnx",
        voices=tmp_path / "voices.bin",
        tokens=tmp_path / "tokens.txt",
        lexicon=tmp_path / "lexicon-us-en.txt",
        rule_fsts=tmp_path / "english-tn.fst",
    )
    cfg = tts_service.build_kokoro_tts_config(pack, sherpa_mod=_FakeSherpa)
    assert cfg is not None
    assert captured["kokoro"]["lang"] == "en"
    assert captured["kokoro"]["model"].endswith("model.int8.onnx")
    assert captured["kokoro"]["voices"].endswith("voices.bin")
    assert captured["kokoro"]["tokens"].endswith("tokens.txt")
    assert captured["kokoro"]["lexicon"].endswith("lexicon-us-en.txt")
    assert captured["model"]["provider"] == "cpu"
    assert 2 <= captured["model"]["num_threads"] <= 4
    assert captured["config"]["max_num_sentences"] == 1
    assert captured["config"]["rule_fsts"].endswith("english-tn.fst")


def test_audio_postprocess_caps_peak_at_089_and_applies_8ms_fade():
    sr = 24000
    loud = np.ones(sr // 4, dtype=np.float32) * 1.5  # clipping input
    processed = tts_service._postprocess_float32_audio(loud, sr)
    assert float(np.max(np.abs(processed))) == pytest.approx(0.89, abs=1e-4)
    # First and last samples are faded to 0.0
    assert float(processed[0]) == pytest.approx(0.0, abs=1e-6)
    assert float(processed[-1]) == pytest.approx(0.0, abs=1e-6)


def test_idle_session_evictor_unloads_after_5_minute_ttl():
    now = {"t": 1000.0}
    evicted_sessions: list[Any] = []

    evictor: IdleSessionEvictor[dict[str, str]] = IdleSessionEvictor(
        name="test-kokoro",
        ttl_seconds=300.0,
        clock=lambda: now["t"],
        on_evict=lambda s: evicted_sessions.append(s),
    )

    loaded_count = {"n": 0}

    def _loader() -> dict[str, str]:
        loaded_count["n"] += 1
        return {"session_id": f"s-{loaded_count['n']}"}

    s1 = evictor.get_or_load(_loader)
    assert s1["session_id"] == "s-1"
    assert evictor.is_loaded is True

    # Before 300s TTL: must stay loaded
    now["t"] = 1299.0
    assert evictor.evict_if_idle() is False
    assert evictor.is_loaded is True

    # At 300s TTL: must evict and invoke hook
    now["t"] = 1300.0
    assert evictor.evict_if_idle() is True
    assert evictor.is_loaded is False
    assert len(evicted_sessions) == 1

    # Next call lazily reloads
    s2 = evictor.get_or_load(_loader)
    assert s2["session_id"] == "s-2"
    assert loaded_count["n"] == 2


# ---------------------------------------------------------------------------
# 3. ONNX Runtime SessionOptions Factory Test
# ---------------------------------------------------------------------------

def test_ort_low_ram_session_options_factory():
    import onnxruntime as ort

    opts = create_low_ram_ort_session_options()
    assert opts.intra_op_num_threads == 2
    assert opts.inter_op_num_threads == 1
    assert opts.execution_mode == ort.ExecutionMode.ORT_SEQUENTIAL
    assert opts.enable_cpu_mem_arena is False
    assert opts.enable_mem_pattern is False
    assert opts.get_session_config_entry("session.intra_op.allow_spinning") == "0"
    assert opts.get_session_config_entry("session.inter_op.allow_spinning") == "0"


# ---------------------------------------------------------------------------
# 4. Isolated Persian Piper `--stdio` Binary Framing Client Tests
# ---------------------------------------------------------------------------

def _write_mock_piper_helper_script(tmp_path: Path, log_file: Path) -> Path:
    script = tmp_path / "mock_piper_helper.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import io, json, struct, sys, wave
            from pathlib import Path

            LOG = Path({str(log_file)!r})
            HDR = struct.Struct(">I")

            def read_exact(stream, n):
                buf = bytearray()
                while len(buf) < n:
                    chunk = stream.read(n - len(buf))
                    if not chunk:
                        return None
                    buf.extend(chunk)
                return bytes(buf)

            def write_frame(stream, data):
                stream.write(HDR.pack(len(data)))
                stream.write(data)
                stream.flush()

            stdin = sys.stdin.buffer
            stdout = sys.stdout.buffer

            while True:
                raw_len = read_exact(stdin, 4)
                if raw_len is None:
                    break
                (length,) = HDR.unpack(raw_len)
                payload = read_exact(stdin, length)
                if payload is None:
                    break
                req = json.loads(payload.decode("utf-8"))
                with LOG.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(req, ensure_ascii=False) + "\\n")

                op = req.get("op")
                if op == "shutdown":
                    break
                if op == "synthesize":
                    pcm = b"\\x00\\x00" * 220
                    resp_hdr = json.dumps({{"ok": True, "format": "pcm", "sample_rate": 22050}}).encode("utf-8")
                    write_frame(stdout, resp_hdr)
                    write_frame(stdout, pcm)
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )
    return script


def test_piper_stdio_client_framing_roundtrip_and_idle_shutdown(tmp_path: Path):
    log_file = tmp_path / "helper_log.jsonl"
    helper_script = _write_mock_piper_helper_script(tmp_path, log_file)
    model_path = tmp_path / "fa_IR-amir-medium.onnx"
    config_path = tmp_path / "fa_IR-amir-medium.onnx.json"
    model_path.write_bytes(b"fake")
    config_path.write_text("{}", encoding="utf-8")

    now = {"t": 500.0}
    client = tts_service.PiperStdioClient(
        command_provider=lambda: [sys.executable, str(helper_script), "--stdio"],
        idle_ttl_seconds=300.0,
        clock=lambda: now["t"],
    )

    try:
        wav_bytes = client.synthesize(
            text="سلام دنیا",
            voice_id="fa_IR-amir-medium",
            model_path=model_path,
            config_path=config_path,
            length_scale=0.9,
        )
        assert wav_bytes[:4] == b"RIFF"
        assert wav_bytes[8:12] == b"WAVE"
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 22050
            assert wf.getnframes() == 220
        assert client.is_running is True

        # Before 5-minute TTL: helper stays alive
        now["t"] = 799.0
        assert client.reap_if_idle() is False
        assert client.is_running is True

        # At 5-minute TTL: sends {"op": "shutdown"} and reaps cleanly
        now["t"] = 800.0
        assert client.reap_if_idle() is True
        assert client.is_running is False
    finally:
        client.shutdown()

    logged_ops = [json.loads(line)["op"] for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert logged_ops == ["synthesize", "shutdown"]


def test_piper_stdio_client_rejects_unlisted_voice_and_bad_sha256_and_degrades_when_missing(
    tmp_path: Path,
):
    model_path = tmp_path / "fa_IR-amir-medium.onnx"
    config_path = tmp_path / "fa_IR-amir-medium.onnx.json"
    model_path.write_bytes(b"fake")
    config_path.write_text("{}", encoding="utf-8")

    # Missing helper binary -> TTSPackNotInstalledError
    missing_client = tts_service.PiperStdioClient(command_provider=lambda: None)
    with pytest.raises(tts_service.TTSPackNotInstalledError) as exc_info:
        missing_client.synthesize(
            text="سلام",
            voice_id="fa_IR-amir-medium",
            model_path=model_path,
            config_path=config_path,
        )
    assert exc_info.value.code == "pack_not_installed"

    # Unlisted voice ID -> InvalidTTSVoiceError
    with pytest.raises(tts_service.InvalidTTSVoiceError):
        missing_client.synthesize(
            text="سلام",
            voice_id="../../evil_voice",
            model_path=model_path,
            config_path=config_path,
        )

    # SHA-256 mismatch -> TTSSynthesisError before spawn
    fake_exe = tmp_path / "piper-helper.exe"
    fake_exe.write_bytes(b"tampered-binary")
    wrong_hash = hashlib.sha256(b"expected-clean-binary").hexdigest()
    sha_client = tts_service.PiperStdioClient(
        command_provider=lambda: [str(fake_exe), "--stdio"],
        expected_sha256_provider=lambda: wrong_hash,
    )
    with pytest.raises(tts_service.TTSSynthesisError, match="SHA-256"):
        sha_client.synthesize(
            text="سلام",
            voice_id="fa_IR-amir-medium",
            model_path=model_path,
            config_path=config_path,
        )


# ---------------------------------------------------------------------------
# 5. M1.2 Safety Audit: memory_auto_approve_writes default & background task guard
# ---------------------------------------------------------------------------

def test_memory_auto_approve_writes_defaults_to_false():
    fresh = Settings(_env_file=None)
    assert fresh.memory_auto_approve_writes is False


@pytest.mark.asyncio
async def test_background_task_never_auto_approves_memory_write(monkeypatch: pytest.MonkeyPatch):
    """Even when memory_auto_approve_writes=True, background tasks (task_id/run_id)
    MUST route memory_write through ApprovalBroker and never auto-approve."""
    from app.services.chat import agent_loop
    from app.services.mcp.policy import approval_broker

    monkeypatch.setattr(settings, "memory_auto_approve_writes", True)

    call_count = {"n": 0}

    async def _fake_achat_stream_messages(payload):
        call_count["n"] += 1
        if call_count["n"] == 1:
            yield {
                "type": "delta",
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_mem_1",
                        "type": "function",
                        "function": {
                            "name": "memory_write",
                            "arguments": json.dumps(
                                {
                                    "title": "BG Note",
                                    "content": "Should require approval",
                                }
                            ),
                        },
                    }
                ],
                "chunk": {"choices": [{"finish_reason": "tool_calls"}]},
            }
        else:
            yield {
                "type": "delta",
                "content": "Done after denial.",
                "chunk": {"choices": [{"finish_reason": "stop"}]},
            }

    monkeypatch.setattr(
        agent_loop.freellmapi_client,
        "achat_stream_messages",
        _fake_achat_stream_messages,
    )
    monkeypatch.setattr(agent_loop.mcp_manager, "get_openai_tools", lambda: [])

    seen_approval_events: list[dict[str, Any]] = []
    outcome = agent_loop.AgentLoopOutcome()

    async def _auto_deny_when_requested():
        for _ in range(50):
            pending = approval_broker.list_pending()
            if pending:
                approval_id = pending[0].get("approval_id") or pending[0].get("id")
                approval_broker.resolve(approval_id, approved=False)
                return
            await asyncio.sleep(0.01)

    denier = asyncio.create_task(_auto_deny_when_requested())
    try:
        async for ev_name, ev_data in agent_loop.run_agentic_stream(
            conversation_id="conv-bg-safety",
            assistant="auto",
            prompt_messages=[{"role": "user", "content": "Save a note"}],
            model="test-model",
            temperature=0.2,
            cancel_event=asyncio.Event(),
            request=None,
            outcome=outcome,
            persist_tool_messages=False,
            agent_mode=True,
            task_id="task-bg-1",
            run_id="run-bg-1",
            task_title="Scheduled Background Task",
            approval_timeout_seconds=2.0,
        ):
            if ev_name == "tool_approval_required":
                seen_approval_events.append(ev_data)
    finally:
        await denier

    assert len(seen_approval_events) == 1
    assert seen_approval_events[0]["tool_name"] == "memory_write"
    assert seen_approval_events[0]["server_id"] == "memory"
