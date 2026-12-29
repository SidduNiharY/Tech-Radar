"""Jarvis routes under `/v1/jarvis` (Phase 12 Task 4, with Task 3 taps and Task 9 greeting).

Every route sits behind the `/v1` owner check (require_caller: service token and owner login),
so a non-owner caller gets nothing. There is no separate `api-voice` service: the plan's routes
live here, in the existing API, and voice-live (Task 5) will call them like the web does.

- `POST /sessions`, `POST /sessions/{id}/end`
- `POST /turn`: stores my turn, queues `jarvis_turn` and waits up to 8 s for the reply;
  otherwise `Let me think about that.` with `slow=True` (the job goes on).
- `POST /slow/{turn_id}`: the answer when it is ready (204 until then, and after 60 s);
  it marks the answer delivered, so it is a POST (GET never writes, SEC-54).
- `POST /tts-ended`: opens the 10 s window of this session's open voice ticket.
- `POST /confirm`: my answer to a voice ticket; a ticket whose action is not a Jarvis action
  gets 403, and only `answer_ticket` can run it.
- `POST /greeting`: today's greeting, once per device (it adds the device to
  `shown_devices`, so a POST); `speak` is false in quiet hours.
- `GET /awaiting`, `GET /recent-changes` (read-only role); `POST /writes/{id}/ticket` makes the
  web ticket for a tap (`jarvis.apply_awaiting`) or an undo (`jarvis.undo`), which
  `POST /v1/tickets/confirm` runs.

Turn texts are never logged; responses carry fixed words on errors.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text

from techradar.api.deps import (
    AppSession,
    AppSettings,
    DbId,
    DeferJob,
    Now,
    RoSession,
    WebSession,
)
from techradar.db.models import JarvisSession, JarvisTurn, JarvisWrite, PendingAction
from techradar.jarvis.greeting import Greeting, is_quiet_hours, load_quiet_hours, render_greeting
from techradar.jarvis.router import MAX_TRANSCRIPT, clean_transcript
from techradar.jarvis.slow import SLOW_WINDOW_S, answer_turn
from techradar.jarvis.tools import (
    TICKET_REPLIES,
    Outcome,
    answer_ticket,
    cancel_open_ticket,
    voice_session_id,
)
from techradar.jarvis.turn import THINKING, TurnReply, existing_reply
from techradar.tickets import TTL_S, Ticket, create_ticket, open_window, token_for
from techradar.voice.jarvis_voice import MAX_VOICE_TURN_B64_CHARS, decode_audio_b64
from techradar.worker.names import JARVIS_TURN, JARVIS_VOICE_TURN

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/jarvis", tags=["jarvis"])

FAST_WAIT_S = 8.0
POLL_S = 0.25
MAX_TURNS_PER_SESSION = 400
RECENT_MAX = 20

Device = Literal["mac", "phone", "server"]


def get_turn_wait() -> float:
    """How long `/turn` waits for the job's reply (tests set 0)."""
    return FAST_WAIT_S


TurnWait = Annotated[float, Depends(get_turn_wait)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=4096)


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


SessionNo = Annotated[int, Field(ge=1, le=2**63 - 1)]


class SessionIn(_In):
    device: Device


class SessionOut(_Out):
    session_id: int


class TurnIn(_In):
    session_id: SessionNo
    transcript: Annotated[str, Field(min_length=1, max_length=MAX_TRANSCRIPT)]


class VoiceTurnIn(BaseModel):
    """Owner-recorded browser audio clip for 100% local Whisper STT + Jarvis turn."""

    model_config = ConfigDict(extra="forbid")

    session_id: SessionNo
    audio_b64: Annotated[str, Field(min_length=16, max_length=MAX_VOICE_TURN_B64_CHARS)]
    want_tts: bool = True


class SessionRef(_In):
    session_id: SessionNo


class TtsEndedIn(_In):
    session_id: SessionNo
    ticket_id: SessionNo


class ConfirmIn(_In):
    session_id: SessionNo
    ticket_token: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    utterance: Annotated[str, Field(max_length=200)]


class ConfirmOut(_Out):
    outcome: Outcome
    say: str | None = None


class GreetingIn(_In):
    device: Device


class GreetingOut(_Out):
    greeting: dict[str, Any]
    text: str
    speak: bool


class WriteOut(_Out):
    write_id: int
    summary: str
    status: str
    at: datetime
    tap_by: datetime | None = None
    can_undo: bool


class TapIn(_In):
    kind: Literal["apply", "undo"]


class TicketOut(_Out):
    ticket: Ticket


# --- sessions ---------------------------------------------------------------------------------


async def _live_session(session: AppSession, session_id: int) -> JarvisSession:
    js = await session.get(JarvisSession, session_id)
    if js is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if js.ended_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This conversation has ended")
    return js


@router.post("/sessions", response_model=SessionOut)
async def start_session(body: SessionIn, session: AppSession, now: Now) -> SessionOut:
    js = JarvisSession(device=body.device, started_at=now)
    session.add(js)
    await session.commit()
    return SessionOut(session_id=js.id)


@router.post("/sessions/{session_id}/end", status_code=status.HTTP_204_NO_CONTENT)
async def end_session(session_id: DbId, session: AppSession, now: Now) -> Response:
    js = await _live_session(session, session_id)
    js.ended_at = now
    await cancel_open_ticket(session, js.id, now)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- turns ------------------------------------------------------------------------------------


async def _with_token(session: AppSession, session_id: int, reply: TurnReply) -> TurnReply:
    if reply.ticket_id is None:
        return reply
    token = await token_for(session, reply.ticket_id, voice_session_id(session_id))
    return reply.model_copy(update={"ticket_token": token})


@router.post("/turn", response_model=TurnReply, response_model_exclude_none=False)
async def turn(
    body: TurnIn, session: AppSession, now: Now, defer: DeferJob, wait_s: TurnWait
) -> TurnReply:
    js = await _live_session(session, body.session_id)
    count = (
        await session.execute(
            select(func.count()).select_from(JarvisTurn).where(JarvisTurn.session_id == js.id)
        )
    ).scalar_one()
    if count >= MAX_TURNS_PER_SESSION:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many turns")
    said = clean_transcript(body.transcript)
    if not said:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Empty transcript")
    sid = js.id
    mine = JarvisTurn(session_id=sid, role="me", text=said, created_at=now)
    session.add(mine)
    await session.flush()
    turn_id = mine.id
    await session.commit()
    try:
        await defer(JARVIS_TURN, {"turn_id": turn_id})
    except Exception:
        logger.error("jarvis turn %d could not be queued", turn_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Service unavailable") from None

    deadline = asyncio.get_running_loop().time() + wait_s
    while True:
        row = await existing_reply(session, turn_id)
        if row is not None and isinstance(row.reply, dict):
            reply = TurnReply.model_validate(row.reply)
            await session.rollback()
            return await _with_token(session, sid, reply)
        await session.rollback()  # a fresh snapshot for the next look
        if asyncio.get_running_loop().time() >= deadline:
            return TurnReply(turn_id=turn_id, say=THINKING, slow=True)
        await asyncio.sleep(POLL_S)


@router.post("/voice-turn", response_model=TurnReply, response_model_exclude_none=False)
async def voice_turn(
    body: VoiceTurnIn, session: AppSession, now: Now, defer: DeferJob, wait_s: TurnWait
) -> TurnReply:
    """Accept a local browser audio clip, validate container magic bytes, and queue local STT."""
    js = await _live_session(session, body.session_id)
    count = (
        await session.execute(
            select(func.count()).select_from(JarvisTurn).where(JarvisTurn.session_id == js.id)
        )
    ).scalar_one()
    if count >= MAX_TURNS_PER_SESSION:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many turns")
    try:
        decode_audio_b64(body.audio_b64)
    except ValueError:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Unsupported or oversized audio clip"
        ) from None
    sid = js.id
    mine = JarvisTurn(session_id=sid, role="me", text="[voice clip]", created_at=now)
    session.add(mine)
    await session.flush()
    turn_id = mine.id
    await session.commit()
    try:
        await defer(
            JARVIS_VOICE_TURN,
            {"turn_id": turn_id, "audio_b64": body.audio_b64, "want_tts": body.want_tts},
        )
    except Exception:
        logger.error("jarvis voice turn %d could not be queued", turn_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Service unavailable") from None

    deadline = asyncio.get_running_loop().time() + wait_s
    while True:
        row = await existing_reply(session, turn_id)
        if row is not None and isinstance(row.reply, dict):
            reply = TurnReply.model_validate(row.reply)
            await session.rollback()
            return await _with_token(session, sid, reply)
        await session.rollback()
        if asyncio.get_running_loop().time() >= deadline:
            return TurnReply(turn_id=turn_id, say=THINKING, slow=True)
        await asyncio.sleep(POLL_S)


@router.post(
    "/slow/{turn_id}",
    response_model=TurnReply,
    responses={204: {"description": "Not ready, or too late (it goes to Telegram)"}},
)
async def slow(turn_id: DbId, body: SessionRef, session: AppSession, now: Now) -> Any:
    mine = await session.get(JarvisTurn, turn_id)
    if mine is None or mine.role != "me" or mine.session_id != body.session_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if now - mine.created_at > timedelta(seconds=SLOW_WINDOW_S):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    ans = await answer_turn(session, turn_id)
    if ans is None or ans.delivered_at is not None or not isinstance(ans.reply, dict):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    ans.delivered_at = now
    reply = TurnReply.model_validate(ans.reply)
    await session.commit()
    return await _with_token(session, body.session_id, reply)


# --- voice tickets ------------------------------------------------------------------------------


@router.post("/tts-ended", status_code=status.HTTP_204_NO_CONTENT)
async def tts_ended(body: TtsEndedIn, session: AppSession, now: Now) -> Response:
    """Jarvis finished speaking the summary: the 10 s window of that ticket starts now.

    Only an unopened, unexpired voice ticket of this session; anything else is ignored
    (204 either way).
    """
    row = (
        await session.execute(
            select(PendingAction.id).where(
                PendingAction.id == body.ticket_id,
                PendingAction.session_id == voice_session_id(body.session_id),
                PendingAction.channel == "voice",
                PendingAction.used_at.is_(None),
                PendingAction.cancelled_at.is_(None),
                PendingAction.expires_at > now + timedelta(seconds=TTL_S["voice"]),
            )
        )
    ).first()
    if row is not None and await open_window(session, body.ticket_id, at=now):
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/confirm", response_model=ConfirmOut)
async def confirm(body: ConfirmIn, session: AppSession, now: Now, defer: DeferJob) -> ConfirmOut:
    action = (
        await session.execute(
            select(PendingAction.action).where(PendingAction.token == body.ticket_token)
        )
    ).scalar_one_or_none()
    if action is not None and not action.startswith("jarvis."):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Forbidden")
    if action is None:
        return ConfirmOut(outcome="expired", say=TICKET_REPLIES["expired"])
    ticket = Ticket(id=0, token=body.ticket_token, summary="", expires_at=now)
    jobs: list[tuple[str, dict[str, Any]]] = []
    outcome = await answer_ticket(session, body.session_id, ticket, body.utterance, now, jobs=jobs)
    await session.commit()
    for name, args in jobs:
        try:
            await defer(name, args)
        except Exception:
            logger.error("jarvis follow-up job %s could not be queued", name)
    return ConfirmOut(outcome=outcome, say=TICKET_REPLIES.get(outcome))


# --- greeting -----------------------------------------------------------------------------------


@router.post(
    "/greeting",
    response_model=GreetingOut,
    responses={204: {"description": "No greeting today, or this device has seen it"}},
)
async def greeting(body: GreetingIn, session: AppSession, now: Now, settings: AppSettings) -> Any:
    local = now.astimezone(ZoneInfo(settings.tz))
    row = (
        await session.execute(
            text(
                "UPDATE techradar.jarvis_greetings "
                "SET shown_devices = array_append(shown_devices, :device) "
                "WHERE date = :day AND NOT (:device = ANY(shown_devices)) "
                "RETURNING greeting"
            ),
            {"device": body.device, "day": local.date()},
        )
    ).first()
    if row is None:
        await session.rollback()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    g = Greeting.model_validate(row[0])
    quiet = is_quiet_hours(local, await load_quiet_hours(session))
    await session.commit()
    return GreetingOut(greeting=g.model_dump(mode="json"), text=render_greeting(g), speak=not quiet)


# --- changes: awaiting taps, recent changes, undo -------------------------------------------------


def _write_out(w: JarvisWrite) -> WriteOut:
    return WriteOut(
        write_id=w.id,
        summary=w.summary,
        status=w.status,
        at=w.at,
        tap_by=w.tap_by,
        can_undo=w.status == "done" and w.inverse_action is not None,
    )


@router.get("/awaiting", response_model=list[WriteOut])
async def awaiting(session: RoSession, now: Now) -> list[WriteOut]:
    rows = (
        await session.execute(
            select(JarvisWrite)
            .where(JarvisWrite.status == "awaiting_tap", JarvisWrite.tap_by > now)
            .order_by(JarvisWrite.id.desc())
            .limit(RECENT_MAX)
        )
    ).scalars()
    return [_write_out(w) for w in rows]


@router.get("/recent-changes", response_model=list[WriteOut])
async def recent_changes(session: RoSession) -> list[WriteOut]:
    rows = (
        await session.execute(select(JarvisWrite).order_by(JarvisWrite.id.desc()).limit(RECENT_MAX))
    ).scalars()
    return [_write_out(w) for w in rows]


@router.post("/writes/{write_id}/ticket", response_model=TicketOut)
async def tap_ticket(
    write_id: DbId, body: TapIn, session: AppSession, now: Now, session_id: WebSession
) -> TicketOut:
    """A web ticket (60 s, this tab only) to apply a big change or undo a done one."""
    w = await session.get(JarvisWrite, write_id)
    if w is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if body.kind == "apply":
        ok = w.status == "awaiting_tap" and w.tap_by is not None and w.tap_by > now
        action, summary = "jarvis.apply_awaiting", w.summary
    else:
        ok = w.status == "done" and w.inverse_action is not None
        action, summary = "jarvis.undo", f"Undo: {w.summary}"
    if not ok:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    ticket = await create_ticket(
        session,
        session_id=session_id,
        channel="web",
        action=action,
        args={"write_id": w.id},
        summary=summary,
        now=now,
    )
    await session.commit()
    return TicketOut(ticket=ticket)


__all__ = ["FAST_WAIT_S", "get_turn_wait", "router"]
