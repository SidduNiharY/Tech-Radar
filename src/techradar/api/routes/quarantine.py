"""`GET /v1/quarantine`: items held for review (Phase 4 Task 5b, read-only).

Shows a file name, never the stored path. Released and deleted items are not listed.

Not here (they change data, so they need a ticket and Opus):
`POST /quarantine/{id}/release` and `/delete`.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from fastapi import APIRouter
from sqlalchemy import select

from techradar.api.deps import RoSession
from techradar.api.schemas import QuarantineOut
from techradar.db.models import QuarantineItem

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
