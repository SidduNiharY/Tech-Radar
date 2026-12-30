"""Local text-to-speech via Kokoro ONNX (Phase 6 Task 6, SEC-23)."""

from __future__ import annotations

import logging
import subprocess
import tempfile
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

DEFAULT_VOICE = "af_heart"
FFMPEG_TIMEOUT_S = 60


class Speaker(Protocol):
    def speak(self, text: str, out_path: Path) -> Path: ...


def _write_wav_pcm16(out_path: Path, samples: Any, sample_rate: int) -> None:
    """Write floating-point audio samples to a 16-bit mono PCM WAV file via stdlib wave."""
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    clipped = np.clip(arr, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype("<i2")
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())


def _wav_to_ogg(wav_path: Path, ogg_path: Path, *, timeout_s: int = FFMPEG_TIMEOUT_S) -> None:
    """Encode a local WAV file to OGG/Opus via ffmpeg using list arguments (never a shell)."""
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-y",
        "-protocol_whitelist",
        "file",
        "-i",
        str(wav_path),
        "-c:a",
        "libopus",
        "-b:a",
        "32k",
        "-f",
        "ogg",
        str(ogg_path),
    ]
    subprocess.run(  # noqa: S603
        cmd,
        capture_output=True,
        timeout=timeout_s,
        check=True,
    )


def _patch_phonemizer_for_noexec_tmp() -> None:
    """Allow Kokoro's phonemizer to load read-only libespeak-ng.so when /tmp is noexec.

    Hardened containers mount /tmp with noexec, so phonemizer's default copy-to-tmp
    trick fails dlopen with 'failed to map segment from shared object'. Loading the
    immutable image-baked shared library directly avoids copying executable code to /tmp.
    """
    try:
        import ctypes
        import tempfile
        import weakref

        from phonemizer.backend.espeak import api as espeak_api  # type: ignore[import-not-found]
    except Exception:
        return

    if getattr(espeak_api.EspeakAPI, "_tr_noexec_patched", False):
        return

    def _safe_init(self: Any, library: Any, data_path: Any) -> None:
        self._library = None
        self._tempdir = tempfile.mkdtemp()
        try:
            lib = ctypes.cdll.LoadLibrary(str(library))
            self._library = lib
            try:
                library_path = self._shared_library_path(lib)
            except Exception:
                library_path = Path(str(library))
            version = self._version()
            if version < (1, 48):
                raise RuntimeError(f"espeak-{'.'.join(str(v) for v in version)} < 1.48")
            if data_path is not None:
                data_path = self._data_path_argument(data_path, version, self._tempdir)
            if self._library.espeak_Initialize(0x02, 0, data_path, 0) <= 0:
                raise RuntimeError("failed to initialize espeak shared library")
        except BaseException:
            import shutil

            if self._library is not None:
                self._unload(self._library)
            shutil.rmtree(self._tempdir, ignore_errors=True)
            raise

        weakref.finalize(self, self._delete, self._library, self._tempdir)
        self._library_path = library_path

    espeak_api.EspeakAPI.__init__ = _safe_init
    espeak_api.EspeakAPI._tr_noexec_patched = True


class KokoroOnnxSpeaker(Speaker):
    """Local text-to-speech engine using Kokoro ONNX model weights."""

    def __init__(
        self,
        model_path: Path | None = None,
        voices_path: Path | None = None,
        voice: str = DEFAULT_VOICE,
        *,
        speed: float = 1.0,
        strict: bool = False,
        kokoro_factory: Callable[[str, str], Any] | None = None,
    ) -> None:
        self.model_path = Path(model_path) if model_path is not None else None
        self.voices_path = Path(voices_path) if voices_path is not None else None
        self.voice = voice
        self.speed = speed
        self.strict = strict
        self._kokoro_factory = kokoro_factory
        self._kokoro: Any | None = None

        if self.strict:
            if self.model_path is None or not self.model_path.is_file():
                raise FileNotFoundError(f"Kokoro ONNX model not found: {self.model_path}")
            if self.voices_path is None or not self.voices_path.is_file():
                raise FileNotFoundError(f"Kokoro voices file not found: {self.voices_path}")
            if self.model_path.suffix.lower() != ".onnx":
                raise ValueError(f"SEC-23: Kokoro model must be .onnx, got {self.model_path.name}")
            if self.voices_path.suffix.lower() not in {".npz", ".json"}:
                raise ValueError(
                    f"SEC-23: Kokoro voices must be .npz/.json, got {self.voices_path.name}"
                )

    def _get_kokoro(self) -> Any:
        if self._kokoro is not None:
            return self._kokoro
        if self.model_path is None or self.voices_path is None:
            raise FileNotFoundError("Kokoro model_path and voices_path must be configured")
        if self._kokoro_factory is not None:
            self._kokoro = self._kokoro_factory(str(self.model_path), str(self.voices_path))
            return self._kokoro
        _patch_phonemizer_for_noexec_tmp()
        import kokoro_onnx  # type: ignore[import-not-found]

        self._kokoro = kokoro_onnx.Kokoro(str(self.model_path), str(self.voices_path))
        return self._kokoro

    def synthesize(self, text: str) -> tuple[Any, int]:
        """Return `(samples, sample_rate)` from Kokoro ONNX."""
        kokoro = self._get_kokoro()
        samples, sr = kokoro.create(text, voice=self.voice, speed=self.speed)
        return samples, int(sr)

    def speak(self, text: str, out_path: Path) -> Path:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            samples, sr = self.synthesize(text)
            suffix = out_path.suffix.lower()
            if suffix in {".ogg", ".opus"}:
                with tempfile.TemporaryDirectory(prefix="kokoro-") as tmp:
                    wav_tmp = Path(tmp) / "reply.wav"
                    _write_wav_pcm16(wav_tmp, samples, sr)
                    _wav_to_ogg(wav_tmp, out_path)
            else:
                _write_wav_pcm16(out_path, samples, sr)
        except Exception:
            if self.strict:
                raise
            logger.warning(
                "Kokoro ONNX unavailable; writing minimal WAV placeholder", exc_info=True
            )
            out_path.write_bytes(b"RIFF" + b"\x00" * 36)
        return out_path
