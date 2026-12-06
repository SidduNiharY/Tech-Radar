"""The changes Jarvis can make, run only by a confirmed ticket (Phase 12 Task 3). SEC-46, SEC-56.

There is no other door: a skill only proposes (`PendingWrite`); these functions run when
`techradar.tickets.run_confirmed` has claimed a ticket, with the arguments stored with it, never
with anything a client sends. Each one checks its stored arguments again with a strict model.

- **Voice writes** (`VOICE_ACTIONS`: plan add, move and remove, mark a chapter read, keep a
  suggested source, remember this conversation) run only through
  `techradar.jarvis.tools.answer_ticket`, which also applies the write limit and records the
  change in `jarvis_writes`. They are *not* in the global `tickets.ACTIONS`, so the web or
  Telegram confirm route can never run one around the limit and the record.
- **Taps** (`TAP_ACTIONS`): `jarvis.apply_awaiting` (a big change after its 60 s tap) and
  `jarvis.undo` (a recorded change's inverse). Only these are registered in `tickets.ACTIONS`;
  their web tickets come from the Jarvis routes.

The inverse, the "big" flag and the follow-up job are worked out here from the stored action and
arguments, never taken from what a skill or a client says.

The API runs these (it has no models and no vault): marking a chapter read only queues the
`make_chapter_cards` job, which marks it and makes the cards in the worker.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, date, datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import JarvisTurn, JarvisWrite, LibraryChapter, TopicSource
from techradar.jarvis.skills import PROPOSABLE_ACTIONS
from techradar.planner.lines import add_plan_line, remove_plan_line
from techradar.worker.names import JARVIS_REMEMBER, MAKE_CHAPTER_CARDS

Action = Callable[[AsyncSession, Mapping[str, Any]], Awaitable[str]]
Job = tuple[str, dict[str, Any]]

BIG_OVER = 3  # moving or removing more than 3 plan lines is a big change (SEC-56)
REMEMBER_TURNS = 10
TAP_ACTIONS = frozenset({"jarvis.apply_awaiting", "jarvis.undo"})


class ActionRefused(Exception):
    """The stored change cannot run (bad arguments, the thing is gone): nothing changes."""


# --- the stored argument shapes -------------------------------------------------------------


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


Line = Annotated[str, Field(min_length=1, max_length=200)]
Lines = Annotated[list[Line], Field(min_length=1, max_length=15)]
Id = Annotated[int, Field(ge=1, le=2**63 - 1)]


class LinesArgs(_Args):
    day: date
    lines: Lines


class MoveArgs(_Args):
    from_: date = Field(alias="from")
    to: date
    lines: Lines

    @model_validator(mode="after")
    def _two_days(self) -> MoveArgs:
        if self.from_ == self.to:
            raise ValueError("a move needs two different days")
        return self


class ChapterArgs(_Args):
    chapter_id: Id


class SourceArgs(_Args):
    source_id: Id


class RememberArgs(_Args):
    session_id: Id
    turn_ids: Annotated[list[Id], Field(min_length=1, max_length=REMEMBER_TURNS)]


class WriteIdArgs(_Args):
    write_id: Id


_SHAPES: dict[str, type[_Args]] = {
    "jarvis.plan_add": LinesArgs,
    "jarvis.plan_remove": LinesArgs,
    "jarvis.plan_move": MoveArgs,
    "jarvis.mark_read": ChapterArgs,
    "jarvis.keep_source": SourceArgs,
    "jarvis.remember": RememberArgs,
    "jarvis.apply_awaiting": WriteIdArgs,
    "jarvis.undo": WriteIdArgs,
}


def parse_args(action: str, args: Mapping[str, Any]) -> _Args:
    shape = _SHAPES.get(action)
    if shape is None:
        raise ActionRefused("unknown action")
    try:
        return shape.model_validate(dict(args))
    except ValidationError as exc:
        raise ActionRefused("bad stored arguments") from exc


# --- what follows from an action (pure) -------------------------------------------------------


def inverse_of(action: str, args: Mapping[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    """The change that undoes this one, or (None, None) when there is none."""
    if action == "jarvis.plan_add":
        return "jarvis.plan_remove", dict(args)
    if action == "jarvis.plan_remove":
        return "jarvis.plan_add", dict(args)
    if action == "jarvis.plan_move":
        return "jarvis.plan_move", {"from": args["to"], "to": args["from"], "lines": args["lines"]}
    return None, None


def is_big(action: str, args: Mapping[str, Any]) -> bool:
    """Moving or removing more than three plan lines at once needs a tap as well."""
    if action not in ("jarvis.plan_move", "jarvis.plan_remove"):
        return False
    lines = args.get("lines")
    return isinstance(lines, list) and len(lines) > BIG_OVER


def followup_job(action: str, args: Mapping[str, Any]) -> Job | None:
    """The worker job a done change queues after the commit (the API has no models or vault)."""
    if action == "jarvis.mark_read":
        return MAKE_CHAPTER_CARDS, {"chapter_id": int(args["chapter_id"])}
    if action == "jarvis.remember":
        return JARVIS_REMEMBER, {"session_id": int(args["session_id"])}
    return None


# --- the changes ------------------------------------------------------------------------------


async def _plan_add(session: AsyncSession, a: LinesArgs) -> str:
    for line in a.lines:
        await add_plan_line(session, a.day, line)
    return "added"


async def _plan_remove(session: AsyncSession, a: LinesArgs) -> str:
    removed = 0
    for line in a.lines:
        removed += await remove_plan_line(session, a.day, line)
    return f"removed {removed}"


async def _plan_move(session: AsyncSession, a: MoveArgs) -> str:
    moved = 0
    for line in a.lines:
        if await remove_plan_line(session, a.from_, line):
            await add_plan_line(session, a.to, line)
            moved += 1
    return f"moved {moved}"


async def _mark_read(session: AsyncSession, a: ChapterArgs) -> str:
    row = (
        await session.execute(
            select(LibraryChapter.read_at).where(LibraryChapter.id == a.chapter_id)
        )
    ).first()
    if row is None:
        raise ActionRefused("no such chapter")
    return "already read" if row.read_at is not None else "queued"


async def _keep_source(session: AsyncSession, a: SourceArgs, now: datetime) -> str:
    done = await session.execute(
        update(TopicSource)
        .where(TopicSource.id == a.source_id, TopicSource.status == "suggested")
        .values(status="confirmed", confirmed_at=now)
        .execution_options(synchronize_session=False)
    )
    return "kept" if done.rowcount else "unchanged"  # type: ignore[attr-defined]


async def _remember(session: AsyncSession, a: RememberArgs) -> str:
    done = await session.execute(
        update(JarvisTurn)
        .where(JarvisTurn.session_id == a.session_id, JarvisTurn.id.in_(a.turn_ids))
        .values(keep=True)
        .execution_options(synchronize_session=False)
    )
    return f"kept {done.rowcount}"  # type: ignore[attr-defined]


async def run_write(
    session: AsyncSession, action: str, args: Mapping[str, Any], now: datetime
) -> str:
    """Run one voice write with its stored arguments (checked again here)."""
    if action not in PROPOSABLE_ACTIONS:
        raise ActionRefused("not a Jarvis write")
    a = parse_args(action, args)
    if isinstance(a, LinesArgs):
        return await (_plan_add if action == "jarvis.plan_add" else _plan_remove)(session, a)
    if isinstance(a, MoveArgs):
        return await _plan_move(session, a)
    if isinstance(a, ChapterArgs):
        return await _mark_read(session, a)
    if isinstance(a, SourceArgs):
        return await _keep_source(session, a, now)
    if isinstance(a, RememberArgs):
        return await _remember(session, a)
    raise ActionRefused("not a Jarvis write")


async def _locked_write(session: AsyncSession, write_id: int) -> JarvisWrite | None:
    return (
        await session.execute(
            select(JarvisWrite).where(JarvisWrite.id == write_id).with_for_update()
        )
    ).scalar_one_or_none()


async def apply_awaiting(session: AsyncSession, write_id: int, now: datetime) -> str:
    """Run a big change after its tap; after `tap_by` it is marked expired and nothing runs."""
    w = await _locked_write(session, write_id)
    if w is None or w.status != "awaiting_tap":
        return "nothing waiting"
    if w.tap_by is None or w.tap_by <= now:
        w.status = "expired"
        await session.flush()
        return "expired"
    result = await run_write(session, w.action, w.args, now)
    w.status = "done"
    await session.flush()
    return result


async def undo_write(session: AsyncSession, write_id: int, now: datetime) -> str:
    """Run a done change's stored inverse once; the write becomes `undone`."""
    w = await _locked_write(session, write_id)
    if w is None or w.status != "done" or w.inverse_action is None or w.inverse_args is None:
        return "nothing to undo"
    result = await run_write(session, w.inverse_action, w.inverse_args, now)
    w.status = "undone"
    w.undone_at = now
    await session.flush()
    return f"undone ({result})"


# --- the maps the ticket code runs ------------------------------------------------------------


def voice_actions(now: datetime) -> dict[str, Action]:
    """The voice writes, bound to `now` (answer_ticket passes these to run_confirmed)."""

    def bind(name: str) -> Action:
        async def run(session: AsyncSession, args: Mapping[str, Any]) -> str:
            return await run_write(session, name, args, now)

        return run

    return {name: bind(name) for name in sorted(PROPOSABLE_ACTIONS)}


def tap_actions(now: datetime | None = None) -> dict[str, Action]:
    """The two web-tap actions, bound to `now` (or the clock at run time when None)."""

    def bind(name: str, fn: Callable[[AsyncSession, int, datetime], Awaitable[str]]) -> Action:
        async def run(session: AsyncSession, args: Mapping[str, Any]) -> str:
            a = parse_args(name, args)
            if not isinstance(a, WriteIdArgs):
                raise ActionRefused("bad stored arguments")
            return await fn(session, a.write_id, now if now is not None else datetime.now(UTC))

        return run

    return {
        "jarvis.apply_awaiting": bind("jarvis.apply_awaiting", apply_awaiting),
        "jarvis.undo": bind("jarvis.undo", undo_write),
    }


# Registered in techradar.tickets.ACTIONS: web taps only (they read the clock when they run).
TAP_ACTION_MAP: dict[str, Action] = tap_actions()


__all__ = [
    "BIG_OVER",
    "TAP_ACTIONS",
    "TAP_ACTION_MAP",
    "ActionRefused",
    "apply_awaiting",
    "followup_job",
    "inverse_of",
    "is_big",
    "parse_args",
    "run_write",
    "tap_actions",
    "undo_write",
    "voice_actions",
]
