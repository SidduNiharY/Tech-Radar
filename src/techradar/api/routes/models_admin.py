"""Models admin (Phase 10 Tasks 2 and 5). SEC-23, SEC-27, SEC-30, SEC-54, SEC-56.

Every route sits behind the API's owner check (service token and owner login). GET routes use
the read-only `tr_ro` session. Every POST writes an `audit_log` row with the owner login.

A switch or rollback takes two calls, and nothing changes until the second:

- `POST /models/changes` (or `/models/changes/{id}/rollback`) checks the request and stores a
  one-time web ticket bound to this browser tab, the action and the exact arguments. It
  returns `pending_id`, the token and the text the owner must type (`worker:qwen3.5:9b`).
- `POST /models/changes/{pending_id}/confirm` (or `/models/rollbacks/{pending_id}/confirm`)
  takes `{confirm, token}`. A mistyped text gives 400 and leaves the ticket unused. The ticket
  is then claimed once (`run_confirmed(..., typed=True)`): replayed, expired, cancelled or
  another tab's ticket gives 409. The stored action re-checks everything against a fresh
  `/api/tags` read and the approved list. A refusal gives 409 and uses up the ticket.

Pulls are never triggered here: `POST /models/requests` only queues one for the owner.
"""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.api.deps import (
    Approved,
    AppSession,
    Caller,
    DbId,
    InstalledTags,
    Now,
    RolesPath,
    RoSession,
    WebSession,
)
from techradar.api.schemas import (
    ApprovedModel,
    ChangeOutcome,
    ChangeRequest,
    ModelChangeOut,
    ModelRegistryOut,
    PendingChange,
    PullRequest,
    PullRequestOut,
    RoleAssignment,
    TestRef,
    TypedConfirm,
)
from techradar.db.models import AuditEvent, PendingAction
from techradar.llm.roles import Role, RoleConfigError
from techradar.models.registry import ChangeResult, list_changes, load_roles_from_db
from techradar.models.requests import request_model
from techradar.models.switch import (
    CHANGE_ACTION,
    OLLAMA_AWAY,
    ROLLBACK_ACTION,
    Plan,
    expected_text,
    model_actions,
    plan_change,
    plan_rollback,
)
from techradar.tickets import create_ticket, run_confirmed

router = APIRouter(prefix="/models", tags=["models-admin"])


def _fail(code: int, detail: str) -> HTTPException:
    return HTTPException(code, detail=detail)


def _audit(session: AsyncSession, actor: str, action: str, detail: dict[str, Any]) -> None:
    session.add(AuditEvent(actor=actor[:64], action=action[:64], detail=detail))


# --- read-only ------------------------------------------------------------------------------


@router.get("/registry", response_model=ModelRegistryOut)
async def registry(
    session: RoSession, installed: InstalledTags, approved: Approved, fallback: RolesPath
) -> ModelRegistryOut:
    try:
        roles = await load_roles_from_db(session, fallback)
    except RoleConfigError, OSError, ValueError:
        raise _fail(status.HTTP_503_SERVICE_UNAVAILABLE, "Registry unavailable") from None
    have = installed or frozenset()
    return ModelRegistryOut(
        roles=[
            RoleAssignment(role=r.value, tag=m.ollama_tag, family=m.family)
            for r, m in roles.items()
        ],
        installed=sorted(installed) if installed is not None else None,
        approved=[
            ApprovedModel(
                tag=e.tag,
                family=e.family,
                roles=[r.value for r in e.roles],
                note=e.note,
                installed=e.tag in have,
            )
            for e in approved or ()
        ],
    )


@router.get("/changes", response_model=list[ModelChangeOut])
async def changes(session: RoSession) -> list[ModelChangeOut]:
    return [
        ModelChangeOut(
            id=c.id,
            role=c.role,
            old_tag=c.old_tag,
            new_tag=c.new_tag,
            actor=c.actor,
            reason=c.reason,
            at=c.at,
            rolled_back=c.rolled_back,
        )
        for c in await list_changes(session)
    ]


# --- ask --------------------------------------------------------------------------------------


async def _pending(
    session: AsyncSession,
    plan: Plan,
    *,
    action: str,
    session_id: str,
    actor: str,
    now: Any,
) -> PendingChange:
    """Store the checked request as a one-time ticket of this tab; the caller commits."""
    if plan.args is None or plan.confirm_text is None:
        raise _fail(status.HTTP_409_CONFLICT, "Invalid request")
    ticket = await create_ticket(
        session,
        session_id=session_id,
        channel="web",
        action=action,
        args=plan.args,
        summary=plan.message,
        now=now,
    )
    _audit(session, actor, f"{action}.request", {"args": plan.args, "ticket_id": ticket.id})
    return PendingChange(
        pending_id=ticket.id,
        token=ticket.token,
        expires_at=ticket.expires_at,
        summary=ticket.summary,
        confirm_text=plan.confirm_text,
        test=TestRef(id=plan.test_id, passed=True) if plan.test_id is not None else None,
    )


async def _refused(session: AsyncSession, actor: str, action: str, detail: dict[str, Any]) -> None:
    _audit(session, actor, action, detail)
    await session.commit()


@router.post("/changes", response_model=PendingChange)
async def ask_change(
    body: ChangeRequest,
    session: AppSession,
    session_id: WebSession,
    actor: Caller,
    installed: InstalledTags,
    approved: Approved,
    fallback: RolesPath,
    now: Now,
) -> PendingChange:
    if approved is None:
        raise _fail(status.HTTP_503_SERVICE_UNAVAILABLE, "Approved list unavailable")
    plan = await plan_change(
        session,
        Role(body.role),
        body.tag,
        body.reason,
        actor=actor,
        approved=approved,
        installed=installed,
        fallback=fallback,
    )
    if not plan.ok:
        detail = {"role": body.role, "tag": body.tag, "refused": plan.message}
        await _refused(session, actor, "models.change.refused", detail)
        code = status.HTTP_503_SERVICE_UNAVAILABLE if plan.message == OLLAMA_AWAY else 409
        raise _fail(code, plan.message)
    out = await _pending(
        session, plan, action=CHANGE_ACTION, session_id=session_id, actor=actor, now=now
    )
    await session.commit()
    return out


@router.post("/changes/{change_id}/rollback", response_model=PendingChange)
async def ask_rollback(
    change_id: DbId,
    session: AppSession,
    session_id: WebSession,
    actor: Caller,
    installed: InstalledTags,
    fallback: RolesPath,
    now: Now,
) -> PendingChange:
    plan = await plan_rollback(
        session, change_id, actor=actor, installed=installed, fallback=fallback
    )
    if not plan.ok:
        detail = {"change_id": change_id, "refused": plan.message}
        await _refused(session, actor, "models.rollback.refused", detail)
        code = status.HTTP_503_SERVICE_UNAVAILABLE if plan.message == OLLAMA_AWAY else 409
        raise _fail(code, plan.message)
    out = await _pending(
        session, plan, action=ROLLBACK_ACTION, session_id=session_id, actor=actor, now=now
    )
    await session.commit()
    return out


# --- confirm ----------------------------------------------------------------------------------


async def load_pending(
    session: AsyncSession, pending_id: int, session_id: str, action: str
) -> PendingAction | None:
    """The ticket `pending_id` of THIS tab and action, used or not (claiming decides)."""
    return (
        await session.execute(
            select(PendingAction).where(
                PendingAction.id == pending_id,
                PendingAction.session_id == session_id,
                PendingAction.action == action,
            )
        )
    ).scalar_one_or_none()


async def _confirm(
    *,
    action: str,
    pending_id: int,
    body: TypedConfirm,
    session: AsyncSession,
    session_id: str,
    actor: str,
    installed: frozenset[str] | None,
    approved: tuple[Any, ...] | None,
    now: Any,
) -> ChangeOutcome:
    row = await load_pending(session, pending_id, session_id, action)
    if row is None:
        raise _fail(status.HTTP_404_NOT_FOUND, "Not found")
    expected = expected_text(action, row.args if isinstance(row.args, dict) else {})
    if expected is None:
        raise _fail(status.HTTP_409_CONFLICT, "unknown")
    # The typed text first: a mistake leaves the ticket unused, so the owner can retype.
    if not secrets.compare_digest(body.confirm.encode("utf-8"), expected.encode("utf-8")):
        await _refused(session, actor, f"{action}.mistyped", {"ticket_id": pending_id})
        raise _fail(status.HTTP_400_BAD_REQUEST, f"Type {expected} exactly to confirm")
    # The token must be this pending change's own token.
    if not secrets.compare_digest(body.token.encode("ascii"), row.token.encode("ascii")):
        raise _fail(status.HTTP_409_CONFLICT, "unknown")
    if installed is None:
        raise _fail(status.HTTP_503_SERVICE_UNAVAILABLE, OLLAMA_AWAY)
    if approved is None:
        raise _fail(status.HTTP_503_SERVICE_UNAVAILABLE, "Approved list unavailable")

    outcome: list[ChangeResult] = []
    actions = model_actions(approved=approved, installed=installed, outcome=outcome)
    result, _message = await run_confirmed(
        session, body.token, session_id, now, actions={action: actions[action]}, typed=True
    )
    if result != "ok" or not outcome:
        await session.rollback()
        await _refused(
            session, actor, f"{action}.ticket", {"ticket_id": pending_id, "result": result}
        )
        raise _fail(status.HTTP_409_CONFLICT, result if result != "ok" else "unknown")
    done = outcome[0]
    if not done.ok:
        # The ticket stays used: a refused confirm cannot be replayed.
        _audit(
            session, actor, f"{action}.refused", {"ticket_id": pending_id, "refused": done.message}
        )
        await session.commit()
        raise _fail(status.HTTP_409_CONFLICT, done.message)
    await session.commit()
    return ChangeOutcome(ok=True, message=done.message, change_id=done.change_id)


@router.post("/changes/{pending_id}/confirm", response_model=ChangeOutcome)
async def confirm_change(
    pending_id: DbId,
    body: TypedConfirm,
    session: AppSession,
    session_id: WebSession,
    actor: Caller,
    installed: InstalledTags,
    approved: Approved,
    now: Now,
) -> ChangeOutcome:
    return await _confirm(
        action=CHANGE_ACTION,
        pending_id=pending_id,
        body=body,
        session=session,
        session_id=session_id,
        actor=actor,
        installed=installed,
        approved=approved,
        now=now,
    )


@router.post("/rollbacks/{pending_id}/confirm", response_model=ChangeOutcome)
async def confirm_rollback(
    pending_id: DbId,
    body: TypedConfirm,
    session: AppSession,
    session_id: WebSession,
    actor: Caller,
    installed: InstalledTags,
    approved: Approved,
    now: Now,
) -> ChangeOutcome:
    return await _confirm(
        action=ROLLBACK_ACTION,
        pending_id=pending_id,
        body=body,
        session=session,
        session_id=session_id,
        actor=actor,
        installed=installed,
        approved=approved,
        now=now,
    )


# --- pull requests (Task 2) -------------------------------------------------------------------


@router.post("/requests", response_model=PullRequestOut)
async def ask_pull(
    body: PullRequest, session: AppSession, actor: Caller, approved: Approved
) -> PullRequestOut:
    """Queue an owner-run pull of an approved tag. Nothing is downloaded here."""
    if approved is None:
        raise _fail(status.HTTP_503_SERVICE_UNAVAILABLE, "Approved list unavailable")
    result = await request_model(session, body.tag, Role(body.role), approved)
    detail = {"tag": body.tag, "role": body.role, "ok": result.ok, "message": result.message}
    _audit(session, actor, "models.request", detail)
    await session.commit()
    if not result.ok or result.request_id is None:
        raise _fail(status.HTTP_409_CONFLICT, result.message)
    return PullRequestOut(request_id=result.request_id, message=result.message)
