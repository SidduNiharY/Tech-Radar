"""Study group mode against Postgres (Phase 9 Task 2). Runs on the server (`make test-db`).

SEC: SEC-26.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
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
from techradar.group.group import member_hash
from techradar.group.store import (
    MAX_PENDING,
    approve_group,
    approved_group_ids,
    enqueue_group,
    group_mcq,
    group_status,
    leaderboard_rows,
    pick_group_mcq,
    record_poll,
    record_poll_answer,
    remove_group,
    request_group,
    run_group_gd_topic,
    run_group_leaderboard,
    run_group_quiz,
)
from techradar.messaging.outbox import enqueue_message, send_pending

pytestmark = pytest.mark.db

OWNER = 4242
GROUP = -100777000111
OTHER_GROUP = -100777000222
MEMBER = 9001
SALT = "a-test-salt-that-is-long-enough"
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


async def _approved(session: AsyncSession, chat_id: int = GROUP) -> StudyGroup:
    row = await request_group(session, chat_id, "Exam prep", now=NOW)
    assert row is not None
    await approve_group(session, row.id, now=NOW)
    return row


async def _mcq(
    session: AsyncSession, *, verified: bool = True, option: str = "Six point five"
) -> MCQ:
    fact = Fact(
        fact_key=f"test-{uuid.uuid4().hex}",
        statement="The repo rate is 6.5%.",
        subject="RBI",
        section="economy",
        status="verified" if verified else "unverified",
    )
    session.add(fact)
    await session.flush()
    mcq = MCQ(
        fact_id=fact.id,
        question="What is the repo rate?",
        options=[option, "Five", "Seven", "Eight"],
        answer_index=0,
        explanation="The RBI kept it unchanged.",
    )
    session.add(mcq)
    await session.flush()
    return mcq


# --- the allowlist ----------------------------------------------------------------------------


async def test_request_approve_remove(session: AsyncSession) -> None:
    row = await request_group(session, GROUP, "Exam <b>prep</b>‮", now=NOW)
    assert row is not None and row.status == "pending" and "‮" not in row.title
    assert await group_status(session, GROUP) == "pending"
    assert GROUP not in await approved_group_ids(session)
    assert (await request_group(session, GROUP, "again", now=NOW)).id == row.id  # no duplicate
    await approve_group(session, row.id, now=NOW)
    assert await group_status(session, GROUP) == "approved"
    assert GROUP in await approved_group_ids(session)
    assert await remove_group(session, row.id) == GROUP
    assert await group_status(session, GROUP) is None


async def test_only_group_chats_and_a_few_pending_requests(session: AsyncSession) -> None:
    assert await request_group(session, 12345, "a private chat", now=NOW) is None
    for i in range(MAX_PENDING + 2):
        await request_group(session, -100777100000 - i, "spam", now=NOW)
    pending = (
        await session.scalars(select(StudyGroup.id).where(StudyGroup.status == "pending"))
    ).all()
    assert len(pending) == MAX_PENDING


# --- what a group may be sent -----------------------------------------------------------------


async def test_group_kinds_allowlist(session: AsyncSession) -> None:
    await _approved(session)
    for kind in ("answer", "briefing", "quarantine", "prediction", "inbox", "deep_dive"):
        with pytest.raises(ValueError):
            await enqueue_group(session, GROUP, kind, {"text": "the owner's notes"})


async def test_enqueue_group_refuses_unapproved_groups(session: AsyncSession) -> None:
    with pytest.raises(ValueError):
        await enqueue_group(session, OTHER_GROUP, "leaderboard", {"text": "x"})
    await request_group(session, GROUP, "pending", now=NOW)
    with pytest.raises(ValueError):
        await enqueue_group(session, GROUP, "leaderboard", {"text": "x"})


async def test_quiz_polls_only_from_verified_fact_mcqs(session: AsyncSession) -> None:
    await _approved(session)
    good = await _mcq(session)
    unverified = await _mcq(session, verified=False)
    too_long = await _mcq(session, option="x" * 101)
    assert await group_mcq(session, good.id) is not None
    assert await group_mcq(session, unverified.id) is None
    assert await group_mcq(session, too_long.id) is None
    with pytest.raises(ValueError):
        await enqueue_group(session, GROUP, "quiz_poll", {"mcq_id": unverified.id})
    with pytest.raises(ValueError):
        await enqueue_group(session, GROUP, "quiz_poll", {"mcq_id": True})


async def test_run_group_quiz_does_not_repeat(session: AsyncSession) -> None:
    await _approved(session)
    mcq = await _mcq(session)
    await run_group_quiz(session)
    queued = await session.scalars(
        select(Outbox.ref_id).where(Outbox.chat_id == GROUP, Outbox.purpose == "quiz_poll")
    )
    assert mcq.id in set(queued)
    picked = await pick_group_mcq(session, GROUP)
    assert picked is None or picked.id != mcq.id


async def test_gd_topic_is_the_deep_dive_title_only(session: AsyncSession) -> None:
    await _approved(session)
    session.add(
        DeepDive(
            week="2026-W48",
            topic="Rate cuts‮ and inflation",
            vault_path="deep-dives/x.md",
            created_at=NOW - timedelta(days=1),
        )
    )
    await session.flush()
    assert await run_group_gd_topic(session, now=NOW) >= 1
    text = await session.scalar(
        select(Outbox.text).where(Outbox.chat_id == GROUP, Outbox.purpose == "gd_topic")
    )
    assert text is not None and text.startswith("💬 Discussion topic this week: ")
    assert "‮" not in text


# --- members and answers ----------------------------------------------------------------------


async def test_poll_answer_stored_by_hash_only(session: AsyncSession) -> None:
    await _approved(session)
    mcq = await _mcq(session)
    await record_poll(session, "poll-1", mcq.id, GROUP)
    assert await record_poll_answer(session, "poll-1", MEMBER, [0], "Ravi @x evil.example", SALT)
    assert await record_poll_answer(session, "poll-1", MEMBER, [2], "Ravi", SALT)  # ignored
    who = member_hash(MEMBER, SALT)
    answer = await session.get(GroupAnswer, ("poll-1", who))
    assert answer is not None and answer.correct is True  # the first answer counts
    member = await session.get(GroupMember, who)
    assert member is not None and str(MEMBER) not in member.member_hash
    assert "@" not in member.display_name and "." not in member.display_name
    rows = await leaderboard_rows(session, GROUP, now=NOW + timedelta(hours=1))
    assert rows and rows[0][1] == 1


async def test_forged_or_stale_poll_answers_are_ignored(session: AsyncSession) -> None:
    assert not await record_poll_answer(session, "never-sent", MEMBER, [0], "X", SALT)
    row = await _approved(session)
    mcq = await _mcq(session)
    await record_poll(session, "poll-2", mcq.id, GROUP)
    assert not await record_poll_answer(session, "poll-2", MEMBER, [], "X", SALT)  # retracted
    await remove_group(session, row.id)
    assert not await record_poll_answer(session, "poll-2", MEMBER, [0], "X", SALT)


async def test_leaderboard_is_per_group(session: AsyncSession) -> None:
    await _approved(session)
    await _approved(session, OTHER_GROUP)
    mcq = await _mcq(session)
    await record_poll(session, "poll-a", mcq.id, GROUP)
    await record_poll(session, "poll-b", mcq.id, OTHER_GROUP)
    await record_poll_answer(session, "poll-b", MEMBER, [0], "Other", SALT)
    assert await leaderboard_rows(session, GROUP, now=NOW) == []
    assert await run_group_leaderboard(session, now=datetime.now(UTC)) >= 1


# --- the outbox: data leaking into a group (rendered texts) ----------------------------------


class FakeBot:
    def __init__(self) -> None:
        self.texts: list[tuple[int, str]] = []
        self.polls: list[dict[str, Any]] = []

    async def send_message(self, chat_id: int, text: str, **_: Any) -> Any:
        self.texts.append((chat_id, text))
        return SimpleNamespace(message_id=len(self.texts))

    async def send_poll(self, chat_id: int, **kw: Any) -> Any:
        self.polls.append({"chat_id": chat_id, **kw})
        return SimpleNamespace(message_id=99, poll=SimpleNamespace(id=f"tg-poll-{chat_id}"))


def _factory(session: AsyncSession):
    session.commit = session.flush  # type: ignore[method-assign]  # the fixture rolls back

    @asynccontextmanager
    async def factory():
        yield session

    return factory


async def test_only_group_kinds_reach_a_group(session: AsyncSession) -> None:
    await _approved(session)
    mcq = await _mcq(session)
    private_text = "Owner's private answer about their notes"
    await enqueue_message(session, GROUP, private_text, purpose="answer")  # a bug naming the group
    await enqueue_message(session, OTHER_GROUP, private_text, purpose="leaderboard")  # not approved
    await enqueue_group(session, GROUP, "leaderboard", {"text": "🏆 This week: 1. Ravi 3"})
    await enqueue_group(session, GROUP, "quiz_poll", {"mcq_id": mcq.id})
    await session.flush()

    bot = FakeBot()
    await send_pending(bot, _factory(session), limit=1000, owner_id=OWNER, groups_on=True)

    to_groups = [t for chat, t in bot.texts if chat in (GROUP, OTHER_GROUP)]
    assert to_groups == ["🏆 This week: 1. Ravi 3"]
    assert all(private_text not in t for _, t in bot.texts)
    polls = [p for p in bot.polls if p["chat_id"] == GROUP]
    assert len(polls) == 1 and polls[0]["type"] == "quiz" and polls[0]["is_anonymous"] is False
    assert polls[0]["question"] == mcq.question
    poll = await session.get(GroupPoll, f"tg-poll-{GROUP}")
    assert poll is not None and poll.mcq_id == mcq.id
    refused = await session.scalars(
        select(Outbox).where(Outbox.chat_id.in_((GROUP, OTHER_GROUP)), Outbox.sent_at.is_(None))
    )
    assert all(r.attempts >= 5 for r in refused)  # never retried


async def test_nothing_reaches_a_group_while_group_mode_is_off(session: AsyncSession) -> None:
    await _approved(session)
    await enqueue_group(session, GROUP, "gd_topic", {"text": "💬 Discussion topic this week: x"})
    await session.flush()
    bot = FakeBot()
    await send_pending(bot, _factory(session), limit=1000, owner_id=OWNER, groups_on=False)
    assert [t for chat, t in bot.texts if chat == GROUP] == []
