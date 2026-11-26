"""Permission levels, voice tickets and the write limit (Phase 12 Task 3). SEC-46, SEC-56.

- **Read** skills run at once.
- **Write**: the skill returns a `PendingWrite`; `ticket_for` stores a voice ticket bound to the
  exact action and arguments; nothing changes until `answer_ticket` hears a whole-utterance
  "yes" inside the 10 s window that opens when Jarvis finishes speaking.
- **Big** (more than 3 plan lines moved or removed): after the "yes" it waits in
  `jarvis_writes` as `awaiting_tap` until a tap on the Jarvis screen within 60 s.
- **Never**: there is no tool for messages, purchases, settings, deleting notes or files,
  downloads or anything outside the app.
- **Limit**: at most 5 confirmed writes a minute, 20 per Jarvis session and 50 a day, counted in
  `jarvis_writes` under one advisory lock, so two confirms at once cannot both slip past it.

Every write that runs is stored in `jarvis_writes` with its inverse, so it can be undone.
Functions flush only; the caller commits, then queues `jobs` (the follow-up worker jobs).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import JarvisWrite, PendingAction
from techradar.jarvis.actions import (
    ActionRefused,
    Job,
    followup_job,
    inverse_of,
    is_big,
    voice_actions,
)
from techradar.jarvis.router import normalise
from techradar.jarvis.skill_impl import (
    ask,
    coach,
    exams,
    library,
    news,
    plan,
    progress,
    quiz,
    status,
    teach,
)
from techradar.jarvis.skill_impl.ask import Answerer
from techradar.jarvis.skills import (
    PROPOSABLE_ACTIONS,
    AskArgs,
    CoachArgs,
    ExamsArgs,
    LibraryArgs,
    NewsArgs,
    PendingWrite,
    PlanArgs,
    ProgressArgs,
    QuizArgs,
    Skill,
    SkillCall,
    SkillResult,
    StatusArgs,
    TeachArgs,
)
from techradar.tickets import TTL_S, Ticket, confirm_ticket, create_ticket, run_confirmed

logger = logging.getLogger(__name__)

SPEAK_S = 60  # time to speak the summary before the 10 s window opens (open_window starts it)
TAP_S = 60  # a big change waits this long for its tap
MAX_WRITES_PER_MINUTE = 5
MAX_WRITES_PER_SESSION = 20
MAX_WRITES_PER_DAY = 50
WRITE_LOCK_KEY = 0x4A41525649_5752  # "JARVIS" "WR": one lock for every Jarvis write count
SKILL_FAILED = "Sorry, something went wrong with that."


def voice_session_id(jarvis_session_id: int) -> str:
    return f"voice:{int(jarvis_session_id)}"


# --- skills ---------------------------------------------------------------------------------


@dataclass
class SkillContext:
    """What a skill may use. There is no model handle for the router here, and no writer."""

    session: AsyncSession
    jarvis_session_id: int
    now: datetime
    answer: Answerer | None = None  # the ask skill's grounded answer within the fast budget
    vault_root: Path | None = None
    extra: dict[str, Any] = field(default_factory=dict)


SkillFn = Callable[[BaseModel, SkillContext], Awaitable[SkillResult]]


def _as[T: BaseModel](a: BaseModel, kind: type[T]) -> T:
    if not isinstance(a, kind):
        raise TypeError("arguments of another skill")
    return a


async def _news(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, NewsArgs)
    section = a.section.value if a.section is not None else None
    return await news.run(c.session, c.now, section=section, item=a.item)


async def _ask(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, AskArgs)
    return await ask.run(c.session, c.now, question=a.question, book=a.book, answer=c.answer)


async def _teach(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, TeachArgs)
    return await teach.run(
        c.session, c.now, topic=a.topic, minutes=a.minutes, vault_root=c.vault_root
    )


async def _quiz(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, QuizArgs)
    return await quiz.run(c.session, c.now, kind=a.kind, count=a.count)


async def _plan(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, PlanArgs)
    return await plan.propose(c.session, c.now, a)


async def _library(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, LibraryArgs)
    if a.op == "mark_read":
        if a.book is None or a.chapter is None:
            raise TypeError("mark_read needs a book and a chapter")
        return await library.propose_mark_read(c.session, a.book, a.chapter)
    return await library.run(c.session, c.now, book=a.book)


async def _exams(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, ExamsArgs)
    return await exams.run(c.session, c.now, op=a.op, exam=a.exam)


async def _progress(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, ProgressArgs)
    goal = a.goal.value if a.goal is not None else None
    return await progress.run(c.session, c.now, goal=goal)


async def _coach(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, CoachArgs)
    return await coach.run(c.session, c.now, mode=a.mode, vault_root=c.vault_root)


async def _status(a: BaseModel, c: SkillContext) -> SkillResult:
    a = _as(a, StatusArgs)
    return await status.run(c.session, c.now)


SKILLS: dict[Skill, SkillFn] = {
    Skill.NEWS: _news,
    Skill.ASK: _ask,
    Skill.TEACH: _teach,
    Skill.QUIZ: _quiz,
    Skill.PLAN: _plan,
    Skill.LIBRARY: _library,
    Skill.EXAMS: _exams,
    Skill.PROGRESS: _progress,
    Skill.COACH: _coach,
    Skill.STATUS: _status,
}

Level = Literal["read", "write", "big"]


def level_of(call: SkillCall) -> Level:
    a = call.args
    if isinstance(a, PlanArgs) and a.op != "read":
        if a.op in ("move", "remove") and len(a.items) > 3:
            return "big"
        return "write"
    if isinstance(a, LibraryArgs) and a.op == "mark_read":
        return "write"
    return "read"


async def execute(
    call: SkillCall, ctx: SkillContext, skills: dict[Skill, SkillFn] = SKILLS
) -> SkillResult:
    """Run the skill. A skill never writes; a write comes back as `pending` only.

    - A read-level call can never carry a pending write (it is dropped).
    - The inverse and the big flag are worked out from the action and its arguments here,
      never taken from the skill.
    - A skill that fails says `SKILL_FAILED` (logged by type only, never with my words).
    """
    level = level_of(call)
    try:
        result = await skills[call.skill](call.args, ctx)
    except Exception as exc:
        logger.warning("jarvis skill %s failed: %s", call.skill.value, type(exc).__name__)
        return SkillResult(say=SKILL_FAILED)
    p = result.pending
    if p is None:
        return result
    if level == "read":
        logger.warning("jarvis read skill %s proposed a write; dropped", call.skill.value)
        return result.model_copy(update={"pending": None})
    inv_action, inv_args = inverse_of(p.action, p.args)
    fixed = p.model_copy(
        update={
            "big": level == "big" or is_big(p.action, p.args),
            "inverse_action": inv_action,
            "inverse_args": inv_args,
        }
    )
    return result.model_copy(update={"pending": fixed})


async def ticket_for(
    session: AsyncSession, jarvis_session_id: int, p: PendingWrite, now: datetime
) -> Ticket:
    """A voice ticket for exactly this change. Its 10 s window opens on `open_window`."""
    if p.action not in PROPOSABLE_ACTIONS:  # PendingWrite checks this too
        raise ValueError("not a Jarvis write")
    return await create_ticket(
        session,
        session_id=voice_session_id(jarvis_session_id),
        channel="voice",
        action=p.action,
        args=p.args,
        summary=p.summary,
        now=now,
        starts_at=now + timedelta(seconds=SPEAK_S),
    )


# --- hearing a yes ------------------------------------------------------------------------------

YES = {"yes", "yeah", "yes please", "do it", "confirm", "go ahead"}
NO = {"no", "cancel", "don't", "stop"}
_YES = frozenset(normalise(x) for x in YES)
_NO = frozenset(normalise(x) for x in NO)


def heard(utterance: str) -> Literal["yes", "no", "other"]:
    """A whole-utterance match only: "yes, and also delete my notes" is not a yes."""
    said = normalise(utterance)
    if said in _YES:
        return "yes"
    if said in _NO:
        return "no"
    return "other"


Outcome = Literal["done", "needs_tap", "cancelled", "expired", "other", "rate_limited"]

TICKET_REPLIES: dict[Outcome, str] = {
    "done": "Done.",
    "needs_tap": "Please confirm that on screen.",
    "cancelled": "Okay, I won't.",
    "expired": "That request timed out. Ask me again if you still want it.",
    "rate_limited": "That's a lot of changes in a minute. Please wait a moment.",
}
NOTHING_PENDING = "There's nothing waiting for a yes right now."

_COUNTED = ("done", "awaiting_tap", "undone")


async def write_allowed(session: AsyncSession, jarvis_session_id: int, now: datetime) -> bool:
    """Fewer than 5 confirmed writes in the last 60 s, 20 in this session and 50 in 24 hours."""
    counted = JarvisWrite.status.in_(_COUNTED)

    async def count(*where: Any) -> int:
        stmt = select(func.count()).select_from(JarvisWrite).where(counted, *where)
        return int((await session.execute(stmt)).scalar_one())

    if await count(JarvisWrite.at > now - timedelta(seconds=60)) >= MAX_WRITES_PER_MINUTE:
        return False
    if await count(JarvisWrite.at > now - timedelta(hours=24)) >= MAX_WRITES_PER_DAY:
        return False
    in_session = JarvisWrite.ticket_id.in_(
        select(PendingAction.id).where(
            PendingAction.session_id == voice_session_id(jarvis_session_id)
        )
    )
    return await count(in_session) < MAX_WRITES_PER_SESSION


async def voice_ticket(
    session: AsyncSession, jarvis_session_id: int, token: str
) -> PendingAction | None:
    """The ticket with this token, only if it belongs to this Jarvis session's voice channel."""
    return (
        await session.execute(
            select(PendingAction).where(
                PendingAction.token == token,
                PendingAction.session_id == voice_session_id(jarvis_session_id),
                PendingAction.channel == "voice",
            )
        )
    ).scalar_one_or_none()


async def cancel_open_ticket(session: AsyncSession, jarvis_session_id: int, now: datetime) -> int:
    """Cancel this session's open voice ticket (a new request replaces it). Returns the count."""
    done = await session.execute(
        update(PendingAction)
        .where(
            PendingAction.session_id == voice_session_id(jarvis_session_id),
            PendingAction.used_at.is_(None),
            PendingAction.cancelled_at.is_(None),
        )
        .values(cancelled_at=now)
        .execution_options(synchronize_session=False)
    )
    return int(done.rowcount or 0)  # type: ignore[attr-defined]


async def open_ticket(
    session: AsyncSession, jarvis_session_id: int, now: datetime
) -> PendingAction | None:
    """This session's ticket that is still open (not used, not cancelled, not expired)."""
    return (
        await session.execute(
            select(PendingAction).where(
                PendingAction.session_id == voice_session_id(jarvis_session_id),
                PendingAction.used_at.is_(None),
                PendingAction.cancelled_at.is_(None),
                PendingAction.expires_at > now,
            )
        )
    ).scalar_one_or_none()


async def _cancel(session: AsyncSession, row: PendingAction, now: datetime) -> None:
    await session.execute(
        update(PendingAction)
        .where(PendingAction.id == row.id, PendingAction.used_at.is_(None))
        .values(cancelled_at=now)
        .execution_options(synchronize_session=False)
    )


async def answer_ticket(
    session: AsyncSession,
    jarvis_session_id: int,
    ticket: Ticket,
    utterance: str,
    now: datetime,
    *,
    jobs: list[Job] | None = None,
) -> Outcome:
    """My answer to a voice ticket. Only a whole "yes" inside the open window changes anything.

    - another session's ticket, a web or Telegram ticket, a used, cancelled or expired one, or
      one whose stored arguments no longer match their hash: `expired`, nothing changes;
    - before the window opens (Jarvis is still speaking), or anything but yes or no: the
      ticket is cancelled and the words count as a new request (`other`);
    - "no": cancelled;
    - "yes" over the write limit: cancelled, `rate_limited`;
    - "yes" to a big change: stored as `awaiting_tap` (tap within 60 s), `needs_tap`;
    - "yes": the stored change runs once and is stored as `done` with its inverse.
    """
    row = (
        await session.execute(
            select(PendingAction).where(PendingAction.token == ticket.token).with_for_update()
        )
    ).scalar_one_or_none()
    sid = voice_session_id(jarvis_session_id)
    if (
        row is None
        or row.session_id != sid
        or row.channel != "voice"
        or row.action not in PROPOSABLE_ACTIONS
        or row.used_at is not None
        or row.cancelled_at is not None
    ):
        return "expired"
    if row.expires_at - now > timedelta(seconds=TTL_S["voice"]):
        await _cancel(session, row, now)
        return "other"
    said = heard(utterance)
    if said == "other":
        await _cancel(session, row, now)
        return "other"
    if said == "no":
        await _cancel(session, row, now)
        return "cancelled"
    if row.expires_at <= now:
        return "expired"

    await session.execute(select(func.pg_advisory_xact_lock(WRITE_LOCK_KEY)))
    if not await write_allowed(session, jarvis_session_id, now):
        await _cancel(session, row, now)
        return "rate_limited"

    action, args = row.action, dict(row.args) if isinstance(row.args, dict) else {}
    big = is_big(action, args)
    inv_action, inv_args = inverse_of(action, args)
    try:
        async with session.begin_nested():
            if big:
                result = await confirm_ticket(
                    session, token=row.token, session_id=sid, action=action, args=args, now=now
                )
            else:
                result, _ = await run_confirmed(
                    session, row.token, sid, now, actions=voice_actions(now)
                )
            if result != "ok":
                return "expired"
            session.add(
                JarvisWrite(
                    ticket_id=row.id,
                    action=action,
                    args=args,
                    inverse_action=inv_action,
                    inverse_args=inv_args,
                    summary=row.summary,
                    status="awaiting_tap" if big else "done",
                    tap_by=now + timedelta(seconds=TAP_S) if big else None,
                    at=now,
                )
            )
            await session.flush()
    except ActionRefused:
        logger.info("jarvis write %s refused at run time", action)
        await _cancel(session, row, now)
        return "expired"
    if big:
        return "needs_tap"
    job = followup_job(action, args)
    if job is not None and jobs is not None:
        jobs.append(job)
    return "done"


__all__ = [
    "MAX_WRITES_PER_DAY",
    "MAX_WRITES_PER_MINUTE",
    "MAX_WRITES_PER_SESSION",
    "NO",
    "NOTHING_PENDING",
    "SKILLS",
    "SKILL_FAILED",
    "TICKET_REPLIES",
    "YES",
    "Level",
    "Outcome",
    "SkillContext",
    "answer_ticket",
    "cancel_open_ticket",
    "execute",
    "heard",
    "level_of",
    "open_ticket",
    "ticket_for",
    "voice_session_id",
    "voice_ticket",
    "write_allowed",
]
