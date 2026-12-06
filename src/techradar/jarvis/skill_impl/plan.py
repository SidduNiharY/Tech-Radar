"""Plan skill: read the day's lines, or propose an add, a move or a remove.

A proposal only reads: it returns a `PendingWrite` whose arguments hold the exact lines, so the
ticket is bound to them (args_hash). Nothing changes until my "yes" (techradar.jarvis.tools).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import Plan
from techradar.jarvis.skills import PendingWrite, PlanArgs, SkillResult
from techradar.planner.lines import get_plan_lines, study_line

MAX_SUMMARY = 200


def resolve_day(now: datetime, day: str | date | None) -> date:
    today = now.date()
    if day is None or day == "today":
        return today
    if day == "tomorrow":
        return today + timedelta(days=1)
    if isinstance(day, date):
        return day
    raise ValueError(f"unknown day: {day!r}")


def day_label(now: datetime, d: date) -> str:
    if d == now.date():
        return "today"
    if d == now.date() + timedelta(days=1):
        return "tomorrow"
    return f"{d.day} {d.strftime('%b')}"


async def run(
    session: AsyncSession, now: datetime, *, day: str | date | None = None
) -> SkillResult:
    """`plan read`. Adding, moving and removing lines are writes: they come with tickets."""
    d = resolve_day(now, day)
    row = await session.get(Plan, d)
    lines = [str(x) for x in (row.lines if row else [])]
    label = "today" if d == now.date() else f"{d.day} {d.strftime('%b')}"
    if not lines:
        return SkillResult(say=f"Nothing is planned for {label}.", list_len=0)
    numbered = " ".join(f"{i}. {line}" for i, line in enumerate(lines[:15], 1))
    return SkillResult(say=f"Your plan for {label}: {numbered}", list_len=min(len(lines), 15))


def _items(n: int) -> str:
    return "1 item" if n == 1 else f"{n} items"


def _ask(summary: str, pending: PendingWrite) -> SkillResult:
    return SkillResult(say=f"{summary} Shall I?", pending=pending)


async def propose(session: AsyncSession, now: datetime, args: PlanArgs) -> SkillResult:
    """`add`, `move` or `remove` as a pending write with its inverse. Reads only."""
    if args.op == "read":
        return await run(session, now, day=args.day)
    target = resolve_day(now, args.day)
    label = day_label(now, target)

    if args.op == "add":
        if args.goal is None or args.topic is None or args.minutes is None:
            return SkillResult(say="What should I add, and for how long?")
        line = study_line(args.goal, args.topic, args.minutes, args.at)
        at = f" at {args.at.strftime('%H:%M')}" if args.at else ""
        summary = f"Add {args.minutes} minutes of {args.topic} {label}{at}."[:MAX_SUMMARY]
        do = {"day": target.isoformat(), "lines": [line]}
        return _ask(
            summary,
            PendingWrite(
                action="jarvis.plan_add", args=do, summary=summary,
                inverse_action="jarvis.plan_remove", inverse_args=do,
            ),
        )  # fmt: skip

    # move takes lines from today's plan; remove takes them from the day's plan.
    source = now.date() if args.op == "move" else target
    lines = await get_plan_lines(session, source)
    missing = [n for n in args.items if n > len(lines)]
    if missing:
        return SkillResult(say=f"There is no line {missing[0]} in that plan.")
    chosen = [lines[n - 1] for n in args.items]

    if args.op == "move":
        if target == source:
            return SkillResult(say="Which day should I move them to?")
        do = {"from": source.isoformat(), "to": target.isoformat(), "lines": chosen}
        undo = {"from": target.isoformat(), "to": source.isoformat(), "lines": chosen}
        summary = f"Move {_items(len(chosen))} to {label}."
        return _ask(
            summary,
            PendingWrite(
                action="jarvis.plan_move", args=do, summary=summary,
                inverse_action="jarvis.plan_move", inverse_args=undo,
            ),
        )  # fmt: skip

    do = {"day": source.isoformat(), "lines": chosen}
    summary = f"Remove {_items(len(chosen))} from the plan for {label}."
    return _ask(
        summary,
        PendingWrite(
            action="jarvis.plan_remove", args=do, summary=summary,
            inverse_action="jarvis.plan_add", inverse_args=do,
        ),
    )  # fmt: skip
