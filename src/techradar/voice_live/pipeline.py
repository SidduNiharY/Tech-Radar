"""Pipecat WebRTC pipeline wrapper behind Protocols (Phase 9 Task 3 & Phase 12 Task 5).

Heavy `pipecat` / WebRTC (`aiortc`) imports stay strictly lazy inside the runtime bridge so
tests and non-WebRTC environments run cleanly without GPU or media devices.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from techradar.voice_live.briefs import Mode, SessionBrief
from techradar.voice_live.echo import EchoFilter
from techradar.voice_live.modes import render_mode_system_prompt
from techradar.voice_live.session_files import SessionWriter

logger = logging.getLogger(__name__)

MAX_SDP_CHARS = 32_768
DEFAULT_LOOPBACK_OLLAMA = "http://127.0.0.1:11435"
APPROVED_LIVE_LLM_MODELS: frozenset[str] = frozenset(
    {
        "gemma4:e2b-it-qat",
        "qwen3.5:4b",
        "gemma4:e4b-it-qat",
        "qwen3.5:9b",
        "gemma4:12b-it-qat",
    }
)


def validate_live_llm_model(tag: str | None, fallback: str) -> str:
    """Validate optional client-selected live SLM tag against approved local models (SEC-23)."""
    if tag is None or not tag.strip():
        return fallback
    cleaned = tag.strip()
    if cleaned not in APPROVED_LIVE_LLM_MODELS:
        raise ValueError(f"SEC-23: model {cleaned!r} is not an approved local live-voice SLM")
    return cleaned


class PipelineUnavailableError(RuntimeError):
    """Raised when the live WebRTC transport or Pipecat runtime is not provisioned."""


class OfferRequest(BaseModel):
    """WebRTC SDP offer plus validated session brief for `POST /api/offer`."""

    model_config = ConfigDict(extra="forbid")

    sdp: str = Field(min_length=1, max_length=MAX_SDP_CHARS)
    type: Literal["offer"] = "offer"
    brief: SessionBrief
    session_id: str | None = Field(default=None, max_length=64)
    jarvis: bool = False
    llm_model: str | None = Field(default=None, max_length=100)


class OfferAnswer(BaseModel):
    """WebRTC SDP answer returned by `POST /api/offer`."""

    model_config = ConfigDict(extra="forbid")

    sdp: str = Field(min_length=1, max_length=MAX_SDP_CHARS)
    type: Literal["answer"] = "answer"
    session_id: str
    mode: Mode


class WebRTCPeer(Protocol):
    """Minimal WebRTC peer contract satisfied by SmallWebRTCConnection or test fakes."""

    async def initialize(self, *, sdp: str, type: str) -> None: ...

    def get_answer(self) -> dict[str, Any] | None: ...

    async def disconnect(self) -> None: ...


class VoicePipeline(Protocol):
    """Live voice pipeline protocol consumed by `VoiceLiveServer`."""

    async def handle_offer(self, offer: OfferRequest, writer: SessionWriter) -> OfferAnswer: ...

    async def end_session(self, session_id: str, *, partial: bool = False) -> None: ...

    async def close(self) -> None: ...


def validate_loopback_ollama_url(url: str) -> str:
    """Enforce that `voice-live` reaches Ollama strictly via loopback (SEC-05, SEC-51)."""
    parsed = urlsplit(url.strip())
    if parsed.scheme != "http":
        raise ValueError(f"voice-live Ollama URL must use http: {url!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("voice-live Ollama URL must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("voice-live Ollama URL must not contain query or fragment")
    host = (parsed.hostname or "").lower()
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError(f"SEC-51: voice-live Ollama URL must target loopback, got {host!r}")
    if parsed.port is None:
        raise ValueError("voice-live Ollama URL must include an explicit port")
    return f"http://{host}:{parsed.port}"


@dataclass
class _ActiveSession:
    writer: SessionWriter
    peer: WebRTCPeer
    system_prompt: str
    jarvis: bool


PeerFactory = Callable[[OfferRequest, SessionWriter, str], Awaitable[WebRTCPeer] | WebRTCPeer]


async def _default_smallwebrtc_peer(
    offer: OfferRequest,
    writer: SessionWriter,
    system_prompt: str,
    *,
    ollama_base_url: str = DEFAULT_LOOPBACK_OLLAMA,
    llm_model: str = "gemma4:e2b-it-qat",
    echo_filter: EchoFilter | None = None,
    on_disconnect: Callable[[str], Awaitable[None]] | None = None,
) -> WebRTCPeer:
    """Lazy-load local real-time WebRTC peer (`aiortc`) only when serving real traffic."""
    from pathlib import Path

    from techradar.voice_live.webrtc_peer import LiveWebRTCPeer

    model_root = Path(writer.root) / "models"
    return LiveWebRTCPeer(
        offer=offer,
        writer=writer,
        system_prompt=system_prompt,
        ollama_base_url=ollama_base_url,
        llm_model=llm_model,
        model_root=model_root,
        echo_filter=echo_filter,
        on_disconnect=on_disconnect,
    )


class PipecatVoicePipeline:
    """Protocol-backed real-time WebRTC session manager with offline testability."""

    def __init__(
        self,
        *,
        ollama_base_url: str = DEFAULT_LOOPBACK_OLLAMA,
        llm_model: str = "gemma4:e2b-it-qat",
        echo_filter: EchoFilter | None = None,
        peer_factory: PeerFactory | None = None,
        on_session_disconnected: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.ollama_base_url = validate_loopback_ollama_url(ollama_base_url)
        self.llm_model = llm_model
        self.echo_filter = echo_filter if echo_filter is not None else EchoFilter()
        self._peer_factory = peer_factory
        self._on_session_disconnected = on_session_disconnected
        self._sessions: dict[str, _ActiveSession] = {}

    async def _handle_peer_disconnect(self, session_id: str) -> None:
        await self.end_session(session_id, partial=True)
        if self._on_session_disconnected is not None:
            await self._on_session_disconnected(session_id)

    @property
    def active_session_ids(self) -> tuple[str, ...]:
        return tuple(self._sessions.keys())

    async def handle_offer(self, offer: OfferRequest, writer: SessionWriter) -> OfferAnswer:
        selected_model = validate_live_llm_model(offer.llm_model, self.llm_model)
        system_prompt = render_mode_system_prompt(offer.brief)
        writer.add_event(
            "offer_received",
            {"mode": offer.brief.mode, "jarvis": offer.jarvis, "llm_model": selected_model},
        )
        if self._peer_factory is not None:
            maybe_peer = self._peer_factory(offer, writer, system_prompt)
            peer = await maybe_peer if hasattr(maybe_peer, "__await__") else maybe_peer
        else:
            peer = await _default_smallwebrtc_peer(
                offer,
                writer,
                system_prompt,
                ollama_base_url=self.ollama_base_url,
                llm_model=selected_model,
                echo_filter=self.echo_filter,
                on_disconnect=self._handle_peer_disconnect,
            )
        try:
            await peer.initialize(sdp=offer.sdp, type=offer.type)
            raw_answer = peer.get_answer()
            if not isinstance(raw_answer, dict) or not raw_answer.get("sdp"):
                raise PipelineUnavailableError("WebRTC peer did not return a valid SDP answer")
        except Exception:
            writer.add_event("offer_failed")
            try:
                await peer.disconnect()
            except Exception:
                logger.debug("peer disconnect during offer rollback failed", exc_info=True)
            raise

        self._sessions[writer.session_id] = _ActiveSession(
            writer=writer,
            peer=peer,
            system_prompt=system_prompt,
            jarvis=offer.jarvis,
        )
        writer.add_event("answer_created")
        return OfferAnswer(
            sdp=str(raw_answer["sdp"]),
            type="answer",
            session_id=writer.session_id,
            mode=offer.brief.mode,
        )

    async def end_session(self, session_id: str, *, partial: bool = False) -> None:
        active = self._sessions.pop(session_id, None)
        if active is None:
            return
        active.writer.add_event("session_ended", {"partial": partial})
        try:
            await active.peer.disconnect()
        except Exception:
            logger.warning("peer disconnect failed for session %s", session_id, exc_info=True)
        finally:
            active.writer.close(partial=partial)

    async def close(self) -> None:
        for sid in list(self._sessions.keys()):
            await self.end_session(sid, partial=True)


__all__ = [
    "APPROVED_LIVE_LLM_MODELS",
    "DEFAULT_LOOPBACK_OLLAMA",
    "MAX_SDP_CHARS",
    "OfferAnswer",
    "OfferRequest",
    "PeerFactory",
    "PipecatVoicePipeline",
    "PipelineUnavailableError",
    "VoicePipeline",
    "WebRTCPeer",
    "validate_live_llm_model",
    "validate_loopback_ollama_url",
]
