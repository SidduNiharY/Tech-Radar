"""Model download requests (Phase 10 Task 2). SEC-23, D10, D29.

The app only QUEUES a request (`POST /v1/models/requests`): a `model_requests` row with
status `pending`, and only for a tag the approved list names for that role. Nothing here
pulls a model or talks to Ollama or the internet. The owner pulls with `make pull-approved`
(scripts/pull_approved.py), which reads the queue through `python -m
techradar.models.pull_queue` inside the worker image and marks rows `pulled` or `rejected`.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import ModelRequest
from techradar.llm.roles import Role
from techradar.models.approved import ApprovedEntry, is_approved

NOT_APPROVED = "Not on the approved list."
MAX_PENDING = 20
RequestStatus = Literal["pending", "pulled", "rejected"]


class RequestResult(BaseModel):
    ok: bool
    message: str
    request_id: int | None = None


async def request_model(
    session: AsyncSession, tag: str, role: Role, approved: Sequence[ApprovedEntry]
) -> RequestResult:
    """Queue a pull of an approved tag (once: a second request gives the same row). Flushes."""
    if is_approved(tag, role, approved) is None:
        return RequestResult(ok=False, message=NOT_APPROVED)
    existing = (
        await session.execute(
            select(ModelRequest.id).where(ModelRequest.tag == tag, ModelRequest.status == "pending")
        )
    ).scalar_one_or_none()
    if existing is not None:
        return RequestResult(ok=True, message="Already requested.", request_id=existing)
    waiting = len(
        (await session.execute(select(ModelRequest.id).where(ModelRequest.status == "pending")))
        .scalars()
        .all()
    )
    if waiting >= MAX_PENDING:
        return RequestResult(ok=False, message="Too many requests are waiting.")
    row = ModelRequest(tag=tag, status="pending", note=f"for {role.value}")
    session.add(row)
    await session.flush()
    return RequestResult(
        ok=True, message="Requested. Pull it with make pull-approved.", request_id=row.id
    )


async def pending_requests(session: AsyncSession) -> list[tuple[int, str]]:
    """(id, tag) of every pending request, oldest first."""
    rows = await session.execute(
        select(ModelRequest.id, ModelRequest.tag)
        .where(ModelRequest.status == "pending")
        .order_by(ModelRequest.id)
    )
    return [(int(r.id), str(r.tag)) for r in rows]


async def mark_request(
    session: AsyncSession, request_id: int, status: RequestStatus, note: str = ""
) -> bool:
    """Close a pending request as pulled or rejected. False when it is not pending."""
    if status not in ("pulled", "rejected"):
        raise ValueError("status must be pulled or rejected")
    row = await session.get(ModelRequest, request_id)
    if row is None or row.status != "pending":
        return False
    row.status = status
    if note:
        row.note = note[:200]
    await session.flush()
    return True
