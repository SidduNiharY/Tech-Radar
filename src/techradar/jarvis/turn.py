"""One Jarvis turn, run by the `jarvis_turn` job in the worker (Phase 12 Task 4). SEC-45, SEC-46.

The API stores my turn and queues this job; the job:

1. loads my turn (a turn of an ended session gets `ENDED`);
2. a lone "yes" or "no" never confirms anything here (only `/confirm` does): it cancels the
   session's open ticket, if any, and gets `NOTHING_PENDING`; any other turn also cancels it
   first (a new request replaces the old one, SEC-56);
   "remember this" proposes the `jarvis.remember` write (Task 10) without the router;
3. builds the `TurnContext` from the last Jarvis turn (two plain values, never its text);
4. runs `route` on my words only, then `execute`; `None` from `route` gets `CANT`;
5. creates a voice ticket for a pending write (`ticket_for`);
6. stores the Jarvis turn (`reply_to`, `reply`) and sends `NOTIFY jarvis_reply`.

The stored reply never holds the ticket token; the API reads it from `pending_actions` for the
session that asked. Logs carry ids and skill names, never my words or Jarvis's.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import JarvisSession, JarvisTurn
from techradar.jarvis.memory import is_remember, remember_write
from techradar.jarvis.router import route
from techradar.jarvis.skill_impl.ask import Answerer
from techradar.jarvis.skills import CANT, MAX_LIST, Skill, SkillResult, TurnContext
from techradar.jarvis.tools import (
    NOTHING_PENDING,
    SkillContext,
    cancel_open_ticket,
    execute,
    heard,
    ticket_for,
)
from techradar.llm.client import Completer
from techradar.voice_live.briefs import Mode as PracticeMode
from techradar.voice_live.briefs import SessionBrief

logger = logging.getLogger(__name__)

THINKING = "Let me think about that."
ENDED = "This conversation has ended. Start a new one to talk to me."
MAX_TEXT = 2000


class TurnReply(BaseModel):
    """What Jarvis answers to one of my turns (`turn_id` is my turn's id)."""

    model_config = ConfigDict(extra="forbid")

    turn_id: int
    say: str
    ticket_id: int | None = None
    ticket_token: str | None = None
    slow: bool = False
    practice: PracticeMode | None = None
    brief: SessionBrief | None = None
    transcript: str | None = None
    audio_b64: str | None = None
    audio_mime: str | None = None
    # The book of a slow `ask` (for the `jarvis_slow` job); never stored or sent.
    doc_id: int | None = Field(default=None, exclude=True)


@dataclass
class TurnDeps:
    completer: Completer
    answer: Answerer | None = None
    vault_root: Path | None = None


async def turn_context(session: AsyncSession, jarvis_session_id: int) -> TurnContext:
    """`last_skill` and `last_list_len` of the session's last Jarvis turn, as plain values."""
    row = (
        await session.execute(
            select(JarvisTurn.skill, JarvisTurn.list_len)
            .where(JarvisTurn.session_id == jarvis_session_id, JarvisTurn.role == "jarvis")
            .order_by(JarvisTurn.id.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return TurnContext(last_skill=None, last_list_len=None)
    skill = row.skill if row.skill in {s.value for s in Skill} else None
    n = row.list_len if isinstance(row.list_len, int) and 0 <= row.list_len <= MAX_LIST else None
    return TurnContext(last_skill=Skill(skill) if skill else None, last_list_len=n)


async def existing_reply(session: AsyncSession, turn_id: int) -> JarvisTurn | None:
    """The first Jarvis turn that answers my turn (a retried job does not answer twice)."""
    return (
        await session.execute(
            select(JarvisTurn)
            .where(JarvisTurn.reply_to == turn_id, JarvisTurn.role == "jarvis")
            .order_by(JarvisTurn.id)
            .limit(1)
        )
    ).scalar_one_or_none()


async def store_reply(
    session: AsyncSession,
    mine: JarvisTurn,
    reply: TurnReply,
    now: datetime,
    *,
    skill: str | None = None,
    list_len: int | None = None,
) -> JarvisTurn:
    stored = reply.model_copy(update={"ticket_token": None})
    row = JarvisTurn(
        session_id=mine.session_id,
        role="jarvis",
        text=reply.say[:MAX_TEXT],
        skill=skill,
        list_len=list_len,
        ticket_id=reply.ticket_id,
        reply_to=mine.id,
        reply=stored.model_dump(mode="json"),
        created_at=now,
    )
    session.add(row)
    await session.flush()
    await session.execute(text("SELECT pg_notify('jarvis_reply', :id)"), {"id": str(mine.id)})
    return row


async def run_turn(session: AsyncSession, turn_id: int, deps: TurnDeps, now: datetime) -> TurnReply:
    """Answer my turn once. Flushes only; the job commits."""
    mine = await session.get(JarvisTurn, turn_id)
    if mine is None or mine.role != "me":
        raise LookupError("no such turn of mine")
    done = await existing_reply(session, turn_id)
    if done is not None and isinstance(done.reply, dict):
        return TurnReply.model_validate(done.reply)

    js = await session.get(JarvisSession, mine.session_id)
    if js is None or js.ended_at is not None:
        reply = TurnReply(turn_id=turn_id, say=ENDED)
        await store_reply(session, mine, reply, now)
        return reply

    sid = js.id
    await cancel_open_ticket(session, sid, now)  # a new turn replaces any open request
    skill: Skill | None = None
    if heard(mine.text) != "other":
        result = SkillResult(say=NOTHING_PENDING)
    elif is_remember(mine.text):  # Task 10: a fixed phrase, no router, and a write
        result = await remember_write(session, sid, before=turn_id)
    else:
        call = await route(deps.completer, mine.text, await turn_context(session, sid))
        if call is None:
            result = SkillResult(say=CANT)
        else:
            skill = call.skill
            ctx = SkillContext(
                session=session,
                jarvis_session_id=sid,
                now=now,
                answer=deps.answer,
                vault_root=deps.vault_root,
            )
            result = await execute(call, ctx)

    ticket = await ticket_for(session, sid, result.pending, now) if result.pending else None
    if result.quiz is not None:
        js.quiz = result.quiz
    if result.practice is not None:
        js.practice = result.practice
    reply = TurnReply(
        turn_id=turn_id,
        say=result.say,
        ticket_id=ticket.id if ticket else None,
        slow=result.slow,
        practice=result.practice,
        brief=result.brief,
        doc_id=result.doc_id,
    )
    await store_reply(
        session,
        mine,
        reply,
        now,
        skill=skill.value if skill else None,
        list_len=result.list_len,
    )
    logger.info(
        "jarvis turn %d: skill=%s pending=%s slow=%s",
        turn_id,
        skill.value if skill else "-",
        bool(ticket),
        result.slow,
    )
    return reply


__all__ = [
    "ENDED",
    "THINKING",
    "TurnDeps",
    "TurnReply",
    "existing_reply",
    "run_turn",
    "store_reply",
    "turn_context",
]
