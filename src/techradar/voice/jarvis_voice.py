"""100% local Jarvis voice-turn audio pipeline (SEC-23, SEC-57).

Accepts short owner-recorded browser clips (Ogg/Opus, WebM/Opus, WAV, or M4A),
validates magic headers and byte bounds, transcodes strictly via list-arg
`ffmpeg -protocol_whitelist file`, transcribes with offline `FasterWhisperTranscriber`,
delegates the resulting transcript to `techradar.jarvis.turn.run_turn`, and optionally
synthesizes a spoken reply with local `KokoroOnnxSpeaker`.

Zero cloud APIs are ever called; if local STT/TTS model weights have not been
provisioned yet on the server, the pipeline fails closed with a clear, honest message.
"""

from __future__ import annotations

import base64
import binascii
import logging
import subprocess
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import JarvisTurn
from techradar.jarvis.router import clean_transcript
from techradar.jarvis.turn import TurnDeps, TurnReply, run_turn, store_reply
from techradar.voice.engines import (
    STT_SUBDIRS,
    TTS_SUBDIRS,
    FasterWhisperTranscriber,
    UnsafeModelWeightsError,
    verify_model_dir,
)
from techradar.voice.speak import KokoroOnnxSpeaker

logger = logging.getLogger(__name__)

MAX_VOICE_TURN_BYTES = 512 * 1024  # 512 KB (~2-3 min of 24 kbps Opus speech)
MAX_VOICE_TURN_B64_CHARS = 720_000
MAX_TTS_AUDIO_BYTES = 256 * 1024  # 256 KB Ogg/Opus reply cap
MAX_TTS_TEXT_CHARS = 600
FFMPEG_VOICE_TIMEOUT_S = 20

NO_STT_MODELS_REPLY = (
    "Local speech-to-text weights are not downloaded on this server yet "
    "(nothing is sent to cloud APIs). Provision faster-whisper weights under "
    "data/voice/models/stt or type your message below."
)
EMPTY_SPEECH_REPLY = (
    "I didn't catch any speech in that clip. Try speaking a bit closer to your mic."
)
UNSUPPORTED_AUDIO_REPLY = "I couldn't decode that audio clip. Please try recording again."


def detect_audio_ext(data: bytes) -> str | None:
    """Validate audio container magic bytes (SEC-57); return safe extension or None."""
    if len(data) < 12 or len(data) > MAX_VOICE_TURN_BYTES:
        return None
    if data[:4] == b"OggS":
        return ".ogg"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return ".wav"
    if data[4:8] == b"ftyp":
        return ".m4a"
    return None


def decode_audio_b64(audio_b64: str) -> tuple[bytes, str]:
    """Decode base64 audio payload and verify bounds + container magic bytes."""
    if not audio_b64 or len(audio_b64) > MAX_VOICE_TURN_B64_CHARS:
        raise ValueError("Audio payload exceeds size limit")
    try:
        raw = base64.b64decode(audio_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 audio payload") from exc
    ext = detect_audio_ext(raw)
    if ext is None:
        raise ValueError("Unsupported or oversized audio container")
    return raw, ext


def transcode_to_wav16k(
    raw_bytes: bytes,
    ext: str,
    tmp_dir: Path,
    *,
    timeout_s: int = FFMPEG_VOICE_TIMEOUT_S,
) -> Path:
    """Convert raw audio bytes to 16 kHz mono 16-bit PCM WAV using list-arg ffmpeg."""
    if ext not in {".ogg", ".webm", ".wav", ".m4a"}:
        raise ValueError(f"Unsupported audio extension: {ext}")
    src_path = tmp_dir / f"input{ext}"
    wav_path = tmp_dir / "input_16k.wav"
    src_path.write_bytes(raw_bytes)
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-y",
        "-protocol_whitelist",
        "file",
        "-t",
        "60",
        "-i",
        str(src_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        str(wav_path),
    ]
    subprocess.run(  # noqa: S603
        cmd,
        capture_output=True,
        timeout=timeout_s,
        check=True,
    )
    return wav_path


def _find_stt_dir(model_root: Path) -> Path | None:
    for name in ("stt_live", *STT_SUBDIRS):
        candidate = model_root / name
        if candidate.is_dir() and not candidate.is_symlink():
            try:
                verify_model_dir(candidate, allow_ct2_bin=True)
                return candidate
            except FileNotFoundError, UnsafeModelWeightsError:
                continue
    return None


def _find_tts_files(model_root: Path) -> tuple[Path, Path] | None:
    for name in TTS_SUBDIRS:
        candidate = model_root / name
        if candidate.is_dir() and not candidate.is_symlink():
            try:
                verify_model_dir(candidate, require_onnx=True)
            except FileNotFoundError, UnsafeModelWeightsError:
                continue
            onnx_files = sorted(candidate.glob("*.onnx"))
            voice_files = sorted(
                p
                for p in candidate.iterdir()
                if p.is_file()
                and p.suffix.lower() in {".npz", ".json"}
                and "voice" in p.name.lower()
            )
            if onnx_files and voice_files:
                return onnx_files[0], voice_files[0]
    return None


def transcribe_local_audio(wav_path: Path, model_root: Path) -> str | None:
    """Transcribe a 16 kHz WAV strictly offline with FasterWhisper; None if weights absent."""
    stt_dir = _find_stt_dir(model_root)
    if stt_dir is None:
        return None
    try:
        transcriber = FasterWhisperTranscriber(stt_dir)
    except Exception:
        # CPU fallback when CUDA is unavailable (e.g., dev hosts)
        transcriber = FasterWhisperTranscriber(stt_dir, device="cpu", compute_type="int8")
    result = transcriber.transcribe(wav_path)
    return result.text


def synthesize_local_reply(
    text: str,
    model_root: Path,
    tmp_dir: Path,
) -> tuple[str, str] | None:
    """Synthesize spoken Ogg/Opus reply strictly offline via Kokoro ONNX; None if absent."""
    tts_files = _find_tts_files(model_root)
    if tts_files is None:
        return None
    spoken = " ".join(text.split())[:MAX_TTS_TEXT_CHARS].strip()
    if not spoken:
        return None
    model_path, voices_path = tts_files
    out_ogg = tmp_dir / "reply.ogg"
    speaker = KokoroOnnxSpeaker(model_path=model_path, voices_path=voices_path, strict=True)
    speaker.speak(spoken, out_ogg)
    if not out_ogg.is_file():
        return None
    audio_bytes = out_ogg.read_bytes()
    if not audio_bytes or len(audio_bytes) > MAX_TTS_AUDIO_BYTES:
        return None
    return base64.b64encode(audio_bytes).decode("ascii"), "audio/ogg"


async def process_voice_turn(
    session: AsyncSession,
    turn_id: int,
    audio_b64: str,
    deps: TurnDeps,
    model_root: Path,
    now: datetime,
    *,
    want_tts: bool = True,
    transcribe_fn: Callable[[Path, Path], str | None] | None = None,
    synthesize_fn: Callable[[str, Path, Path], tuple[str, str] | None] | None = None,
    transcode_fn: Callable[[bytes, str, Path], Path] | None = None,
) -> TurnReply:
    """Transcribe a local audio clip, run the Jarvis turn, and optionally attach local TTS."""
    mine = await session.get(JarvisTurn, turn_id)
    if mine is None or mine.role != "me":
        raise LookupError("no such voice turn of mine")

    try:
        raw_bytes, ext = decode_audio_b64(audio_b64)
    except ValueError:
        reply = TurnReply(turn_id=turn_id, say=UNSUPPORTED_AUDIO_REPLY)
        await store_reply(session, mine, reply, now)
        return reply

    _transcode = transcode_fn or transcode_to_wav16k
    _transcribe = transcribe_fn or transcribe_local_audio
    _synthesize = synthesize_fn or synthesize_local_reply

    with tempfile.TemporaryDirectory(prefix="jarvis-voice-") as tmp_str:
        tmp_dir = Path(tmp_str)
        try:
            wav_path = _transcode(raw_bytes, ext, tmp_dir)
        except Exception:
            logger.warning("jarvis voice transcode failed for turn %d", turn_id)
            reply = TurnReply(turn_id=turn_id, say=UNSUPPORTED_AUDIO_REPLY)
            await store_reply(session, mine, reply, now)
            return reply

        try:
            raw_text = _transcribe(wav_path, model_root)
        except Exception:
            logger.warning("jarvis local STT failed for turn %d", turn_id)
            raw_text = None

        if raw_text is None:
            reply = TurnReply(turn_id=turn_id, say=NO_STT_MODELS_REPLY)
            await store_reply(session, mine, reply, now)
            return reply

        cleaned = clean_transcript(raw_text)
        if not cleaned:
            reply = TurnReply(turn_id=turn_id, say=EMPTY_SPEECH_REPLY, transcript="")
            await store_reply(session, mine, reply, now)
            return reply

        mine.text = cleaned
        await session.flush()

        reply = await run_turn(session, turn_id, deps, now)

        audio_out: tuple[str, str] | None = None
        if want_tts and not reply.slow and reply.say:
            try:
                audio_out = _synthesize(reply.say, model_root, tmp_dir)
            except Exception:
                logger.warning("jarvis local TTS skipped for turn %d", turn_id)
                audio_out = None

        enriched = reply.model_copy(
            update={
                "transcript": cleaned,
                "audio_b64": audio_out[0] if audio_out else None,
                "audio_mime": audio_out[1] if audio_out else None,
            }
        )
        # Update the stored JarvisTurn reply JSON so fast/slow polls receive transcript + audio.
        from techradar.jarvis.turn import existing_reply

        stored_row = await existing_reply(session, turn_id)
        if stored_row is not None:
            stored_row.reply = enriched.model_copy(update={"ticket_token": None}).model_dump(
                mode="json"
            )
            await session.flush()

        return enriched


__all__ = [
    "EMPTY_SPEECH_REPLY",
    "MAX_TTS_AUDIO_BYTES",
    "MAX_VOICE_TURN_B64_CHARS",
    "MAX_VOICE_TURN_BYTES",
    "NO_STT_MODELS_REPLY",
    "UNSUPPORTED_AUDIO_REPLY",
    "decode_audio_b64",
    "detect_audio_ext",
    "process_voice_turn",
    "synthesize_local_reply",
    "transcode_to_wav16k",
    "transcribe_local_audio",
]
