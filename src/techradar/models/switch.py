"""Owner-confirmed model switch and rollback (Phase 10 Tasks 1 and 5). SEC-23, SEC-30, SEC-56.

Two steps, both behind the API's owner check:

1. **Ask.** `plan_change` / `plan_rollback` check everything up front (approved for the role,
   installed in Ollama, a passed bench test with a clean regression run, the family rule, the
   latest change) and return the exact arguments. The route stores them in a one-time web
   ticket (`models.change` / `models.rollback`, 60 s, this browser tab only).
2. **Confirm.** The owner types `<role>:<tag>` exactly (`confirm_text`). The route then runs the
   ticket with `run_confirmed(..., typed=True)`, which claims it once and runs `change_action`
   or `rollback_action` with the STORED arguments. These re-check every rule against a fresh
   `/api/tags` read and the approved list, then call `registry.set_role_model` / `rollback`.

The family always comes from the approved list, never from the client. Nothing here pulls,
loads or talks to Ollama: the caller passes `installed`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import ModelChange, ModelTest
from techradar.feedback.regression import regression_refusal
from techradar.llm.roles import Role
from techradar.models.approved import ApprovedEntry, Family, Tag, is_approved
from techradar.models.registry import (
    DEFAULT_ROLES_PATH,
    PULL_FIRST,
    REGRESSION_ROLES,
    ChangeResult,
    current_model,
    family_conflict,
    rollback,
    set_role_model,
)
from techradar.models.requests import NOT_APPROVED

CHANGE_ACTION = "models.change"
ROLLBACK_ACTION = "models.rollback"
OLLAMA_AWAY = "Ollama is not answering; try again."
MAX_REASON = 300

Action = Callable[[AsyncSession, Mapping[str, Any]], Awaitable[str]]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ChangeArgs(_Args):
    """What a `models.change` ticket holds (and its hash binds)."""

    role: Role
    tag: Tag = Field(max_length=100)
    family: Family
    test_id: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=MAX_REASON)
    actor: str = Field(min_length=1, max_length=64)


class RollbackArgs(_Args):
    """What a `models.rollback` ticket holds: the change and the tag it restores."""

    change_id: int = Field(ge=1)
    role: Role
    tag: Tag = Field(max_length=100)
    actor: str = Field(min_length=1, max_length=64)


class Plan(BaseModel):
    """A checked request: the ticket arguments and what the owner must type, or a refusal."""

    ok: bool
    message: str
    args: dict[str, Any] | None = None
    confirm_text: str | None = None
    test_id: int | None = None


def confirm_text(role: Role | str, tag: str) -> str:
    """The exact text the owner types: `worker:qwen3.5:9b`."""
    return f"{Role(role).value}:{tag}"


def _refuse(message: str) -> Plan:
    return Plan(ok=False, message=message)


async def latest_passed_test(session: AsyncSession, role: Role, tag: str) -> ModelTest | None:
    """The newest passed bench test of exactly this role and tag."""
    return (
        await session.execute(
            select(ModelTest)
            .where(ModelTest.role == role.value, ModelTest.tag == tag, ModelTest.passed.is_(True))
            .order_by(ModelTest.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def plan_change(
    session: AsyncSession,
    role: Role,
    tag: str,
    reason: str,
    *,
    actor: str,
    approved: Sequence[ApprovedEntry],
    installed: Collection[str] | None,
    fallback: Path = DEFAULT_ROLES_PATH,
) -> Plan:
    """Check a switch request before any ticket exists. Reads only."""
    entry = is_approved(tag, role, approved)
    if entry is None:
        return _refuse(NOT_APPROVED)
    if installed is None:
        return _refuse(OLLAMA_AWAY)
    if tag not in installed:
        return _refuse(PULL_FIRST)
    test = await latest_passed_test(session, role, tag)
    if test is None:
        return _refuse("No passed test for this role and tag")
    if role in REGRESSION_ROLES:
        refusal = regression_refusal(test.metrics)
        if refusal is not None:
            return _refuse(refusal)
    conflict = await family_conflict(session, role, entry.family, fallback)
    if conflict is not None:
        return _refuse(conflict)
    old_tag, _ = await current_model(session, role, fallback)
    if old_tag == tag:
        return _refuse("That model is already in use")
    try:
        args = ChangeArgs(
            role=role,
            tag=tag,
            family=entry.family,
            test_id=test.id,
            reason=reason.strip(),
            actor=actor,
        )
    except ValidationError:
        return _refuse("Invalid request")
    return Plan(
        ok=True,
        message=f"Switch {role.value} from {old_tag} to {tag}?",
        args=args.model_dump(mode="json"),
        confirm_text=confirm_text(role, tag),
        test_id=test.id,
    )


async def plan_rollback(
    session: AsyncSession,
    change_id: int,
    *,
    actor: str,
    installed: Collection[str] | None,
    fallback: Path = DEFAULT_ROLES_PATH,
) -> Plan:
    """Check a rollback request before any ticket exists. Reads only."""
    change = await session.get(ModelChange, change_id)
    if change is None:
        return _refuse("No such change")
    if change.rolled_back:
        return _refuse("Already rolled back")
    role = Role(change.role)
    latest = await session.scalar(
        select(ModelChange.id)
        .where(ModelChange.role == role.value, ModelChange.rolled_back.is_(False))
        .order_by(ModelChange.id.desc())
        .limit(1)
    )
    serving, _ = await current_model(session, role, fallback)
    if latest != change.id or serving != change.new_tag:
        return _refuse("Only the latest change of a role can be rolled back")
    if installed is None:
        return _refuse(OLLAMA_AWAY)
    if change.old_tag not in installed:
        return _refuse(PULL_FIRST)
    try:
        args = RollbackArgs(change_id=change.id, role=role, tag=change.old_tag, actor=actor)
    except ValidationError:
        return _refuse("Invalid request")
    return Plan(
        ok=True,
        message=f"Roll {role.value} back from {change.new_tag} to {change.old_tag}?",
        args=args.model_dump(mode="json"),
        confirm_text=confirm_text(role, change.old_tag),
    )


def expected_text(action: str, args: Mapping[str, Any]) -> str | None:
    """What the owner must type for a stored ticket, or None if its args are malformed."""
    try:
        model: type[_Args] = ChangeArgs if action == CHANGE_ACTION else RollbackArgs
        parsed = model.model_validate(dict(args))
    except ValidationError:
        return None
    return confirm_text(parsed.role, parsed.tag)  # type: ignore[attr-defined]


async def change_action(
    session: AsyncSession,
    args: Mapping[str, Any],
    *,
    approved: Sequence[ApprovedEntry],
    installed: Collection[str],
) -> ChangeResult:
    """Run a confirmed `models.change` ticket: re-check, then `set_role_model`. Flushes only."""
    try:
        a = ChangeArgs.model_validate(dict(args))
    except ValidationError:
        return ChangeResult(ok=False, message="Invalid ticket")
    entry = is_approved(a.tag, a.role, approved)
    if entry is None or entry.family != a.family:
        return ChangeResult(ok=False, message=NOT_APPROVED)
    return await set_role_model(
        session,
        a.role,
        a.tag,
        entry.family,
        test_id=a.test_id,
        actor=a.actor,
        reason=a.reason,
        installed=installed,
    )


async def rollback_action(
    session: AsyncSession, args: Mapping[str, Any], *, installed: Collection[str]
) -> ChangeResult:
    """Run a confirmed `models.rollback` ticket: re-check, then `registry.rollback`."""
    try:
        a = RollbackArgs.model_validate(dict(args))
    except ValidationError:
        return ChangeResult(ok=False, message="Invalid ticket")
    change = await session.get(ModelChange, a.change_id)
    if change is None or change.role != a.role.value or change.old_tag != a.tag:
        return ChangeResult(ok=False, message="No such change")
    if a.tag not in installed:
        return ChangeResult(ok=False, message=PULL_FIRST)
    return await rollback(session, a.change_id, a.actor)


def model_actions(
    *,
    approved: Sequence[ApprovedEntry],
    installed: Collection[str],
    outcome: list[ChangeResult],
) -> dict[str, Action]:
    """The two typed ticket actions, bound to this request's fresh `installed` and list.

    `run_confirmed` wants `(session, args) -> str`; the full result goes into `outcome`.
    """

    async def change(session: AsyncSession, args: Mapping[str, Any]) -> str:
        result = await change_action(session, args, approved=approved, installed=installed)
        outcome.append(result)
        return result.message

    async def roll(session: AsyncSession, args: Mapping[str, Any]) -> str:
        result = await rollback_action(session, args, installed=installed)
        outcome.append(result)
        return result.message

    return {CHANGE_ACTION: change, ROLLBACK_ACTION: roll}
