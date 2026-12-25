"""Jarvis turn-taking, GPU lease coordinator, and `api-voice` Unix-socket client (Phase 12 Task 5).

Security invariants (SEC-27, SEC-56, SEC-68):
- Every spoken transcript passes `EchoFilter.drop` first so Jarvis never acts on its own voice.
- Speech arriving while Jarvis is speaking triggers immediate barge-in (stops TTS, discards
  the transcript, and returns to `listening`).
- Voice confirmation tickets open their 10-second window ONLY after `on_tts_finished()` calls
  `/v1/jarvis/tts-ended`, and automatically expire on `tick()` after 10 seconds.
- Single-holder GPU lease prevents overlapping live sessions from competing on the GPU.
- `ApiVoiceClient` communicates exclusively over the local `api-voice` Unix domain socket with
  `Host: localhost`, `trust_env=False`, and `follow_redirects=False`.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol
from urllib.parse import urlsplit

from techradar.voice_live.briefs import Mode, SessionBrief
from techradar.voice_live.echo import EchoFilter

if TYPE_CHECKING:
    import httpx

logger = logging.getLogger(__name__)

State = Literal["idle", "listening", "thinking", "speaking", "awaiting_yes", "practice"]
CONFIRM_WINDOW_S = 10.0
DEFAULT_LEASE_TTL_S = 120.0
EXIT_PRACTICE_PHRASES: frozenset[str] = frozenset({"stop practice", "back to jarvis"})
_PUNCT_RE = re.compile(r"[^a-z0-9\s]+")


def _normalize_phrase(text: str) -> str:
    return " ".join(_PUNCT_RE.sub(" ", text.lower()).split())


class Clock(Protocol):
    def now(self) -> float: ...


class MonotonicClock:
    def now(self) -> float:
        return time.monotonic()


class TtsController(Protocol):
    def speak(self, text: str) -> None: ...

    def stop(self) -> None: ...


class TurnApi(Protocol):
    def send_turn(self, transcript: str) -> Any: ...

    def confirm(self, ticket: Any, utterance: str) -> Any: ...

    def tts_ended(self, ticket_id: int) -> Any: ...

    def practice_ended(self) -> Any: ...


@dataclass
class _LeaseRecord:
    session_id: str
    acquired_at: float
    expires_at: float


class GpuLeaseCoordinator:
    """Single-holder TTL GPU lease coordinator for `voice-live` sessions."""

    def __init__(
        self,
        *,
        ttl_s: float = DEFAULT_LEASE_TTL_S,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if ttl_s <= 0:
            raise ValueError("ttl_s must be positive")
        self._ttl_s = float(ttl_s)
        self._clock = clock or time.monotonic
        self._lease: _LeaseRecord | None = None

    def _prune_expired(self, now: float) -> None:
        if self._lease is not None and now >= self._lease.expires_at:
            self._lease = None

    def acquire(self, session_id: str | int) -> bool:
        """Acquire or refresh the GPU lease for `session_id`; False if another session holds it."""
        sid = str(session_id)
        now = self._clock()
        self._prune_expired(now)
        if self._lease is not None and self._lease.session_id != sid:
            return False
        self._lease = _LeaseRecord(
            session_id=sid,
            acquired_at=now if self._lease is None else self._lease.acquired_at,
            expires_at=now + self._ttl_s,
        )
        return True

    def renew(self, session_id: str | int) -> bool:
        """Extend the lease if currently held by `session_id`."""
        sid = str(session_id)
        now = self._clock()
        self._prune_expired(now)
        if self._lease is None or self._lease.session_id != sid:
            return False
        self._lease.expires_at = now + self._ttl_s
        return True

    def release(self, session_id: str | int) -> bool:
        """Release the lease if held by `session_id`."""
        sid = str(session_id)
        if self._lease is None or self._lease.session_id != sid:
            return False
        self._lease = None
        return True

    def is_held(self) -> bool:
        self._prune_expired(self._clock())
        return self._lease is not None

    def holder(self) -> str | None:
        self._prune_expired(self._clock())
        return self._lease.session_id if self._lease is not None else None


async def free_gpu_keeping(
    client: httpx.AsyncClient,
    ollama_url: str,
    *,
    keep: Sequence[str] = (),
    timeout_s: float = 10.0,
) -> list[str]:
    """Unload Ollama models except those in `keep` before starting a live session."""
    parsed = urlsplit(ollama_url.strip())
    if parsed.scheme != "http" or (parsed.hostname or "").lower() not in {
        "127.0.0.1",
        "localhost",
        "ollama",
    }:
        raise ValueError(f"Refusing non-local Ollama URL: {ollama_url!r}")
    base = ollama_url.rstrip("/")
    keep_set = set(keep)
    resp = await client.get(f"{base}/api/ps", timeout=timeout_s, follow_redirects=False)
    resp.raise_for_status()
    loaded = [
        m["name"] for m in resp.json().get("models", []) if isinstance(m, dict) and "name" in m
    ]
    unloaded: list[str] = []
    for name in loaded:
        if name in keep_set:
            continue
        r = await client.post(
            f"{base}/api/generate",
            json={"model": name, "keep_alive": 0},
            timeout=timeout_s,
            follow_redirects=False,
        )
        r.raise_for_status()
        unloaded.append(name)
    return unloaded


class TurnTaking:
    """Echo-safe, barge-in-aware Jarvis turn-taking state machine (SEC-56, SEC-68)."""

    def __init__(
        self,
        api: Any,
        *,
        clock: Clock | None = None,
        tts: TtsController,
        echo: EchoFilter | None = None,
        confirm_window_s: float = CONFIRM_WINDOW_S,
    ) -> None:
        self.api = api
        self.clock: Clock = clock if clock is not None else MonotonicClock()
        self.tts = tts
        self.echo = echo if echo is not None else EchoFilter()
        self._confirm_window_s = float(confirm_window_s)

        self.state: State = "listening"
        self.events: list[str] = []
        self.practice_mode: Mode | None = None
        self.practice_brief: SessionBrief | None = None

        self._speaking_text: str = ""
        self._speak_start: float | None = None
        self._pending_ticket: Any | None = None
        self._pending_practice: Mode | None = None
        self._pending_brief: SessionBrief | None = None
        self._window_expires_at: float | None = None
        self._slow_turn_id: int | None = None

    def _emit(self, event: str) -> None:
        self.events.append(event)

    def _record_spoken_so_far(self, now: float) -> None:
        if self._speaking_text and self._speak_start is not None:
            self.echo.speaking(self._speaking_text, start=self._speak_start, end=now)
        self._speaking_text = ""
        self._speak_start = None

    def on_reply(
        self,
        say: str,
        *,
        ticket: Any | None = None,
        slow_turn_id: int | None = None,
        practice: Mode | None = None,
        brief: SessionBrief | None = None,
    ) -> None:
        """Begin speaking Jarvis's reply and pause wake-word detection."""
        now = self.clock.now()
        self.state = "speaking"
        self._speaking_text = say
        self._speak_start = now
        self._pending_ticket = ticket
        self._slow_turn_id = slow_turn_id
        self._pending_practice = practice
        self._pending_brief = brief
        self._window_expires_at = None
        self._emit("wake_pause")
        self.tts.speak(say)

    def on_tts_finished(self) -> None:
        """Mark speech ended, register echo window, and open any 10-second voice ticket."""
        now = self.clock.now()
        self._record_spoken_so_far(now)

        if self._pending_ticket is not None:
            ticket_id = getattr(self._pending_ticket, "id", self._pending_ticket)
            self.api.tts_ended(ticket_id)
            self._window_expires_at = now + self._confirm_window_s
            self.state = "awaiting_yes"
            self._emit("wake_resume")
            return

        if self._pending_practice is not None:
            self.practice_mode = self._pending_practice
            self.practice_brief = self._pending_brief
            self._pending_practice = None
            self._pending_brief = None
            self.state = "practice"
            self._emit("practice_started")
            return

        self.state = "listening"
        self._emit("wake_resume")

    def tick(self) -> None:
        """Advance time-based transitions (e.g. closing an expired 10 s confirmation window)."""
        now = self.clock.now()
        if (
            self.state == "awaiting_yes"
            and self._window_expires_at is not None
            and now >= self._window_expires_at
        ):
            self._pending_ticket = None
            self._window_expires_at = None
            self.state = "listening"
            self._emit("confirm_expired")

    def on_speech_end(self, transcript: str) -> Any:
        """Process one completed user utterance after echo filtering and barge-in handling."""
        now = self.clock.now()
        if self.state == "speaking":
            # Barge-in: stop TTS immediately and discard the interrupting utterance.
            self._record_spoken_so_far(now)
            self.tts.stop()
            self._pending_ticket = None
            self._pending_practice = None
            self._pending_brief = None
            self.state = "listening"
            self._emit("barge_in")
            self._emit("wake_resume")
            return None

        if self.echo.drop(transcript, at=now):
            self._emit("echo_dropped")
            return None

        if self.state == "practice":
            if _normalize_phrase(transcript) in EXIT_PRACTICE_PHRASES:
                self.practice_mode = None
                self.practice_brief = None
                self.state = "listening"
                self._emit("practice_ended")
                if hasattr(self.api, "practice_ended"):
                    return self.api.practice_ended()
            return None

        if self.state == "awaiting_yes":
            if self._window_expires_at is not None and now >= self._window_expires_at:
                self._pending_ticket = None
                self._window_expires_at = None
                self.state = "listening"
                self._emit("confirm_expired")
            else:
                ticket = self._pending_ticket
                self._pending_ticket = None
                self._window_expires_at = None
                self.state = "listening"
                return self.api.confirm(ticket, transcript)

        self.state = "thinking"
        return self.api.send_turn(transcript)


class ApiVoiceClient:
    """Async client for `api-voice` over its local Unix domain socket (Phase 12 Task 4)."""

    def __init__(
        self,
        socket_path: Path,
        *,
        service_token: str,
        owner_login: str,
        voice_token: str | None = None,
        timeout_s: float = 12.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.socket_path = Path(socket_path)
        self._timeout_s = float(timeout_s)
        headers: dict[str, str] = {
            "X-Service-Token": service_token,
            "X-TR-User": owner_login,
        }
        if voice_token:
            headers["X-Voice-Token"] = voice_token
        self._headers = headers
        self._owns_client = client is None
        if client is not None:
            self._client = client
        else:
            import httpx

            transport = httpx.AsyncHTTPTransport(uds=str(self.socket_path))
            self._client = httpx.AsyncClient(
                transport=transport,
                base_url="http://localhost",
                headers=headers,
                timeout=self._timeout_s,
                trust_env=False,
                follow_redirects=False,
            )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def start_session(self, device: Literal["mac", "phone", "server"] = "mac") -> int:
        resp = await self._client.post(
            "/v1/jarvis/sessions",
            json={"device": device},
            headers=self._headers,
            timeout=self._timeout_s,
        )
        resp.raise_for_status()
        return int(resp.json()["session_id"])

    async def end_session(self, session_id: int) -> None:
        resp = await self._client.post(
            f"/v1/jarvis/sessions/{session_id}/end",
            headers=self._headers,
            timeout=self._timeout_s,
        )
        resp.raise_for_status()

    async def send_turn(self, session_id: int, transcript: str) -> dict[str, Any]:
        resp = await self._client.post(
            "/v1/jarvis/turn",
            json={"session_id": session_id, "transcript": transcript[:1000]},
            headers=self._headers,
            timeout=self._timeout_s,
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def poll_slow(self, session_id: int, turn_id: int) -> dict[str, Any] | None:
        resp = await self._client.post(
            f"/v1/jarvis/slow/{turn_id}",
            json={"session_id": session_id},
            headers=self._headers,
            timeout=self._timeout_s,
        )
        if resp.status_code == 204:
            return None
        resp.raise_for_status()
        return dict(resp.json())

    async def tts_ended(self, session_id: int, ticket_id: int) -> None:
        resp = await self._client.post(
            "/v1/jarvis/tts-ended",
            json={"session_id": session_id, "ticket_id": ticket_id},
            headers=self._headers,
            timeout=self._timeout_s,
        )
        resp.raise_for_status()

    async def confirm(self, session_id: int, ticket_token: str, utterance: str) -> dict[str, Any]:
        resp = await self._client.post(
            "/v1/jarvis/confirm",
            json={
                "session_id": session_id,
                "ticket_token": ticket_token,
                "utterance": utterance[:200],
            },
            headers=self._headers,
            timeout=self._timeout_s,
        )
        resp.raise_for_status()
        return dict(resp.json())

    async def greeting(
        self, device: Literal["mac", "phone", "server"] = "mac"
    ) -> dict[str, Any] | None:
        resp = await self._client.post(
            "/v1/jarvis/greeting",
            json={"device": device},
            headers=self._headers,
            timeout=self._timeout_s,
        )
        if resp.status_code == 204:
            return None
        resp.raise_for_status()
        return dict(resp.json())


__all__ = [
    "CONFIRM_WINDOW_S",
    "DEFAULT_LEASE_TTL_S",
    "EXIT_PRACTICE_PHRASES",
    "ApiVoiceClient",
    "Clock",
    "GpuLeaseCoordinator",
    "MonotonicClock",
    "State",
    "TtsController",
    "TurnApi",
    "TurnTaking",
    "free_gpu_keeping",
]
