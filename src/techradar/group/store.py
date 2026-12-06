"""Study group mode, database side (Phase 9 Task 2).

The allowlist lives in `study_groups`. A row is written only when the owner adds the bot to a
group (`pending`) and becomes `approved` only by the owner's own tap or command; nothing a group
or its members send can add, approve or keep a group. Everything a group is ever sent goes
through `enqueue_group`, which takes only `GROUP_MESSAGE_KINDS` and only approved groups, and
the outbox checks it again before sending (`messaging/outbox.py`).

Quiz polls come only from active MCQs made from verified facts (the news), never from library
chunks, which may be the owner's own books and notes. Members are stored as `member_hash`.

SEC: SEC-26. The caller commits.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import (
    MCQ,
    DeepDive,
    Fact,
    GroupAnswer,
    GroupMember,
    GroupPoll,
    Outbox,
    StudyGroup,
)
from techradar.group.group import (
    GROUP_MESSAGE_KINDS,
    clean_display_name,
    leaderboard,
    member_hash,
)
from techradar.messaging.outbox import enqueue_message
from techradar.security.text import sanitize_text

logger = logging.getLogger(__name__)

GroupStatus = Literal["approved", "pending"]

# Telegram's quiz poll limits.
POLL_QUESTION_CHARS = 300
POLL_OPTION_CHARS = 100
POLL_EXPLANATION_CHARS = 200
POLL_MAX_OPTIONS = 10
GD_TOPIC_CHARS = 120
TITLE_CHARS = 64
MAX_PENDING = 5  # pending requests kept at once; more are not recorded
LEADERBOARD_DAYS = 7
POLL_PLACEHOLDER = "(quiz poll)"


# --- the allowlist ----------------------------------------------------------------------


def clean_title(title: str | None) -> str:
    """A group's title as one plain line for the owner's /groups list."""
    return " ".join(sanitize_text(title or "").split())[:TITLE_CHARS]


async def group_status(session: AsyncSession, chat_id: int) -> GroupStatus | None:
    """`approved`, `pending`, or None for a group the owner never added."""
    status = await session.scalar(select(StudyGroup.status).where(StudyGroup.chat_id == chat_id))
    return status if status in ("approved", "pending") else None  # type: ignore[return-value]


async def approved_group_ids(session: AsyncSession) -> frozenset[int]:
    rows = await session.scalars(select(StudyGroup.chat_id).where(StudyGroup.status == "approved"))
    return frozenset(int(r) for r in rows)


async def request_group(
    session: AsyncSession, chat_id: int, title: str | None, *, now: datetime
) -> StudyGroup | None:
    """Record a group the owner added the bot to, as `pending`.

    The caller has checked that the owner (the Telegram account that added the bot) did it.
    Returns the row (existing or new), or None when too many requests are pending.
    """
    if chat_id >= 0:
        return None
    existing = await session.scalar(select(StudyGroup).where(StudyGroup.chat_id == chat_id))
    if existing is not None:
        return existing
    pending = await session.scalar(
        select(func.count()).select_from(StudyGroup).where(StudyGroup.status == "pending")
    )
    if (pending or 0) >= MAX_PENDING:
        logger.warning("too many pending study groups; not recording another")
        return None
    row = StudyGroup(chat_id=chat_id, title=clean_title(title), status="pending", created_at=now)
    session.add(row)
    await session.flush()
    return row


async def approve_group(session: AsyncSession, row_id: int, *, now: datetime) -> StudyGroup | None:
    """The owner's tap: a pending group becomes approved. Only reached after the owner check."""
    row = await session.get(StudyGroup, row_id)
    if row is None:
        return None
    if row.status != "approved":
        row.status = "approved"
        row.decided_at = now
        await session.flush()
    return row


async def remove_group(session: AsyncSession, row_id: int) -> int | None:
    """The owner's tap: forget a group (pending or approved). Returns its chat id."""
    row = await session.get(StudyGroup, row_id)
    if row is None:
        return None
    chat_id = row.chat_id
    await session.execute(delete(StudyGroup).where(StudyGroup.id == row_id))
    await session.flush()
    return chat_id


async def list_groups(session: AsyncSession) -> list[StudyGroup]:
    return list(await session.scalars(select(StudyGroup).order_by(StudyGroup.id)))


def groups_listing(rows: Sequence[StudyGroup]) -> tuple[str, list[list[tuple[str, str]]]]:
    """The owner's /groups text and buttons as (label, callback data) rows."""
    if not rows:
        return (
            "No study groups. Add the bot to your group, then approve it here.",
            [],
        )
    lines = ["Study groups:"]
    buttons: list[list[tuple[str, str]]] = []
    for r in rows:
        name = r.title or "untitled"
        lines.append(f"{r.id}. {name} ({r.status})")
        if r.status == "pending":
            buttons.append(
                [(f"Approve {r.id}", f"grp_ok:{r.id}"), (f"Reject {r.id}", f"grp_no:{r.id}")]
            )
        else:
            buttons.append([(f"Remove {r.id}", f"grp_rm:{r.id}")])
    return "\n".join(lines), buttons


# --- what a group may be sent -----------------------------------------------------------


def _group_text(payload: dict[str, Any]) -> str:
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("group message needs text")
    return text[:4096]


async def enqueue_group(
    session: AsyncSession, group_id: int, kind: str, payload: dict[str, Any]
) -> int:
    """Queue one message for an approved study group.

    Raises ValueError when `kind` isn't in `GROUP_MESSAGE_KINDS`, the group isn't approved,
    or the payload doesn't fit the kind. A `quiz_poll` carries only an MCQ id; the poll is
    built from that MCQ when it is sent.
    """
    if kind not in GROUP_MESSAGE_KINDS:
        raise ValueError(f"not a group message kind: {kind!r}")
    if await group_status(session, group_id) != "approved":
        raise ValueError("not an approved study group")
    if kind == "quiz_poll":
        mcq_id = payload.get("mcq_id")
        if not isinstance(mcq_id, int) or isinstance(mcq_id, bool):
            raise ValueError("quiz_poll needs an mcq_id")
        if await group_mcq(session, mcq_id) is None:
            raise ValueError("that MCQ can't go to a group")
        return await enqueue_message(
            session, group_id, POLL_PLACEHOLDER, purpose=kind, kind="poll", ref_id=mcq_id
        )
    return await enqueue_message(session, group_id, _group_text(payload), purpose=kind)


class PollSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    question: str
    options: list[str]
    correct_option_id: int
    explanation: str


def poll_spec(mcq: MCQ) -> PollSpec | None:
    """The quiz poll for an MCQ, or None when it doesn't fit Telegram's limits."""
    options = mcq.options if isinstance(mcq.options, list) else []
    if not (2 <= len(options) <= POLL_MAX_OPTIONS):
        return None
    if not all(isinstance(o, str) and 0 < len(o) <= POLL_OPTION_CHARS for o in options):
        return None
    if not (0 < len(mcq.question) <= POLL_QUESTION_CHARS):
        return None
    if not (0 <= mcq.answer_index < len(options)):
        return None
    return PollSpec(
        question=mcq.question,
        options=list(options),
        correct_option_id=mcq.answer_index,
        explanation=(mcq.explanation or "")[:POLL_EXPLANATION_CHARS],
    )


def _group_mcq_filter() -> Any:
    """Active MCQs made from a verified, current fact: never from a library chunk."""
    verified = select(Fact.id).where(Fact.status == "verified", Fact.superseded_by.is_(None))
    return (
        MCQ.status == "active",
        MCQ.fact_id.is_not(None),
        MCQ.chunk_id.is_(None),
        MCQ.fact_id.in_(verified),
    )


async def group_mcq(session: AsyncSession, mcq_id: int) -> MCQ | None:
    """The MCQ when it may go to a group and fits a poll; None otherwise."""
    mcq = await session.scalar(select(MCQ).where(MCQ.id == mcq_id, *_group_mcq_filter()))
    if mcq is None or poll_spec(mcq) is None:
        return None
    return mcq


async def pick_group_mcq(session: AsyncSession, group_id: int) -> MCQ | None:
    """The newest group-safe MCQ this group hasn't been sent yet."""
    sent = select(GroupPoll.mcq_id).where(GroupPoll.group_id == group_id)
    queued = select(Outbox.ref_id).where(
        Outbox.chat_id == group_id, Outbox.purpose == "quiz_poll", Outbox.ref_id.is_not(None)
    )
    rows = await session.scalars(
        select(MCQ)
        .where(*_group_mcq_filter(), MCQ.id.not_in(sent), MCQ.id.not_in(queued))
        .order_by(MCQ.id.desc())
        .limit(20)
    )
    for mcq in rows:
        if poll_spec(mcq) is not None:
            return mcq
    return None


async def record_poll(session: AsyncSession, poll_id: str, mcq_id: int, group_id: int) -> None:
    """Remember a sent quiz poll, so its answers can be matched to the group and MCQ."""
    await session.execute(
        insert(GroupPoll)
        .values(poll_id=str(poll_id)[:128], mcq_id=mcq_id, group_id=group_id)
        .on_conflict_do_nothing(index_elements=["poll_id"])
    )


async def record_poll_answer(
    session: AsyncSession,
    poll_id: str,
    user_id: int,
    option_ids: Sequence[int],
    display_name: str | None,
    salt: str,
) -> bool:
    """Store one member's first answer to one of our group quiz polls.

    Only polls we sent to a group that is still approved count; anything else (a stranger's
    poll, a forged update, a removed group) is ignored. The member is stored by hash only.
    """
    if not option_ids:
        return False  # a retracted vote
    poll = await session.get(GroupPoll, str(poll_id)[:128])
    if poll is None or await group_status(session, poll.group_id) != "approved":
        return False
    mcq = await session.get(MCQ, poll.mcq_id)
    if mcq is None:
        return False
    who = member_hash(user_id, salt)
    correct = int(option_ids[0]) == mcq.answer_index
    await session.execute(
        insert(GroupAnswer)
        .values(poll_id=poll.poll_id, member_hash=who, correct=correct)
        .on_conflict_do_nothing(index_elements=["poll_id", "member_hash"])
    )
    name = clean_display_name(display_name)
    await session.execute(
        insert(GroupMember)
        .values(member_hash=who, display_name=name)
        .on_conflict_do_update(index_elements=["member_hash"], set_={"display_name": name})
    )
    return True


async def leaderboard_rows(
    session: AsyncSession, group_id: int, *, now: datetime, days: int = LEADERBOARD_DAYS
) -> list[tuple[str, int]]:
    """(display name, correct answers) for one group's polls of the last `days` days."""
    points = func.count().label("points")
    stmt = (
        select(GroupMember.display_name, points)
        .select_from(GroupAnswer)
        .join(GroupPoll, GroupPoll.poll_id == GroupAnswer.poll_id)
        .join(GroupMember, GroupMember.member_hash == GroupAnswer.member_hash)
        .where(
            GroupPoll.group_id == group_id,
            GroupPoll.sent_at >= now - timedelta(days=days),
            GroupAnswer.correct.is_(True),
        )
        .group_by(GroupMember.member_hash, GroupMember.display_name)
        .order_by(points.desc(), GroupMember.display_name)
    )
    return [(str(name), int(n)) for name, n in (await session.execute(stmt)).all()]


async def leaderboard_text(session: AsyncSession, group_id: int, *, now: datetime) -> str:
    return leaderboard(await leaderboard_rows(session, group_id, now=now))


# --- job bodies (the worker commits) ----------------------------------------------------


async def run_group_quiz(session: AsyncSession) -> int:
    """Daily: one quiz poll for every approved group. Returns how many were queued."""
    queued = 0
    for group_id in sorted(await approved_group_ids(session)):
        mcq = await pick_group_mcq(session, group_id)
        if mcq is None:
            continue
        await enqueue_group(session, group_id, "quiz_poll", {"mcq_id": mcq.id})
        queued += 1
    return queued


async def run_group_leaderboard(session: AsyncSession, *, now: datetime) -> int:
    """Weekly: the leaderboard to every approved group that answered something this week."""
    sent = 0
    for group_id in sorted(await approved_group_ids(session)):
        rows = await leaderboard_rows(session, group_id, now=now)
        if not rows:
            continue
        await enqueue_group(session, group_id, "leaderboard", {"text": leaderboard(rows)})
        sent += 1
    return sent


def gd_topic_text(topic: str) -> str:
    clean = " ".join(sanitize_text(topic).split())[:GD_TOPIC_CHARS]
    return f"💬 Discussion topic this week: {clean}"


async def run_group_gd_topic(session: AsyncSession, *, now: datetime) -> int:
    """Weekly: this week's deep-dive title as the group discussion topic (title only)."""
    topic = await session.scalar(
        select(DeepDive.topic)
        .where(DeepDive.created_at >= now - timedelta(days=7))
        .order_by(DeepDive.created_at.desc())
        .limit(1)
    )
    if not topic or not str(topic).strip():
        return 0
    text = gd_topic_text(str(topic))
    sent = 0
    for group_id in sorted(await approved_group_ids(session)):
        await enqueue_group(session, group_id, "gd_topic", {"text": text})
        sent += 1
    return sent
