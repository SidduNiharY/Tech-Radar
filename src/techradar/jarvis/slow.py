"""Jarvis's slow path: an answer that took longer than the turn (Phase 12 Task 4). SEC-50.

- `run_slow` (job `jarvis_slow`): answers my question with the night model, stores it as a
  Jarvis turn and writes `jarvis/answers/<YYYY-MM-DD>-<HHMM>.md` (`generated: true`). An answer
  stored more than 65 s after my question goes to Telegram at once.
- `run_deliver` (job `jarvis_deliver`, 65 s after a slow reply): an answer that exists but was
  not picked up by the screen goes through the outbox as `Jarvis's answer from <HH:MM>:`.

My question's words never go through the outbox (SEC-50): only Jarvis's answer does. Logs
carry ids, never text.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import JarvisTurn
from techradar.jarvis.router import clean_transcript
from techradar.jarvis.turn import TurnReply, store_reply
from techradar.messaging.outbox import enqueue_message
from techradar.pipeline.writer import write_note

logger = logging.getLogger(__name__)

DELIVER_AFTER_S = 65
SLOW_WINDOW_S = 60  # the screen asks for a slow answer for at most this long
NO_ANSWER = "I couldn't find an answer to that in your notes."
MAX_SAY = 1200

SlowAnswerer = Callable[[str, int | None], Awaitable[str | None]]


async def answer_turn(session: AsyncSession, turn_id: int) -> JarvisTurn | None:
    """The newest Jarvis turn that really answers my turn (not a "let me think" reply)."""
    rows = (
        await session.execute(
            select(JarvisTurn)
            .where(JarvisTurn.reply_to == turn_id, JarvisTurn.role == "jarvis")
            .order_by(JarvisTurn.id.desc())
        )
    ).scalars()
    for row in rows:
        if isinstance(row.reply, dict) and row.reply.get("slow") is False:
            return row
    return None


def delivery_text(question_at: datetime, answer: str, tz: str) -> str:
    """Only Jarvis's answer, never my question."""
    return f"Jarvis's answer from {question_at.astimezone(ZoneInfo(tz)):%H:%M}: {answer}"


async def _deliver(
    session: AsyncSession,
    mine: JarvisTurn,
    ans: JarvisTurn,
    owner_chat_id: int,
    tz: str,
    now: datetime,
) -> None:
    await enqueue_message(
        session,
        chat_id=owner_chat_id,
        text=delivery_text(mine.created_at, ans.text, tz),
        purpose="jarvis_answer",
        ref_id=ans.id,
    )
    ans.delivered_at = now
    await session.flush()


async def run_slow(
    session: AsyncSession,
    turn_id: int,
    answer: SlowAnswerer,
    now: datetime,
    *,
    doc_id: int | None,
    owner_chat_id: int,
    tz: str,
    vault_root: Path | None,
) -> JarvisTurn | None:
    mine = await session.get(JarvisTurn, turn_id)
    if mine is None or mine.role != "me":
        return None
    if await answer_turn(session, turn_id) is not None:
        return None  # already answered (a retried job)
    text = await answer(clean_transcript(mine.text), doc_id)
    say = (text or NO_ANSWER).strip()[:MAX_SAY] or NO_ANSWER
    await store_reply(session, mine, TurnReply(turn_id=turn_id, say=say), now, skill="ask")
    ans = await answer_turn(session, turn_id)
    if text and vault_root is not None:
        local = now.astimezone(ZoneInfo(tz))
        rel = PurePosixPath(f"jarvis/answers/{local:%Y-%m-%d}-{local:%H%M}.md")
        fm = {"kind": "jarvis_answer", "generated": True, "date": f"{local:%Y-%m-%d}"}
        try:
            write_note(vault_root, rel, f"---\n{yaml.safe_dump(fm, sort_keys=False)}---\n\n{say}\n")
        except (OSError, ValueError) as exc:
            logger.warning("jarvis answer note not written: %s", type(exc).__name__)
    if ans is not None and now - mine.created_at > timedelta(seconds=DELIVER_AFTER_S):
        await _deliver(session, mine, ans, owner_chat_id, tz, now)
    logger.info("jarvis slow answer stored for turn %d", turn_id)
    return ans


async def run_deliver(
    session: AsyncSession, turn_id: int, *, owner_chat_id: int, tz: str, now: datetime
) -> bool:
    """Send an undelivered answer to Telegram. True when one was sent."""
    mine = await session.get(JarvisTurn, turn_id)
    ans = await answer_turn(session, turn_id)
    if mine is None or ans is None or ans.delivered_at is not None:
        return False
    await _deliver(session, mine, ans, owner_chat_id, tz, now)
    return True


__all__ = [
    "DELIVER_AFTER_S",
    "NO_ANSWER",
    "SLOW_WINDOW_S",
    "answer_turn",
    "delivery_text",
    "run_deliver",
    "run_slow",
]
