"""Quarantine routes (Phase 4 Task 5b). SEC: SEC-27, SEC-28, SEC-54, SEC-56.

- `GET /v1/quarantine` reads held items through `tr_ro` (never exposes stored paths).
- `POST /v1/quarantine/{item_id}/propose-release` and `/propose-delete` issue one-time 60s
  web tickets (`quarantine.release` / `quarantine.delete`) bound to `X-TR-Session`; nothing
  changes until confirmed through `POST /v1/tickets/confirm`.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from techradar.api.deps import AppSession, DbId, Now, RoSession, WebSession
from techradar.api.schemas import QuarantineOut, TicketResponse
from techradar.db.models import QuarantineItem
from techradar.library.quarantine import delete_prompt, release_prompt
from techradar.tickets import create_ticket

router = APIRouter(prefix="/quarantine", tags=["quarantine"])

MAX_ITEMS = 200
MAX_REASONS = 20
NAME_CHARS = 200
TEXT_CHARS = 300


@router.get("", response_model=list[QuarantineOut])
async def quarantine(session: RoSession) -> list[QuarantineOut]:
    rows = (
        (
            await session.execute(
                select(QuarantineItem)
                .where(QuarantineItem.released_at.is_(None), QuarantineItem.deleted_at.is_(None))
                .order_by(QuarantineItem.created_at.desc(), QuarantineItem.id.desc())
                .limit(MAX_ITEMS)
            )
        )
        .scalars()
        .all()
    )
    return [
        QuarantineOut(
            id=q.id,
            name=PurePosixPath(q.path).name[:NAME_CHARS],
            origin=q.origin[:TEXT_CHARS],
            reasons=[r[:TEXT_CHARS] for r in (q.reasons or [])[:MAX_REASONS]],
            expires_at=q.expires_at,
        )
        for q in rows
    ]


@router.post("/{item_id}/propose-release", response_model=TicketResponse)
async def propose_release(
    item_id: DbId,
    session_id: WebSession,
    session: AppSession,
    now: Now,
) -> TicketResponse:
    """Issue a 60s confirmation ticket to release one held item as flagged (SEC-56)."""
    summary = await release_prompt(session, item_id)
    if summary is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    ticket = await create_ticket(
        session,
        session_id=session_id,
        channel="web",
        action="quarantine.release",
        args={"id": item_id},
        summary=summary,
        now=now,
    )
    await session.commit()
    return TicketResponse(ticket=ticket)


@router.post("/{item_id}/propose-delete", response_model=TicketResponse)
async def propose_delete(
    item_id: DbId,
    session_id: WebSession,
    session: AppSession,
    now: Now,
) -> TicketResponse:
    """Issue a 60s confirmation ticket to permanently delete one held item (SEC-56)."""
    summary = await delete_prompt(session, item_id)
    if summary is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    ticket = await create_ticket(
        session,
        session_id=session_id,
        channel="web",
        action="quarantine.delete",
        args={"id": item_id},
        summary=summary,
        now=now,
    )
    await session.commit()
    return TicketResponse(ticket=ticket)
