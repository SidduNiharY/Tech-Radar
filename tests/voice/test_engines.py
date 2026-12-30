"""Offline unit tests for Phase 6 real voice engines and SEC-23 weight checks."""

from __future__ import annotations

import os
import subprocess
import sys
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from techradar.voice.engines import (
    EnginesNotApproved,
    FasterWhisperTranscriber,
    UnsafeModelWeightsError,
    Wav2Vec2PhonemeModel,
    _decode_audio_16k_f32,
    load_engines,
    verify_model_dir,
)
from techradar.voice.speak import KokoroOnnxSpeaker, _patch_phonemizer_for_noexec_tmp
from techradar.voice.transcribe import FILLER_PROMPT


def _make_stt_dir(root: Path) -> Path:
    d = root / "stt"
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.json").write_text('{"model_type": "whisper"}', encoding="utf-8")
    (d / "model.bin").write_bytes(b"CT2-BINARY-HEADER")
    return d


def _make_phoneme_dir(root: Path) -> Path:
    d = root / "phoneme"
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.json").write_text('{"model_type": "wav2vec2"}', encoding="utf-8")
    (d / "model.safetensors").write_bytes(b"SAFETENSORS")
    return d


def _make_tts_dir(root: Path) -> Path:
    d = root / "tts"
    d.mkdir(parents=True, exist_ok=True)
    (d / "kokoro-v1.0.onnx").write_bytes(b"ONNX")
    (d / "voices-v1.0.npz").write_bytes(b"NPZ")
    return d


def _make_full_model_dir(root: Path) -> Path:
    _make_stt_dir(root)
    _make_phoneme_dir(root)
    _make_tts_dir(root)
    return root


def test_engines_module_imports_lazily_without_heavy_deps() -> None:
    """Worker/API images without voice extras must import engines.py cleanly."""
    code = (
        "import sys; import techradar.voice.engines as e; "
        "assert 'faster_whisper' not in sys.modules; "
        "assert 'transformers' not in sys.modules; "
        "assert 'torch' not in sys.modules; "
        "assert 'kokoro_onnx' not in sys.modules"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


def test_faster_whisper_transcriber_passes_required_flags(tmp_path: Path) -> None:
    stt_dir = _make_stt_dir(tmp_path)
    init_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    transcribe_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    class FakeWhisperModel:
        def transcribe(self, *args: Any, **kwargs: Any) -> tuple[Any, Any]:
            transcribe_calls.append((args, kwargs))
            seg = SimpleNamespace(
                text=" um hello world ",
                words=[
                    SimpleNamespace(word=" um", start=0.1, end=0.3, probability=0.92),
                    SimpleNamespace(word=" hello", start=0.4, end=0.8, probability=0.98),
                    SimpleNamespace(word=" world", start=0.9, end=1.4, probability=0.95),
                ],
            )
            info = SimpleNamespace(language="en", duration=1.5)
            return iter([seg]), info

    def factory(*args: Any, **kwargs: Any) -> FakeWhisperModel:
        init_calls.append((args, kwargs))
        return FakeWhisperModel()

    transcriber = FasterWhisperTranscriber(
        stt_dir, device="cpu", compute_type="int8", model_factory=factory
    )
    assert os.environ.get("HF_HUB_OFFLINE") == "1"
    assert init_calls[0][1]["local_files_only"] is True
    assert init_calls[0][1]["device"] == "cpu"
    assert init_calls[0][1]["compute_type"] == "int8"

    audio_path = tmp_path / "note.ogg"
    audio_path.write_bytes(b"OggS")
    transcript = transcriber.transcribe(audio_path)

    assert len(transcribe_calls) == 1
    _, kw = transcribe_calls[0]
    assert kw["word_timestamps"] is True
    assert kw["vad_filter"] is True
    assert kw["condition_on_previous_text"] is False
    assert kw["initial_prompt"] == FILLER_PROMPT
    assert transcript.text == "um hello world"
    assert [w.text for w in transcript.words] == ["um", "hello", "world"]
    assert transcript.lang == "en"
    assert transcript.duration_s == 1.5


def test_faster_whisper_rejects_missing_or_pickle_files(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        FasterWhisperTranscriber(tmp_path / "missing")

    bad_dir = _make_stt_dir(tmp_path / "poisoned")
    (bad_dir / "payload.pkl").write_bytes(b"pickle")
    with pytest.raises(UnsafeModelWeightsError):
        FasterWhisperTranscriber(bad_dir)


@pytest.mark.parametrize(
    "bad_name", ["pytorch_model.bin", "weights.pt", "m.pth", "x.pkl", "c.ckpt"]
)
def test_wav2vec2_rejects_forbidden_and_bin_weights_sec23(tmp_path: Path, bad_name: str) -> None:
    d = _make_phoneme_dir(tmp_path)
    (d / bad_name).write_bytes(b"bad")
    with pytest.raises(UnsafeModelWeightsError):
        Wav2Vec2PhonemeModel(d, device="cpu")


def test_wav2vec2_requires_safetensors_and_computes_log_probs(tmp_path: Path) -> None:
    empty_dir = tmp_path / "no-st"
    empty_dir.mkdir()
    (empty_dir / "config.json").write_text("{}", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        Wav2Vec2PhonemeModel(empty_dir, device="cpu")

    import torch

    d = _make_phoneme_dir(tmp_path)
    seen_loader: list[tuple[Path, str]] = []

    def fake_processor(
        arr: np.ndarray, *, sampling_rate: int, return_tensors: str
    ) -> dict[str, Any]:
        assert sampling_rate == 16_000 and return_tensors == "pt"
        return {"input_values": torch.from_numpy(arr).unsqueeze(0)}

    class FakeCTCModel:
        def __call__(self, input_values: torch.Tensor) -> Any:
            # 10 frames, 4 vocab symbols
            logits = torch.zeros((1, 10, 4), dtype=torch.float32)
            logits[:, :, 1] = 2.0
            return SimpleNamespace(logits=logits)

    def fake_loader(model_dir: Path, device: str) -> tuple[Any, Any, dict[str, int], int]:
        seen_loader.append((model_dir, device))
        return fake_processor, FakeCTCModel(), {"<pad>": 0, "a": 1, "b": 2, "c": 3}, 0

    model = Wav2Vec2PhonemeModel(d, device="cpu", loader=fake_loader)
    assert seen_loader == [(d, "cpu")]
    assert os.environ.get("HF_HUB_OFFLINE") == "1"
    assert model.blank_id == 0
    assert model.vocab["a"] == 1

    lp = model.log_probs(np.zeros(3200, dtype=np.float32))
    assert lp.shape == (10, 4)
    assert lp.dtype == np.float32
    assert float(np.exp(lp[0, 1])) > 0.5
    # Empty waveform returns 0-frame array safely.
    assert model.log_probs(np.zeros(0, dtype=np.float32)).shape == (0, 4)


def test_verify_model_dir_rejects_symlinks(tmp_path: Path) -> None:
    real = _make_phoneme_dir(tmp_path / "real")
    linked = tmp_path / "linked"
    linked.symlink_to(real)
    with pytest.raises(UnsafeModelWeightsError):
        verify_model_dir(linked, require_safetensors=True)

    d = _make_phoneme_dir(tmp_path / "inside")
    outside = tmp_path / "outside.safetensors"
    outside.write_bytes(b"x")
    (d / "extra.safetensors").symlink_to(outside)
    with pytest.raises(UnsafeModelWeightsError):
        verify_model_dir(d, require_safetensors=True)


def test_kokoro_speaker_writes_valid_wav_and_enforces_strict(tmp_path: Path) -> None:
    tts_dir = _make_tts_dir(tmp_path)
    calls: list[tuple[str, str, float]] = []

    class FakeKokoro:
        def create(self, text: str, *, voice: str, speed: float = 1.0) -> tuple[np.ndarray, int]:
            calls.append((text, voice, speed))
            return np.zeros(2400, dtype=np.float32), 24_000

    speaker = KokoroOnnxSpeaker(
        model_path=tts_dir / "kokoro-v1.0.onnx",
        voices_path=tts_dir / "voices-v1.0.npz",
        voice="af_heart",
        strict=True,
        kokoro_factory=lambda _m, _v: FakeKokoro(),
    )
    out = speaker.speak("Hello world", tmp_path / "out" / "reply.wav")
    assert out.is_file()
    with wave.open(str(out), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 24_000
        assert wf.getnframes() == 2400
    assert calls == [("Hello world", "af_heart", 1.0)]

    with pytest.raises(FileNotFoundError):
        KokoroOnnxSpeaker(
            model_path=tmp_path / "missing.onnx",
            voices_path=tts_dir / "voices-v1.0.npz",
            strict=True,
        )


def test_load_engines_fails_closed_when_weights_missing(tmp_path: Path) -> None:
    with pytest.raises(EnginesNotApproved):
        load_engines(tmp_path / "nonexistent")

    partial_dir = tmp_path / "partial"
    _make_stt_dir(partial_dir)
    with pytest.raises(EnginesNotApproved, match="phoneme"):
        load_engines(partial_dir)


def test_load_engines_rejects_unsafe_weights_and_loads_verified_dir(tmp_path: Path) -> None:
    poisoned = _make_full_model_dir(tmp_path / "poisoned")
    (poisoned / "phoneme" / "pytorch_model.bin").write_bytes(b"pickle")
    with pytest.raises(UnsafeModelWeightsError):
        load_engines(
            poisoned,
            device="cpu",
            compute_type="int8",
            whisper_factory=lambda *a, **kw: SimpleNamespace(),
        )

    valid = _make_full_model_dir(tmp_path / "valid")
    engines = load_engines(
        valid,
        device="cpu",
        compute_type="int8",
        whisper_factory=lambda *a, **kw: SimpleNamespace(
            transcribe=lambda *ta, **tkw: (iter([]), SimpleNamespace(language="en", duration=0.0))
        ),
        wav2vec2_loader=lambda _d, _dev: (None, None, {"<pad>": 0}, 0),
        kokoro_factory=lambda _m, _v: SimpleNamespace(
            create=lambda _t, **kw: (np.zeros(160, dtype=np.float32), 24_000)
        ),
    )
    assert isinstance(engines.transcriber, FasterWhisperTranscriber)
    assert isinstance(engines.phoneme_model, Wav2Vec2PhonemeModel)
    assert isinstance(engines.speaker, KokoroOnnxSpeaker)


def test_patch_phonemizer_sets_library_path_without_copying_to_tmp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Patched EspeakAPI.__init__ must load in-place and set _library_path for properties."""
    import ctypes
    import types

    loaded: list[str] = []

    class FakeLib:
        def espeak_Initialize(self, *_args: Any) -> int:
            return 22050

    class FakeEspeakAPI:
        def _shared_library_path(self, _lib: Any) -> Path:
            return tmp_path / "libespeak-ng.so"

        def _version(self) -> tuple[int, int]:
            return (1, 51)

        @staticmethod
        def _data_path_argument(data_path: Any, _ver: Any, _tmp: Any) -> bytes:
            return str(data_path).encode()

        @staticmethod
        def _unload(_lib: Any) -> None:
            pass

        @staticmethod
        def _delete(_lib: Any, _tmp: Any) -> None:
            pass

    fake_api_mod = types.ModuleType("phonemizer.backend.espeak.api")
    fake_api_mod.EspeakAPI = FakeEspeakAPI  # type: ignore[attr-defined]
    fake_espeak_mod = types.ModuleType("phonemizer.backend.espeak")
    fake_espeak_mod.api = fake_api_mod  # type: ignore[attr-defined]
    fake_backend_mod = types.ModuleType("phonemizer.backend")
    fake_backend_mod.espeak = fake_espeak_mod  # type: ignore[attr-defined]
    fake_root_mod = types.ModuleType("phonemizer")
    fake_root_mod.backend = fake_backend_mod  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "phonemizer", fake_root_mod)
    monkeypatch.setitem(sys.modules, "phonemizer.backend", fake_backend_mod)
    monkeypatch.setitem(sys.modules, "phonemizer.backend.espeak", fake_espeak_mod)
    monkeypatch.setitem(sys.modules, "phonemizer.backend.espeak.api", fake_api_mod)
    monkeypatch.setattr(
        ctypes.cdll,
        "LoadLibrary",
        lambda path: (loaded.append(path), FakeLib())[1],
    )

    _patch_phonemizer_for_noexec_tmp()
    inst = FakeEspeakAPI(tmp_path / "libespeak-ng.so", tmp_path / "data")  # type: ignore[call-arg]
    assert loaded == [str(tmp_path / "libespeak-ng.so")]
    assert inst._library_path == tmp_path / "libespeak-ng.so"  # type: ignore[attr-defined]
    assert not any(Path(inst._tempdir).iterdir())  # type: ignore[attr-defined]


def test_faster_whisper_transcribe_pcm16_and_wav_decode_16k(tmp_path: Path) -> None:
    """In-memory PCM16 and WAV decoding avoid PyAV's removed metadata_errors kwarg."""
    stt_dir = _make_stt_dir(tmp_path)
    seen_audio: list[Any] = []

    class FakeWhisperModel:
        def transcribe(self, audio: Any, **_kwargs: Any) -> tuple[Any, Any]:
            seen_audio.append(audio)
            seg = SimpleNamespace(text="hello jarvis", words=[])
            info = SimpleNamespace(language="en", duration=0.5)
            return iter([seg]), info

    transcriber = FasterWhisperTranscriber(
        stt_dir,
        device="cpu",
        compute_type="int8",
        model_factory=lambda *a, **kw: FakeWhisperModel(),
    )
    pcm = (np.ones(1600, dtype=np.int16) * 1000).tobytes()
    tr = transcriber.transcribe_pcm16(pcm, sample_rate=16_000)
    assert tr.text == "hello jarvis"
    assert isinstance(seen_audio[0], np.ndarray)
    assert seen_audio[0].dtype == np.float32
    assert seen_audio[0].shape == (1600,)

    # Decode a 24 kHz WAV file and verify it resamples cleanly to 16 kHz float32
    wav_path = tmp_path / "sample_24k.wav"
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24_000)
        wf.writeframes((np.zeros(2400, dtype=np.int16)).tobytes())

    decoded = _decode_audio_16k_f32(wav_path)
    assert decoded.dtype == np.float32
    assert decoded.shape == (1600,)
