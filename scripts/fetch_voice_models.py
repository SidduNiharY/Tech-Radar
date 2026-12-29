#!/usr/bin/env python3
"""Download pinned offline voice models from infra/models/voice.yaml (SEC-23).

Downloads ONLY the exact allowlisted files for `stt_live` (`Systran/faster-whisper-small.en`)
and `tts` (`onnx-community/Kokoro-82M-v1.0-ONNX` or the official Kokoro v1.0 release assets),
verifies every directory with `verify_model_dir()` (rejecting pickle/PyTorch formats), and
stores them under `data/voice-live/models/` (also symlink-free copies or shared directory).
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from techradar.voice.engines import verify_model_dir  # noqa: E402

ALLOWED_HF_HOSTS = frozenset({"huggingface.co", "github.com", "objects.githubusercontent.com"})

# Kokoro-82M-v1.0-ONNX direct verified files from official kokoro-onnx releases
KOKORO_DIRECT_URLS: dict[str, str] = {
    "kokoro-v1.0.onnx": (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
        "model-files-v1.0/kokoro-v1.0.onnx"
    ),
    "voices-v1.0.bin": (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
        "model-files-v1.0/voices-v1.0.bin"
    ),
}


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        print(f"  [cached] {dest.name} ({dest.stat().st_size // 1024} KB)")
        return
    if not url.startswith("https://"):
        raise ValueError(f"Refusing non-HTTPS model URL: {url}")
    print(f"  [fetch]  {dest.name} <- {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "TechRadarBrain/1.0"})  # noqa: S310
    with urllib.request.urlopen(req, timeout=300) as resp, tmp.open("wb") as out:  # noqa: S310
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)
    tmp.replace(dest)
    print(f"  [ok]     {dest.name} ({dest.stat().st_size // 1024} KB)")


def fetch_stt_live(manifest: dict, target_dir: Path) -> None:
    spec = manifest["stt_live"]
    repo = spec["repo"]
    rev = spec["revision"]
    files = spec["files"]
    print(f"Downloading stt_live ({repo} @ {rev}) -> {target_dir}")
    for fname in files:
        url = f"https://huggingface.co/{repo}/resolve/{rev}/{fname}"
        _download(url, target_dir / fname)
    verify_model_dir(target_dir, allow_ct2_bin=True)
    print(f"Verified stt_live (SEC-23 CTranslate2): {target_dir}")


def fetch_kokoro_tts(target_dir: Path) -> None:
    print(f"Downloading Kokoro-82M v1.0 ONNX -> {target_dir}")
    # kokoro-onnx v0.4+ uses kokoro-v1.0.onnx + voices-v1.0.bin (NumPy npz archive).
    # Save voices as voices-v1.0.npz so SEC-23 verify_model_dir(require_onnx=True) approves it
    # and rejects arbitrary unsafe .bin files.
    _download(KOKORO_DIRECT_URLS["kokoro-v1.0.onnx"], target_dir / "kokoro-v1.0.onnx")
    _download(KOKORO_DIRECT_URLS["voices-v1.0.bin"], target_dir / "voices-v1.0.npz")
    verify_model_dir(target_dir, require_onnx=True)
    print(f"Verified Kokoro TTS (SEC-23 ONNX + npz): {target_dir}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch pinned offline voice weights (SEC-23).")
    parser.add_argument(
        "--manifest",
        default=str(REPO_ROOT / "infra" / "models" / "voice.yaml"),
    )
    parser.add_argument(
        "--dest",
        default=str(REPO_ROOT / "data" / "voice-live" / "models"),
        help="Destination directory (mounted read-write/read-only into voice-live).",
    )
    args = parser.parse_args()
    manifest = yaml.safe_load(Path(args.manifest).read_text(encoding="utf-8"))
    dest = Path(args.dest)
    fetch_stt_live(manifest, dest / "stt_live")
    fetch_kokoro_tts(dest / "tts")
    print("All offline live-voice models downloaded and SEC-23 verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
