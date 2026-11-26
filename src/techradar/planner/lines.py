"""Plan-line helpers shared by Jarvis's plan writes (Phase 12 Task 8 names, used from Task 3).

A light module on purpose: the API runs Jarvis's confirmed plan writes, and `planner.plan` pulls
in the exam and RAG code. `planner.plan` re-exports these names.

Functions flush only; the caller commits.
"""

from __future__ import annotations

from datetime import date, time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import Plan
from techradar.planner.sessions import Goal

MAX_LINES = 60
MAX_LINE = 200


def study_line(goal: Goal, topic: str, minutes: int, at: time | None) -> str:
    """`🎓 GOV: polity (60 min)`, plus ` at 19:00` when `at` is set."""
    line = f"🎓 {goal.value.upper()}: {topic} ({minutes} min)"
    if at is not None:
        line += f" at {at.strftime('%H:%M')}"
    return line[:MAX_LINE]


async def _row(session: AsyncSession, day: date, *, lock: bool) -> Plan | None:
    stmt = select(Plan).where(Plan.date == day)
    if lock:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_plan_lines(session: AsyncSession, day: date) -> list[str]:
    row = await _row(session, day, lock=False)
    return [str(x) for x in (row.lines if row else [])]


async def add_plan_line(session: AsyncSession, day: date, line: str) -> None:
    """Append one line (a plan holds at most `MAX_LINES`)."""
    row = await _row(session, day, lock=True)
    if row is None:
        session.add(Plan(date=day, lines=[line]))
    else:
        lines = [str(x) for x in row.lines]
        if len(lines) >= MAX_LINES:
            raise ValueError("the plan is full")
        row.lines = [*lines, line]
    await session.flush()


async def remove_plan_line(session: AsyncSession, day: date, line: str) -> bool:
    """Remove the first exact match; False when the line is not there."""
    row = await _row(session, day, lock=True)
    if row is None:
        return False
    lines = [str(x) for x in row.lines]
    if line not in lines:
        return False
    lines.remove(line)
    row.lines = lines
    await session.flush()
    return True


__all__ = ["add_plan_line", "get_plan_lines", "remove_plan_line", "study_line"]
