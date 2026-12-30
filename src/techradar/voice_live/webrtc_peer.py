"""Real-time bidirectional WebRTC live voice engine (Phase 9/12, SEC-05, SEC-23, SEC-51).

Runs strictly on the local host (`aiortc`, zero external STUN/TURN servers, zero cloud APIs):
  Browser Mic (WebRTC Opus)
    -> PyAV 16 kHz mono resampler
    -> Adaptive RMS Voice Activity Detector (with barge-in)
    -> Local Faster-Whisper (`stt_live`, CTranslate2)
    -> Rolling multi-turn streaming Ollama (`gemma4:e2b-it-qat`, loopback `ollama-guard`)
    -> Streaming sentence splitter + Mermaid diagram extractor
    -> Local Kokoro-82M ONNX TTS (sentence-by-sentence)
    -> Live 48 kHz WebRTC audio track + real-time DataChannel captions & diagrams
"""

from __future__ import annotations

import asyncio
import base64
import fractions
import json
import logging
import math
import os
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from techradar.voice.engines import (
    STT_SUBDIRS,
    TTS_SUBDIRS,
    FasterWhisperTranscriber,
    UnsafeModelWeightsError,
    verify_model_dir,
)
from techradar.voice.speak import DEFAULT_VOICE, KokoroOnnxSpeaker
from techradar.voice_live.echo import EchoFilter
from techradar.voice_live.pipeline import OfferRequest, PipelineUnavailableError
from techradar.voice_live.session_files import SessionWriter

logger = logging.getLogger(__name__)

DEFAULT_LIVE_LLM_MODEL = os.environ.get("TR_VOICE_LIVE_MODEL", "gemma4:e2b-it-qat")
LIVE_SAMPLE_RATE_IN = 16_000
LIVE_SAMPLE_RATE_OUT = 48_000
FRAME_MS_OUT = 20
SAMPLES_PER_FRAME_OUT = LIVE_SAMPLE_RATE_OUT * FRAME_MS_OUT // 1000  # 960
MAX_HISTORY_TURNS = 10
MAX_UTTERANCE_SECONDS = 25.0
DEFAULT_UDP_MIN = 40_000
DEFAULT_UDP_MAX = 40_100
_UDP_PORT_CURSOR = 0


def _select_ice_addresses(addresses: list[str]) -> list[str]:
    """Prefer Tailscale CGNAT (100.64.0.0/10) + loopback candidates when present."""
    import ipaddress

    tailscale_net = ipaddress.ip_network("100.64.0.0/10")
    tailscale_addrs: list[str] = []
    loopback_addrs: list[str] = []
    for addr in addresses:
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if isinstance(ip, ipaddress.IPv4Address) and ip in tailscale_net:
            tailscale_addrs.append(addr)
        elif ip.is_loopback and isinstance(ip, ipaddress.IPv4Address):
            loopback_addrs.append(addr)
    if tailscale_addrs:
        return tailscale_addrs + loopback_addrs
    return list(addresses)


def _patch_aioice_port_range(
    min_port: int | None = None,
    max_port: int | None = None,
) -> None:
    """Bind aioice host UDP sockets inside the Tailscale/UFW allowlisted range (40000-40100)."""
    try:
        from aioice import ice as aioice_ice  # type: ignore[import-not-found]
    except Exception:
        return

    if getattr(aioice_ice.Connection, "_tr_port_range_patched", False):
        return

    lo = (
        min_port
        if min_port is not None
        else int(os.environ.get("TR_VOICE_LIVE_UDP_MIN", str(DEFAULT_UDP_MIN)))
    )
    hi = (
        max_port
        if max_port is not None
        else int(os.environ.get("TR_VOICE_LIVE_UDP_MAX", str(DEFAULT_UDP_MAX)))
    )
    if lo <= 0 or hi < lo or hi > 65535:
        lo, hi = DEFAULT_UDP_MIN, DEFAULT_UDP_MAX

    async def _bounded_get_component_candidates(
        self: Any,
        component: int,
        addresses: list[str],
        timeout: int = 5,  # noqa: ASYNC109 (matches aioice.Connection signature)
    ) -> list[Any]:
        global _UDP_PORT_CURSOR
        candidates: list[Any] = []
        loop = asyncio.get_running_loop()
        target_addrs = _select_ice_addresses(list(addresses))
        port_span = hi - lo + 1

        host_protocols: list[Any] = []
        for address in target_addrs:
            transport = None
            protocol = None
            for offset in range(port_span):
                port = lo + ((_UDP_PORT_CURSOR + offset) % port_span)
                try:
                    transport, protocol = await loop.create_datagram_endpoint(
                        lambda: aioice_ice.StunProtocol(self),
                        local_addr=(address, port),
                    )
                    _UDP_PORT_CURSOR = (port - lo + 1) % port_span
                    break
                except OSError:
                    continue
            if transport is None or protocol is None:
                logger.warning("Could not bind WebRTC UDP socket on %s in %d-%d", address, lo, hi)
                continue

            sock = transport.get_extra_info("socket")
            if sock is not None:
                try:
                    sock.setsockopt(
                        aioice_ice.socket.SOL_SOCKET,
                        aioice_ice.socket.SO_RCVBUF,
                        aioice_ice.turn.UDP_SOCKET_BUFFER_SIZE,
                    )
                except Exception:
                    logger.debug("SO_RCVBUF tuning skipped for WebRTC UDP socket", exc_info=True)

            host_protocols.append(protocol)
            candidate_address = protocol.transport.get_extra_info("sockname")
            protocol.local_candidate = aioice_ice.Candidate(
                foundation=aioice_ice.candidate_foundation("host", "udp", candidate_address[0]),
                component=component,
                transport="udp",
                priority=aioice_ice.candidate_priority(component, "host"),
                host=candidate_address[0],
                port=candidate_address[1],
                type="host",
            )
            candidates.append(protocol.local_candidate)

        self._protocols += host_protocols
        return candidates

    aioice_ice.Connection.get_component_candidates = _bounded_get_component_candidates
    aioice_ice.Connection._tr_port_range_patched = True


JARVIS_LIVE_SYSTEM_PROMPT = (
    "You are Jarvis, Siddu's calm, fast, intelligent personal AI partner running 100% locally "
    "on his ASUS TUF workstation. Keep spoken replies concise, natural, and conversational "
    "(typically 2 to 4 crisp sentences unless asked to go deeper). Avoid markdown bullets or "
    "unreadable symbols in spoken sentences. When explaining a system architecture, algorithm, "
    "workflow, or comparison, you may include a short fenced ```mermaid flowchart block (up to "
    "8 nodes) — never read Mermaid syntax aloud; explain the concept naturally in prose."
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_MERMAID_FENCE_RE = re.compile(r"```mermaid\s*\n([\s\S]*?)```", re.IGNORECASE)


def strip_mermaid_blocks(text: str) -> tuple[str, list[str]]:
    """Separate fenced ```mermaid blocks from spoken prose."""
    diagrams: list[str] = []

    def _collect(match: re.Match[str]) -> str:
        code = match.group(1).strip()
        if code:
            diagrams.append(code)
        return " "

    spoken = _MERMAID_FENCE_RE.sub(_collect, text)
    spoken = re.sub(r"```[\s\S]*?```", " ", spoken)
    spoken = re.sub(r"[`*_#]+", "", spoken)
    spoken = " ".join(spoken.split())
    return spoken, diagrams


class SentenceStreamSplitter:
    """Incrementally extracts speakable sentences and fenced ```mermaid diagrams from tokens."""

    def __init__(self, *, min_sentence_chars: int = 24) -> None:
        self._buf = ""
        self._in_fence = False
        self._fence_lang = ""
        self._fence_buf = ""
        self._min_chars = min_sentence_chars

    def feed(self, chunk: str) -> tuple[list[str], list[str]]:
        """Feed a streamed token chunk; return `(ready_sentences, ready_diagrams)`."""
        sentences: list[str] = []
        diagrams: list[str] = []
        self._buf += chunk

        while True:
            if not self._in_fence:
                fence_idx = self._buf.find("```")
                if fence_idx != -1:
                    before = self._buf[:fence_idx]
                    self._buf = self._buf[fence_idx + 3 :]
                    sentences.extend(self._drain_prose(before, force=True))
                    self._in_fence = True
                    self._fence_lang = ""
                    self._fence_buf = ""
                    continue
                ready = self._drain_prose(self._buf, force=False)
                if ready:
                    sentences.extend(ready)
                break
            else:
                if not self._fence_lang and "\n" in self._buf:
                    lang_line, rest = self._buf.split("\n", 1)
                    self._fence_lang = lang_line.strip().lower()
                    self._buf = rest
                close_idx = self._buf.find("```")
                if close_idx == -1:
                    self._fence_buf += self._buf
                    self._buf = ""
                    break
                self._fence_buf += self._buf[:close_idx]
                self._buf = self._buf[close_idx + 3 :]
                if self._fence_lang == "mermaid":
                    code = self._fence_buf.strip()
                    if code:
                        diagrams.append(code)
                self._in_fence = False
                self._fence_lang = ""
                self._fence_buf = ""
                continue

        return sentences, diagrams

    def flush(self) -> tuple[list[str], list[str]]:
        """Flush any trailing prose or diagram at end-of-stream."""
        sentences: list[str] = []
        diagrams: list[str] = []
        if self._in_fence:
            if self._fence_lang == "mermaid":
                code = (self._fence_buf + self._buf).strip()
                if code:
                    diagrams.append(code)
            self._in_fence = False
            self._fence_buf = ""
            self._buf = ""
            return sentences, diagrams
        if self._buf.strip():
            sentences.extend(self._drain_prose(self._buf, force=True))
            self._buf = ""
        return sentences, diagrams

    def _drain_prose(self, text: str, *, force: bool) -> list[str]:
        if force:
            cleaned = self._clean_spoken(text)
            self._buf = "" if text is self._buf else self._buf
            return [cleaned] if cleaned else []

        parts = _SENTENCE_SPLIT_RE.split(text)
        if len(parts) <= 1:
            return []
        ready: list[str] = []
        carry = ""
        for part in parts[:-1]:
            candidate = f"{carry} {part}".strip() if carry else part.strip()
            if len(candidate) >= self._min_chars:
                cleaned = self._clean_spoken(candidate)
                if cleaned:
                    ready.append(cleaned)
                carry = ""
            else:
                carry = candidate
        tail = parts[-1]
        self._buf = f"{carry} {tail}".lstrip() if carry else tail
        return ready

    @staticmethod
    def _clean_spoken(text: str) -> str:
        cleaned = re.sub(r"[`*_#>\[\]]+", "", text)
        return " ".join(cleaned.split()).strip()


@dataclass
class VadResult:
    speech_started: bool = False
    barge_in: bool = False
    utterance_pcm: bytes | None = None


class AdaptiveEnergyVAD:
    """Lightweight CPU energy VAD with adaptive noise floor and barge-in detection."""

    def __init__(
        self,
        *,
        sample_rate: int = LIVE_SAMPLE_RATE_IN,
        silence_ms: int = 850,
        min_speech_ms: int = 220,
        barge_in_ms: int = 280,
        max_utterance_s: float = MAX_UTTERANCE_SECONDS,
    ) -> None:
        self.sample_rate = sample_rate
        self.silence_samples = int(sample_rate * silence_ms / 1000)
        self.min_speech_samples = int(sample_rate * min_speech_ms / 1000)
        self.barge_in_samples = int(sample_rate * barge_in_ms / 1000)
        self.max_samples = int(sample_rate * max_utterance_s)

        self._noise_floor = 0.008
        self._in_speech = False
        self._speech_samples = 0
        self._silence_samples = 0
        self._barge_samples = 0
        self._buffer = bytearray()
        self._preroll: deque[bytes] = deque(maxlen=8)

    @staticmethod
    def rms_int16(pcm_bytes: bytes) -> float:
        if len(pcm_bytes) < 2:
            return 0.0
        n = len(pcm_bytes) // 2
        mv = memoryview(pcm_bytes).cast("h")
        acc = 0.0
        for sample in mv:
            acc += sample * sample
        return math.sqrt(acc / n) / 32768.0

    def push(self, pcm_16k_int16: bytes, *, bot_speaking: bool = False) -> VadResult:
        """Feed a chunk of 16 kHz mono int16 PCM bytes and emit VAD transitions."""
        n_samples = len(pcm_16k_int16) // 2
        if n_samples == 0:
            return VadResult()

        rms = self.rms_int16(pcm_16k_int16)
        threshold = max(0.020, self._noise_floor * 3.0)
        barge_threshold = max(0.045, self._noise_floor * 4.5)

        if not self._in_speech:
            if rms < threshold:
                self._noise_floor = self._noise_floor * 0.96 + rms * 0.04
            self._preroll.append(pcm_16k_int16)

            if bot_speaking:
                if rms >= barge_threshold:
                    self._barge_samples += n_samples
                    if self._barge_samples >= self.barge_in_samples:
                        self._in_speech = True
                        self._speech_samples = self._barge_samples
                        self._silence_samples = 0
                        self._barge_samples = 0
                        self._buffer.clear()
                        for pre in self._preroll:
                            self._buffer.extend(pre)
                        return VadResult(speech_started=True, barge_in=True)
                else:
                    self._barge_samples = 0
                return VadResult()

            if rms >= threshold:
                self._speech_samples += n_samples
                if self._speech_samples >= self.min_speech_samples:
                    self._in_speech = True
                    self._silence_samples = 0
                    self._buffer.clear()
                    for pre in self._preroll:
                        self._buffer.extend(pre)
                    return VadResult(speech_started=True)
            else:
                self._speech_samples = 0
            return VadResult()

        # Inside active user utterance
        self._buffer.extend(pcm_16k_int16)
        if rms >= threshold:
            self._silence_samples = 0
            self._speech_samples += n_samples
        else:
            self._silence_samples += n_samples

        total_samples = len(self._buffer) // 2
        if self._silence_samples >= self.silence_samples or total_samples >= self.max_samples:
            finished = bytes(self._buffer)
            self._buffer.clear()
            self._in_speech = False
            self._speech_samples = 0
            self._silence_samples = 0
            self._barge_samples = 0
            return VadResult(utterance_pcm=finished)

        return VadResult()

    def reset(self) -> None:
        self._in_speech = False
        self._speech_samples = 0
        self._silence_samples = 0
        self._barge_samples = 0
        self._buffer.clear()
        self._preroll.clear()


def resample_to_48k_int16(samples: Any, src_rate: int) -> bytes:
    """Resample float32 audio array from `src_rate` (e.g. 24 kHz Kokoro) to 48 kHz mono int16."""
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return b""
    if src_rate != LIVE_SAMPLE_RATE_OUT:
        out_len = max(1, int(round(arr.size * LIVE_SAMPLE_RATE_OUT / src_rate)))
        x_old = np.linspace(0.0, 1.0, num=arr.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
        arr = np.interp(x_new, x_old, arr).astype(np.float32)
    clipped = np.clip(arr, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def encode_pcm16_chunks(samples: Any, *, chunk_bytes: int = 16_000) -> list[str]:
    """Encode float32 audio samples into SCTP-safe base64 PCM16 LE chunks."""
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return []
    clipped = np.clip(arr, -1.0, 1.0)
    raw = (clipped * 32767.0).astype("<i2").tobytes()
    step = max(2, chunk_bytes - (chunk_bytes % 2))
    return [base64.b64encode(raw[i : i + step]).decode("ascii") for i in range(0, len(raw), step)]


def clean_live_subtitle(raw_text: str) -> str:
    """Format in-flight LLM output as clean spoken subtitles, hiding code/mermaid fences."""
    cleaned = _MERMAID_FENCE_RE.sub(" ", raw_text)
    cleaned = re.sub(r"```[\s\S]*?```", " ", cleaned)
    # Hide any still-open trailing code fence while tokens are streaming
    fence_pos = cleaned.find("```")
    if fence_pos != -1:
        cleaned = cleaned[:fence_pos]
    cleaned = re.sub(r"[`*_#]+", "", cleaned)
    return " ".join(cleaned.split()).strip()


def _find_live_stt_dir(model_root: Path) -> Path | None:
    for name in ("stt_live", *STT_SUBDIRS):
        candidate = model_root / name
        if candidate.is_dir() and not candidate.is_symlink():
            try:
                verify_model_dir(candidate, allow_ct2_bin=True)
                return candidate
            except FileNotFoundError, UnsafeModelWeightsError:
                continue
    return None


def _find_live_tts_files(model_root: Path) -> tuple[Path, Path] | None:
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


class _LocalEngineCache:
    """Lazily loads and caches offline FasterWhisper + Kokoro ONNX models per process."""

    def __init__(self, model_root: Path) -> None:
        self.model_root = model_root
        self._stt: FasterWhisperTranscriber | None = None
        self._tts: KokoroOnnxSpeaker | None = None
        self._stt_checked = False
        self._tts_checked = False

    def get_stt(self) -> FasterWhisperTranscriber | None:
        if self._stt is not None:
            return self._stt
        if self._stt_checked:
            return None
        self._stt_checked = True
        stt_dir = _find_live_stt_dir(self.model_root)
        if stt_dir is None:
            return None
        try:
            # Prefer CPU int8 for small.en (~200 ms, 0 GB VRAM so RTX 3060 stays free for Ollama)
            self._stt = FasterWhisperTranscriber(stt_dir, device="cpu", compute_type="int8")
        except Exception:
            logger.warning("live STT failed to initialize from %s", stt_dir, exc_info=True)
            self._stt = None
        return self._stt

    def get_tts(self) -> KokoroOnnxSpeaker | None:
        if self._tts is not None:
            return self._tts
        if self._tts_checked:
            return None
        self._tts_checked = True
        tts_files = _find_live_tts_files(self.model_root)
        if tts_files is None:
            return None
        try:
            self._tts = KokoroOnnxSpeaker(
                model_path=tts_files[0],
                voices_path=tts_files[1],
                voice=DEFAULT_VOICE,
                strict=True,
            )
        except Exception:
            logger.warning("live Kokoro TTS failed to initialize", exc_info=True)
            self._tts = None
        return self._tts


_ENGINE_CACHE: dict[Path, _LocalEngineCache] = {}


def _get_engine_cache(model_root: Path) -> _LocalEngineCache:
    resolved = model_root.resolve()
    if resolved not in _ENGINE_CACHE:
        _ENGINE_CACHE[resolved] = _LocalEngineCache(resolved)
    return _ENGINE_CACHE[resolved]


def _build_live_output_track_class() -> type[Any]:
    from aiortc import MediaStreamTrack  # type: ignore[import-not-found]
    from av import AudioFrame  # type: ignore[import-not-found]

    class LiveAudioOutputTrack(MediaStreamTrack):
        kind = "audio"

        def __init__(self) -> None:
            super().__init__()
            self._pcm = bytearray()
            self._pts = 0
            self._start_time: float | None = None
            self._speaking = False
            self._on_playback_drained: Any = None

        @property
        def is_speaking(self) -> bool:
            return self._speaking or len(self._pcm) > 0

        def set_on_drained(self, cb: Any) -> None:
            self._on_playback_drained = cb

        def push_pcm_48k(self, pcm_bytes: bytes) -> None:
            if pcm_bytes:
                self._pcm.extend(pcm_bytes)
                self._speaking = True

        def flush(self) -> None:
            self._pcm.clear()
            self._speaking = False

        async def recv(self) -> Any:
            if self._start_time is None:
                self._start_time = time.monotonic()
            else:
                self._pts += SAMPLES_PER_FRAME_OUT
                target = self._start_time + (self._pts / LIVE_SAMPLE_RATE_OUT)
                wait = target - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)

            needed = SAMPLES_PER_FRAME_OUT * 2
            if len(self._pcm) >= needed:
                chunk = bytes(self._pcm[:needed])
                del self._pcm[:needed]
            elif len(self._pcm) > 0:
                chunk = bytes(self._pcm) + b"\x00" * (needed - len(self._pcm))
                self._pcm.clear()
            else:
                if self._speaking:
                    self._speaking = False
                    if self._on_playback_drained is not None:
                        self._on_playback_drained()
                chunk = b"\x00" * needed

            frame = AudioFrame(format="s16", layout="mono", samples=SAMPLES_PER_FRAME_OUT)
            frame.planes[0].update(chunk)
            frame.sample_rate = LIVE_SAMPLE_RATE_OUT
            frame.pts = self._pts
            frame.time_base = fractions.Fraction(1, LIVE_SAMPLE_RATE_OUT)
            return frame

    return LiveAudioOutputTrack


class LiveWebRTCPeer:
    """Real-time local WebRTC peer bridging browser mic/audio to Whisper -> Ollama -> Kokoro."""

    def __init__(
        self,
        *,
        offer: OfferRequest,
        writer: SessionWriter,
        system_prompt: str,
        ollama_base_url: str,
        llm_model: str = DEFAULT_LIVE_LLM_MODEL,
        model_root: Path = Path("/data/voice-live/models"),
        echo_filter: EchoFilter | None = None,
        on_disconnect: Any = None,
    ) -> None:
        self._offer = offer
        self._writer = writer
        self._system_prompt = JARVIS_LIVE_SYSTEM_PROMPT if offer.jarvis else system_prompt
        self._ollama_base_url = ollama_base_url.rstrip("/")
        self._llm_model = llm_model
        self._model_root = model_root
        self._echo = echo_filter if echo_filter is not None else EchoFilter()
        self._on_disconnect = on_disconnect
        self._disconnect_notified = False

        self._pc: Any = None
        self._dc: Any = None
        self._out_track: Any = None
        self._vad = AdaptiveEnergyVAD()
        self._history: list[dict[str, str]] = []
        self._tasks: set[asyncio.Task[Any]] = set()
        self._active_turn_task: asyncio.Task[Any] | None = None
        self._closed = False
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5.0, read=60.0, write=10.0, pool=5.0),
            trust_env=False,
            follow_redirects=False,
        )

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _send_event(self, payload: dict[str, Any]) -> None:
        if self._dc is None or getattr(self._dc, "readyState", "") != "open":
            return
        try:
            self._dc.send(json.dumps(payload))
        except Exception:
            logger.debug("failed sending live datachannel event", exc_info=True)

    async def initialize(self, *, sdp: str, type: str) -> None:
        try:
            from aiortc import (  # type: ignore[import-not-found]
                RTCConfiguration,
                RTCPeerConnection,
                RTCSessionDescription,
            )
        except ImportError as exc:
            raise PipelineUnavailableError("aiortc is not installed in voice-live image") from exc

        # Bind host UDP candidates strictly within the Tailscale/UFW range (40000-40100).
        _patch_aioice_port_range()

        # Strictly zero external STUN/TURN servers (Tailscale / local network only).
        self._pc = RTCPeerConnection(configuration=RTCConfiguration(iceServers=[]))
        track_cls = _build_live_output_track_class()
        self._out_track = track_cls()
        self._out_track.set_on_drained(lambda: self._send_event({"type": "bot-stopped-speaking"}))
        self._pc.addTrack(self._out_track)

        @self._pc.on("datachannel")
        def on_datachannel(channel: Any) -> None:
            self._dc = channel

            def on_open() -> None:
                async def _warm_and_report() -> None:
                    cache = _get_engine_cache(self._model_root)
                    stt_engine = await asyncio.to_thread(cache.get_stt)
                    tts_engine = await asyncio.to_thread(cache.get_tts)
                    self._send_event(
                        {
                            "type": "live-status",
                            "stt_ready": stt_engine is not None,
                            "tts_ready": tts_engine is not None,
                            "model": self._llm_model,
                        }
                    )
                    # Pre-warm Kokoro/espeak off the event loop so turn 1 speaks fast
                    if tts_engine is not None:
                        try:
                            await asyncio.to_thread(tts_engine.synthesize, "Ready.")
                        except Exception:
                            logger.debug("Kokoro pre-warm skipped", exc_info=True)

                self._spawn(_warm_and_report())

            if getattr(channel, "readyState", "") == "open":
                on_open()
            else:
                channel.on("open", on_open)

            @channel.on("message")
            def on_message(message: Any) -> None:
                if not isinstance(message, str):
                    return
                try:
                    data = json.loads(message)
                except ValueError:
                    return
                if data.get("type") == "user-text" and isinstance(data.get("text"), str):
                    text = data["text"].strip()[:1000]
                    if text:
                        self._trigger_barge_in()
                        self._active_turn_task = self._spawn(self._run_llm_and_tts(text))

        @self._pc.on("track")
        def on_track(track: Any) -> None:
            if track.kind == "audio":
                self._spawn(self._consume_inbound_audio(track))

        async def _handle_terminal_state() -> None:
            if not self._closed:
                await self.disconnect()
            if self._on_disconnect is not None and not self._disconnect_notified:
                self._disconnect_notified = True
                try:
                    res = self._on_disconnect(self._writer.session_id)
                    if asyncio.iscoroutine(res):
                        await res
                except Exception:
                    logger.debug("on_disconnect callback failed", exc_info=True)

        @self._pc.on("connectionstatechange")
        async def on_state_change() -> None:
            state = getattr(self._pc, "connectionState", "")
            if state in {"failed", "closed"}:
                await _handle_terminal_state()

        @self._pc.on("iceconnectionstatechange")
        async def on_ice_state_change() -> None:
            ice_state = getattr(self._pc, "iceConnectionState", "")
            if ice_state in {"failed", "closed"}:
                await _handle_terminal_state()

        ice_complete = asyncio.Event()
        if getattr(self._pc, "iceGatheringState", "complete") == "complete":
            ice_complete.set()

        @self._pc.on("icegatheringstatechange")
        def on_ice_gathering() -> None:
            if getattr(self._pc, "iceGatheringState", "") == "complete":
                ice_complete.set()

        await self._pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type=type))
        answer = await self._pc.createAnswer()
        await self._pc.setLocalDescription(answer)

        if getattr(self._pc, "iceGatheringState", "complete") != "complete":
            try:
                await asyncio.wait_for(ice_complete.wait(), timeout=3.0)
            except TimeoutError:
                pass

    def get_answer(self) -> dict[str, Any] | None:
        if self._pc is None or self._pc.localDescription is None:
            return None
        return {
            "sdp": self._pc.localDescription.sdp,
            "type": self._pc.localDescription.type,
        }

    def _trigger_barge_in(self) -> None:
        if self._active_turn_task is not None and not self._active_turn_task.done():
            self._active_turn_task.cancel()
        if self._out_track is not None:
            self._out_track.flush()
        self._send_event({"type": "bot-stopped-speaking"})

    async def _consume_inbound_audio(self, track: Any) -> None:
        from av import AudioResampler  # type: ignore[import-not-found]

        resampler = AudioResampler(format="s16", layout="mono", rate=LIVE_SAMPLE_RATE_IN)
        while not self._closed:
            try:
                frame = await track.recv()
            except Exception:
                break

            resampled = resampler.resample(frame)
            frames = resampled if isinstance(resampled, list) else [resampled]
            for r_frame in frames:
                pcm_bytes = bytes(r_frame.planes[0])
                bot_speaking = bool(self._out_track and self._out_track.is_speaking)
                vad_res = self._vad.push(pcm_bytes, bot_speaking=bot_speaking)

                if vad_res.barge_in:
                    self._trigger_barge_in()
                    self._send_event({"type": "user-started-speaking"})
                elif vad_res.speech_started:
                    self._send_event({"type": "user-started-speaking"})

                if vad_res.utterance_pcm is not None:
                    self._send_event({"type": "user-stopped-speaking"})
                    self._spawn(self._handle_utterance(vad_res.utterance_pcm))

    async def _handle_utterance(self, pcm_16k: bytes) -> None:
        cache = _get_engine_cache(self._model_root)
        stt = cache.get_stt()
        if stt is None:
            self._send_event(
                {
                    "type": "bot-transcription",
                    "text": (
                        "Local Whisper speech-to-text weights are not provisioned yet on TUF. "
                        "Run scripts/fetch_voice_models.py on TUF to enable live voice."
                    ),
                    "final": True,
                }
            )
            self._send_event({"type": "bot-stopped-speaking"})
            return

        def _run_stt() -> str:
            return stt.transcribe_pcm16(pcm_16k, sample_rate=LIVE_SAMPLE_RATE_IN).text.strip()

        try:
            transcript = await asyncio.to_thread(_run_stt)
        except asyncio.CancelledError:
            return
        except Exception:
            logger.warning("live STT transcription failed", exc_info=True)
            return

        if len(transcript) < 2 or self._echo.drop(transcript, at=time.monotonic()):
            return

        # Verified real user speech: now cancel any previous turn and run the new one
        if self._active_turn_task is not None and not self._active_turn_task.done():
            self._trigger_barge_in()
        self._send_event({"type": "user-transcription", "text": transcript, "final": True})
        self._send_event({"type": "bot-thinking"})
        self._writer.add_event("user_utterance", {"chars": len(transcript)})
        self._active_turn_task = self._spawn(self._run_llm_and_tts(transcript))

    async def _run_llm_and_tts(self, user_text: str) -> None:
        messages = [
            {"role": "system", "content": self._system_prompt},
            *self._history[-(MAX_HISTORY_TURNS * 2) :],
            {"role": "user", "content": user_text},
        ]
        splitter = SentenceStreamSplitter()
        full_reply_parts: list[str] = []
        tts_queue: asyncio.Queue[str | None] = asyncio.Queue()
        cache = _get_engine_cache(self._model_root)
        tts = cache.get_tts()

        async def _tts_consumer() -> None:
            started_speaking = False
            while True:
                sentence = await tts_queue.get()
                if sentence is None:
                    break
                if tts is None or self._out_track is None:
                    continue
                t0 = time.monotonic()
                try:
                    samples, sr = await asyncio.to_thread(tts.synthesize, sentence)
                    pcm_48k = await asyncio.to_thread(resample_to_48k_int16, samples, sr)
                    b64_chunks = await asyncio.to_thread(encode_pcm16_chunks, samples)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.warning("live Kokoro TTS synthesis failed", exc_info=True)
                    continue
                if pcm_48k:
                    if not started_speaking:
                        started_speaking = True
                        self._send_event({"type": "bot-started-speaking"})
                    self._out_track.push_pcm_48k(pcm_48k)
                    for b64_chunk in b64_chunks:
                        self._send_event(
                            {"type": "bot-audio-chunk", "sr": int(sr), "pcm_b64": b64_chunk}
                        )
                    dur_s = len(pcm_48k) / (2 * LIVE_SAMPLE_RATE_OUT)
                    self._echo.speaking(sentence, start=t0, end=time.monotonic() + dur_s)

        tts_task = asyncio.create_task(_tts_consumer())
        last_subtitle_sent = 0.0
        last_subtitle_text = ""
        try:
            payload = {
                "model": self._llm_model,
                "messages": messages,
                "stream": True,
                "think": False,
                "options": {"temperature": 0.6, "num_predict": 320},
            }
            async with self._http.stream(
                "POST",
                f"{self._ollama_base_url}/api/chat",
                json=payload,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        continue
                    token = str(chunk.get("message", {}).get("content", "") or "")
                    if token:
                        full_reply_parts.append(token)
                        now = time.monotonic()
                        if now - last_subtitle_sent >= 0.12:
                            sub_text = clean_live_subtitle("".join(full_reply_parts))
                            if sub_text and sub_text != last_subtitle_text:
                                self._send_event(
                                    {"type": "bot-subtitle", "text": sub_text, "final": False}
                                )
                                last_subtitle_text = sub_text
                                last_subtitle_sent = now
                        sentences, diagrams = splitter.feed(token)
                        for diag in diagrams:
                            self._send_event({"type": "live-diagram", "code": diag})
                        for sent in sentences:
                            await tts_queue.put(sent)
                    if chunk.get("done"):
                        break

            tail_sents, tail_diags = splitter.flush()
            for diag in tail_diags:
                self._send_event({"type": "live-diagram", "code": diag})
            for sent in tail_sents:
                await tts_queue.put(sent)
            await tts_queue.put(None)

            full_reply = "".join(full_reply_parts).strip()
            if full_reply:
                final_sub = clean_live_subtitle(full_reply)
                if final_sub:
                    self._send_event({"type": "bot-subtitle", "text": final_sub, "final": True})
                self._history.append({"role": "user", "content": user_text})
                self._history.append({"role": "assistant", "content": full_reply})
                self._history = self._history[-(MAX_HISTORY_TURNS * 2) :]
                self._send_event({"type": "bot-transcription", "text": full_reply, "final": True})
                self._writer.add_event("bot_reply", {"chars": len(full_reply)})

            await tts_task

            if tts is None:
                self._send_event({"type": "bot-stopped-speaking"})
        except asyncio.CancelledError:
            tts_task.cancel()
            raise
        except Exception:
            tts_task.cancel()
            logger.warning("live Ollama turn failed", exc_info=True)
            self._send_event(
                {
                    "type": "bot-transcription",
                    "text": "I hit a temporary issue reaching local Ollama—please try again.",
                    "final": True,
                }
            )
            self._send_event({"type": "bot-stopped-speaking"})

    async def disconnect(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._trigger_barge_in()
        for t in list(self._tasks):
            t.cancel()
        self._tasks.clear()
        if self._pc is not None:
            try:
                await self._pc.close()
            except Exception:
                logger.debug("RTCPeerConnection close failed", exc_info=True)
            self._pc = None
        await self._http.aclose()


__all__ = [
    "AdaptiveEnergyVAD",
    "DEFAULT_LIVE_LLM_MODEL",
    "JARVIS_LIVE_SYSTEM_PROMPT",
    "LiveWebRTCPeer",
    "SentenceStreamSplitter",
    "VadResult",
    "resample_to_48k_int16",
    "strip_mermaid_blocks",
]
