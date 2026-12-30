"""Real local voice engines for the `voice-worker` container (Phase 6 Task 2 & 5, SEC-23).

All heavy ML dependencies (`faster_whisper`, `transformers`, `torch`, `kokoro_onnx`, `numpy`)
are imported lazily inside classes and loader functions so worker/api/bot images built without
the `voice` extra can import this module without error.

Security invariants (SEC-23, D24):
- Strict offline loading (`HF_HUB_OFFLINE=1`, `local_files_only=True`, `trust_remote_code=False`).
- Forbidden pickle/PyTorch checkpoint extensions (`.pt`, `.pth`, `.pkl`, `.ckpt`, `.pickle`)
  are rejected before any model loader runs.
- `Wav2Vec2PhonemeModel` loads `.safetensors` weights exclusively (`use_safetensors=True`) and
  rejects `.bin` files.
- `FasterWhisperTranscriber` allows CTranslate2 `model.bin` only alongside `config.json`.
- `load_engines(model_dir)` fails closed with `EnginesNotApproved` when `model_dir` lacks
  verified weights or required packages are not installed, and raises `UnsafeModelWeightsError`
  if forbidden weight formats are discovered.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from techradar.voice.speak import DEFAULT_VOICE, KokoroOnnxSpeaker
from techradar.voice.transcribe import FILLER_PROMPT, Transcript, Word

if TYPE_CHECKING:  # pronounce needs numpy; the worker image may not have it
    from techradar.voice.pronounce import PhonemeModel
    from techradar.voice.speak import Speaker
    from techradar.voice.transcribe import Transcriber

logger = logging.getLogger(__name__)

NOT_SET_UP_TEXT = "Voice analysis isn't set up on this server yet."

FORBIDDEN_WEIGHT_EXTS: frozenset[str] = frozenset({".pt", ".pth", ".pkl", ".ckpt", ".pickle"})
STT_SUBDIRS: tuple[str, ...] = ("stt", "whisper", "faster-whisper")
PHONEME_SUBDIRS: tuple[str, ...] = ("phoneme", "wav2vec2")
TTS_SUBDIRS: tuple[str, ...] = ("tts", "kokoro")


class EnginesNotApproved(RuntimeError):
    """Voice engines are not installed or verified weights are not provisioned."""


class UnsafeModelWeightsError(ValueError):
    """SEC-23: Model directory contains forbidden or unverified weight files."""


@dataclass(frozen=True)
class VoiceEngines:
    transcriber: Transcriber
    phoneme_model: PhonemeModel
    speaker: Speaker


def verify_model_dir(
    model_dir: Path,
    *,
    allow_ct2_bin: bool = False,
    require_safetensors: bool = False,
    require_onnx: bool = False,
) -> None:
    """Fail-closed SEC-23 verification of a local model directory before loading."""
    path = Path(model_dir)
    if path.is_symlink():
        raise UnsafeModelWeightsError(f"SEC-23: symlink model directory rejected: {path}")
    if not path.is_dir():
        raise FileNotFoundError(f"Model directory not found: {path}")

    has_safetensors = False
    has_onnx = False
    has_voices = False

    for entry in path.rglob("*"):
        if entry.is_symlink():
            raise UnsafeModelWeightsError(f"SEC-23: symlink inside model directory: {entry}")
        if not entry.is_file():
            continue
        ext = entry.suffix.lower()
        if ext in FORBIDDEN_WEIGHT_EXTS:
            raise UnsafeModelWeightsError(
                f"SEC-23: forbidden weight format '{ext}' rejected in {entry.name}"
            )
        if ext == ".bin":
            is_ct2 = (
                allow_ct2_bin
                and entry.name == "model.bin"
                and (entry.parent / "config.json").is_file()
            )
            if not is_ct2:
                raise UnsafeModelWeightsError(
                    f"SEC-23: unsafe .bin weight file rejected in {entry.name}; "
                    "use safetensors or verified CTranslate2 model.bin"
                )
        elif ext == ".safetensors":
            has_safetensors = True
        elif ext == ".onnx":
            has_onnx = True
        elif ext in {".npz", ".json"} and "voice" in entry.name.lower():
            has_voices = True

    if allow_ct2_bin:
        if not (path / "config.json").is_file() or not (path / "model.bin").is_file():
            raise FileNotFoundError(
                f"CTranslate2 model directory missing config.json or model.bin: {path}"
            )
    if require_safetensors:
        if not (path / "config.json").is_file():
            raise FileNotFoundError(f"Model directory missing config.json: {path}")
        if not has_safetensors:
            raise FileNotFoundError(f"SEC-23: model directory has no .safetensors weights: {path}")
    if require_onnx:
        if not has_onnx:
            raise FileNotFoundError(f"TTS model directory has no .onnx weights: {path}")
        if not has_voices:
            raise FileNotFoundError(f"TTS model directory has no voices .npz/.json file: {path}")


def _decode_audio_16k_f32(path: Path) -> Any:
    """Decode local WAV (stdlib wave) or other audio (PyAV without legacy kwargs) to 16 kHz f32."""
    import wave

    import numpy as np

    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as wf:
            sr = wf.getframerate()
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if sw == 2:
            arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        elif sw == 4:
            arr = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
        else:
            raise ValueError(f"unsupported WAV sample width: {sw}")
        if ch > 1:
            arr = arr.reshape(-1, ch).mean(axis=1)
        if sr != 16_000 and arr.size > 0:
            out_len = max(1, int(round(arr.size * 16_000 / sr)))
            x_old = np.linspace(0.0, 1.0, num=arr.size, endpoint=False)
            x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
            arr = np.interp(x_new, x_old, arr).astype(np.float32)
        return np.ascontiguousarray(arr, dtype=np.float32)

    import av  # type: ignore[import-not-found]

    resampler = av.AudioResampler(format="flt", layout="mono", rate=16_000)
    chunks: list[Any] = []
    with av.open(str(path), mode="r") as container:
        for frame in container.decode(audio=0):
            resampled = resampler.resample(frame)
            frames = resampled if isinstance(resampled, list) else [resampled]
            for rf in frames:
                chunks.append(rf.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.ascontiguousarray(np.concatenate(chunks), dtype=np.float32)


class FasterWhisperTranscriber:
    """Offline CTranslate2 Whisper transcriber implementing `Transcriber`."""

    def __init__(
        self,
        model_dir: Path,
        device: str = "cuda",
        compute_type: str = "int8_float16",
        *,
        initial_prompt: str = FILLER_PROMPT,
        model_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.model_dir = Path(model_dir)
        verify_model_dir(self.model_dir, allow_ct2_bin=True)
        self.device = device
        self.compute_type = compute_type
        self.initial_prompt = initial_prompt
        self._custom_factory = model_factory is not None
        os.environ["HF_HUB_OFFLINE"] = "1"

        if model_factory is not None:
            self._model = model_factory(
                str(self.model_dir),
                device=device,
                compute_type=compute_type,
                local_files_only=True,
            )
        else:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]

            self._model = WhisperModel(
                str(self.model_dir),
                device=device,
                compute_type=compute_type,
                local_files_only=True,
            )

    def _run_model(self, audio: Any) -> Transcript:
        segments, info = self._model.transcribe(
            audio,
            word_timestamps=True,
            vad_filter=True,
            initial_prompt=self.initial_prompt,
            condition_on_previous_text=False,
        )
        text_parts: list[str] = []
        words: list[Word] = []
        for seg in segments:
            seg_text = str(getattr(seg, "text", "") or "").strip()
            if seg_text:
                text_parts.append(seg_text)
            for w in getattr(seg, "words", None) or ():
                word_text = str(getattr(w, "word", "") or "").strip()
                if not word_text:
                    continue
                start = max(0.0, float(getattr(w, "start", 0.0)))
                end = max(start, float(getattr(w, "end", start)))
                raw_prob = float(getattr(w, "probability", 1.0))
                prob = min(max(raw_prob, 0.0), 1.0)
                words.append(Word(text=word_text, start=start, end=end, prob=prob))

        lang = str(getattr(info, "language", None) or "en")
        duration = float(getattr(info, "duration", 0.0) or 0.0)
        if duration <= 0.0 and words:
            duration = words[-1].end

        return Transcript(
            text=" ".join(text_parts).strip(),
            words=words,
            lang=lang,
            duration_s=round(max(0.0, duration), 3),
        )

    def transcribe_pcm16(self, pcm_bytes: bytes, sample_rate: int = 16_000) -> Transcript:
        """Transcribe raw mono int16 PCM bytes in-memory without temp files or PyAV."""
        import numpy as np

        if len(pcm_bytes) < 2:
            return Transcript(text="", words=[], lang="en", duration_s=0.0)
        usable = len(pcm_bytes) - (len(pcm_bytes) % 2)
        arr = np.frombuffer(pcm_bytes[:usable], dtype="<i2").astype(np.float32) / 32768.0
        if sample_rate != 16_000 and arr.size > 0:
            out_len = max(1, int(round(arr.size * 16_000 / sample_rate)))
            x_old = np.linspace(0.0, 1.0, num=arr.size, endpoint=False)
            x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
            arr = np.interp(x_new, x_old, arr).astype(np.float32)
        return self._run_model(np.ascontiguousarray(arr, dtype=np.float32))

    def transcribe(self, path: Path) -> Transcript:
        """Transcribe a local audio file with word timings, VAD, and filler preservation."""
        audio: Any = str(path) if self._custom_factory else _decode_audio_16k_f32(Path(path))
        return self._run_model(audio)


def _default_wav2vec2_loader(
    model_dir: Path, device: str
) -> tuple[Any, Any, Mapping[str, int], int]:
    """Load Wav2Vec2 processor and model offline from safetensors only (SEC-23)."""
    import torch
    from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor

    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    processor = Wav2Vec2Processor.from_pretrained(
        str(model_dir),
        local_files_only=True,
        trust_remote_code=False,
    )
    dtype = torch.float16 if device.startswith("cuda") else torch.float32
    model = Wav2Vec2ForCTC.from_pretrained(
        str(model_dir),
        local_files_only=True,
        trust_remote_code=False,
        use_safetensors=True,
        weights_only=True,
        dtype=dtype,
    )
    model.to(device)
    model.eval()
    vocab = dict(processor.tokenizer.get_vocab())
    pad_id = getattr(processor.tokenizer, "pad_token_id", 0)
    blank_id = int(pad_id) if pad_id is not None else 0
    return processor, model, vocab, blank_id


class Wav2Vec2PhonemeModel:
    """Offline safetensors-only Wav2Vec2 CTC phoneme model implementing `PhonemeModel`."""

    def __init__(
        self,
        model_dir: Path,
        device: str = "cpu",
        *,
        loader: Callable[..., tuple[Any, Any, Mapping[str, int], int]] | None = None,
    ) -> None:
        self.model_dir = Path(model_dir)
        verify_model_dir(self.model_dir, allow_ct2_bin=False, require_safetensors=True)
        self.device = device
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"

        load_fn = loader if loader is not None else _default_wav2vec2_loader
        processor, model, vocab, blank_id = load_fn(self.model_dir, device)
        self._processor = processor
        self._model = model
        self.vocab: Mapping[str, int] = dict(vocab)
        self.blank_id: int = int(blank_id)

    def log_probs(self, wav: Any) -> Any:
        """Compute `(frames, vocab)` float32 log probabilities for a 16 kHz mono waveform."""
        import numpy as np
        import torch

        arr = np.asarray(wav, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return np.zeros((0, len(self.vocab)), dtype=np.float32)

        inputs = self._processor(arr, sampling_rate=16_000, return_tensors="pt")
        input_values = inputs["input_values"]
        if hasattr(input_values, "to"):
            target_dtype = torch.float16 if self.device.startswith("cuda") else torch.float32
            input_values = input_values.to(device=self.device, dtype=target_dtype)

        with torch.inference_mode():
            outputs = self._model(input_values)
            logits = outputs.logits if hasattr(outputs, "logits") else outputs
            lp = torch.log_softmax(logits, dim=-1)[0]
            return lp.detach().cpu().to(torch.float32).numpy()


def _resolve_subdir(model_dir: Path, names: tuple[str, ...]) -> Path | None:
    for name in names:
        candidate = model_dir / name
        if candidate.is_dir() or candidate.is_symlink():
            return candidate
    return None


def _resolve_tts_files(tts_dir: Path) -> tuple[Path, Path]:
    verify_model_dir(tts_dir, allow_ct2_bin=False, require_onnx=True)
    onnx_files = sorted(p for p in tts_dir.rglob("*.onnx") if p.is_file())
    voice_files = sorted(
        p
        for p in tts_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in {".npz", ".json"} and "voice" in p.name.lower()
    )
    if not onnx_files or not voice_files:
        raise FileNotFoundError(f"Kokoro ONNX model or voices file missing in {tts_dir}")
    return onnx_files[0], voice_files[0]


def _default_device() -> tuple[str, str]:
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda", "int8_float16"
    except Exception:
        logger.debug("torch CUDA check unavailable; defaulting to CPU", exc_info=True)
    return "cpu", "int8"


def load_engines(
    model_dir: Path,
    *,
    device: str | None = None,
    compute_type: str | None = None,
    voice: str = DEFAULT_VOICE,
    whisper_factory: Callable[..., Any] | None = None,
    wav2vec2_loader: Callable[..., tuple[Any, Any, Mapping[str, int], int]] | None = None,
    kokoro_factory: Callable[[str, str], Any] | None = None,
) -> VoiceEngines:
    """Load the verified local voice engines from `model_dir`.

    Fails closed with `EnginesNotApproved` when `model_dir` or verified weights are absent or
    when optional voice dependencies are not installed. Raises `UnsafeModelWeightsError` if
    forbidden weight formats (`.pt`, `.pth`, `.pkl`, `.ckpt`, or non-CT2 `.bin`) are present.
    """
    root = Path(model_dir)
    if not root.is_dir():
        raise EnginesNotApproved(f"Voice model directory does not exist: {root}")

    stt_dir = _resolve_subdir(root, STT_SUBDIRS)
    phoneme_dir = _resolve_subdir(root, PHONEME_SUBDIRS)
    tts_dir = _resolve_subdir(root, TTS_SUBDIRS)
    if stt_dir is None or phoneme_dir is None or tts_dir is None:
        missing = [
            label
            for label, d in (("stt", stt_dir), ("phoneme", phoneme_dir), ("tts", tts_dir))
            if d is None
        ]
        raise EnginesNotApproved(
            f"Voice model directory {root} is missing required subdirectories: {', '.join(missing)}"
        )

    if device is None or compute_type is None:
        auto_device, auto_compute = _default_device()
        device = device or auto_device
        compute_type = compute_type or auto_compute

    try:
        transcriber = FasterWhisperTranscriber(
            stt_dir,
            device=device,
            compute_type=compute_type,
            model_factory=whisper_factory,
        )
        phoneme_model = Wav2Vec2PhonemeModel(
            phoneme_dir,
            device=device,
            loader=wav2vec2_loader,
        )
        onnx_path, voices_path = _resolve_tts_files(tts_dir)
        speaker = KokoroOnnxSpeaker(
            model_path=onnx_path,
            voices_path=voices_path,
            voice=voice,
            strict=True,
            kokoro_factory=kokoro_factory,
        )
    except UnsafeModelWeightsError:
        raise
    except (FileNotFoundError, ImportError) as exc:
        raise EnginesNotApproved(f"Voice engines unavailable in {root}: {exc}") from exc

    return VoiceEngines(
        transcriber=transcriber,
        phoneme_model=phoneme_model,
        speaker=speaker,
    )
