"""
One-command offline neural TTS voice pack downloader for OpenSolen v2.0 (M1.3).

Downloads permissive ONNX voice packs into `<repo>/data/tts_models/` (or `--models-dir`):
  - English (sherpa-onnx Kokoro-82M, Apache-2.0):
      Downloads and extracts the official `sherpa-onnx` Kokoro release archive into
      `kokoro/` (`model.int8.onnx` / `model.onnx`, `voices.bin`, `tokens.txt`,
      `lexicon-us-en.txt`, and optional `english-tn.fst`).
  - Persian (optional user-installed Piper voice weights for isolated `piper-helper.exe --stdio`):
      `piper/fa_IR-amir-medium.onnx` + `piper/fa_IR-amir-medium.onnx.json`
      (prints an upfront Hugging Face provenance & MODEL_CARD notice before downloading).

Downloads are idempotent (existing non-empty files are skipped) and atomic
(streamed to a temporary `.part` file, verified non-empty, then renamed).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import sys
import tarfile
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODELS_DIR = REPO_ROOT / "data" / "tts_models"

# Official sherpa-onnx Kokoro release archive (Apache-2.0)
SHERPA_KOKORO_ARCHIVE_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-en-v0_19.tar.bz2"
)
SHERPA_TTS_RELEASES_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models"
)

PIPER_URL_FORMAT = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
    "{lang_family}/{lang_code}/{voice_name}/{voice_quality}/"
    "{lang_code}-{voice_name}-{voice_quality}{extension}?download=true"
)
PIPER_MODEL_CARD_URL = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
    "fa/fa_IR/amir/medium/MODEL_CARD"
)

PERSIAN_PIPER_PROVENANCE_NOTICE = (
    "NOTICE — Optional Persian Piper Voice Pack (External Provenance):\n"
    "  Source: Hugging Face `rhasspy/piper-voices` (fa_IR-amir-medium)\n"
    f"  Model Card & License: {PIPER_MODEL_CARD_URL}\n"
    "  Isolation: OpenSolen never imports piper-tts or espeak-ng in-process. Persian neural TTS\n"
    "             runs strictly via an optional user-installed `piper-helper.exe --stdio`\n"
    "             subprocess over binary stdin/stdout pipes (falling back to browser\n"
    "             speechSynthesis when not installed).\n"
)


@dataclass(frozen=True)
class ModelArtifact:
    label: str
    relative_path: str
    url: str
    extract_to_dir: str | None = None


def build_artifact_list(
    *,
    en_only: bool = False,
    fa_only: bool = False,
) -> list[ModelArtifact]:
    artifacts: list[ModelArtifact] = []
    if not fa_only:
        artifacts.append(
            ModelArtifact(
                label="sherpa-onnx Kokoro English pack (kokoro-en-v0_19.tar.bz2)",
                relative_path="kokoro/kokoro-en-v0_19.tar.bz2",
                url=SHERPA_KOKORO_ARCHIVE_URL,
                extract_to_dir="kokoro",
            )
        )
    if not en_only:
        fa_onnx_url = PIPER_URL_FORMAT.format(
            lang_family="fa",
            lang_code="fa_IR",
            voice_name="amir",
            voice_quality="medium",
            extension=".onnx",
        )
        fa_json_url = PIPER_URL_FORMAT.format(
            lang_family="fa",
            lang_code="fa_IR",
            voice_name="amir",
            voice_quality="medium",
            extension=".onnx.json",
        )
        artifacts.extend(
            [
                ModelArtifact(
                    label="Optional Piper Persian voice model (fa_IR-amir-medium.onnx)",
                    relative_path="piper/fa_IR-amir-medium.onnx",
                    url=fa_onnx_url,
                ),
                ModelArtifact(
                    label="Optional Piper Persian voice config (fa_IR-amir-medium.onnx.json)",
                    relative_path="piper/fa_IR-amir-medium.onnx.json",
                    url=fa_json_url,
                ),
            ]
        )
    return artifacts


def _format_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def download_file_atomic(url: str, dest: Path, label: str) -> None:
    if dest.is_file() and dest.stat().st_size > 0:
        print(f"[skip] {label} already exists ({_format_mb(dest.stat().st_size)}): {dest}")
        return

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_name(dest.name + ".part")
    if tmp_path.exists():
        tmp_path.unlink(missing_ok=True)

    print(f"[download] {label}")
    print(f"           -> {dest}")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "OpenSolen-TTS-Downloader/2.0"},
    )
    downloaded = 0
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            total_header = resp.headers.get("Content-Length")
            total_bytes = int(total_header) if total_header and total_header.isdigit() else 0
            chunk_size = 256 * 1024
            with tmp_path.open("wb") as out:
                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if total_bytes > 0:
                        pct = min(100.0, (downloaded / total_bytes) * 100.0)
                        print(
                            f"\r           {_format_mb(downloaded)} / {_format_mb(total_bytes)} ({pct:5.1f}%)",
                            end="",
                            flush=True,
                        )
                    else:
                        print(f"\r           {_format_mb(downloaded)}", end="", flush=True)
        print()

        if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            raise RuntimeError(f"Downloaded file is empty: {url}")

        os.replace(tmp_path, dest)
        print(f"[done]     {label} ({_format_mb(dest.stat().st_size)})")
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _extract_kokoro_archive(archive_path: Path, target_dir: Path) -> None:
    """Safely extract Kokoro model files from tar.bz2 into `target_dir` (flattening top folder)."""
    allowed_names = {
        "model.int8.onnx",
        "model.onnx",
        "voices.bin",
        "tokens.txt",
        "lexicon-us-en.txt",
        "english-tn.fst",
    }
    target_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "r:bz2") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            base = Path(member.name).name
            if base not in allowed_names:
                continue
            dest = (target_dir / base).resolve()
            if target_dir.resolve() not in dest.parents:
                continue
            src_fh = tf.extractfile(member)
            if src_fh is None:
                continue
            tmp_path = dest.with_name(dest.name + ".part")
            with src_fh, tmp_path.open("wb") as out_fh:
                shutil.copyfileobj(src_fh, out_fh)
            os.replace(tmp_path, dest)
            print(f"[extract]  {base} -> {dest}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Download offline neural TTS voice packs (sherpa-onnx Kokoro EN + optional Piper FA) for OpenSolen."
    )
    parser.add_argument(
        "--en-only",
        action="store_true",
        help="Download only English sherpa-onnx Kokoro voice pack.",
    )
    parser.add_argument(
        "--fa-only",
        action="store_true",
        help="Download only optional Persian Piper voice weights.",
    )
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=DEFAULT_MODELS_DIR,
        help=f"Target directory for TTS models (default: {DEFAULT_MODELS_DIR}).",
    )
    args = parser.parse_args(argv)

    if args.en_only and args.fa_only:
        parser.error("Cannot combine --en-only and --fa-only.")

    artifacts = build_artifact_list(
        en_only=args.en_only,
        fa_only=args.fa_only,
    )
    models_dir = args.models_dir.resolve()
    print(f"OpenSolen Offline TTS Models Directory: {models_dir}")
    print(f"Official sherpa-onnx TTS releases: {SHERPA_TTS_RELEASES_URL}\n")
    if not args.en_only:
        print(PERSIAN_PIPER_PROVENANCE_NOTICE)

    try:
        for artifact in artifacts:
            dest = models_dir / artifact.relative_path
            download_file_atomic(artifact.url, dest, artifact.label)
            if artifact.extract_to_dir:
                _extract_kokoro_archive(dest, models_dir / artifact.extract_to_dir)
    except KeyboardInterrupt:
        print("\nDownload interrupted by user. Partial files cleaned up.", file=sys.stderr)
        return 130
    except (urllib.error.URLError, OSError, RuntimeError, tarfile.TarError) as exc:
        print(f"\nError downloading TTS models: {exc}", file=sys.stderr)
        return 1

    print("\nAll requested offline TTS voice models are ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
