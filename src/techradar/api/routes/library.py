"""Library screen GET routes (Phase 4 Task 5b, read-only). SEC: SEC-27, SEC-28, SEC-54.

Documents and chapters show their status and trust, never a stored path. A document released
from quarantine shows `flagged`.

Not here (it changes data): `POST /library/chapters/{id}/read` (queues `make_chapter_cards_job`).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from techradar.api.deps import DbId, RoSession
from techradar.api.schemas import ChapterOut, DocOut
from techradar.db.models import LibraryChapter, LibraryDoc

router = APIRouter(prefix="/library", tags=["library"])

MAX_DOCS = 500
MAX_CHAPTERS = 1000


@router.get("/docs", response_model=list[DocOut])
async def docs(session: RoSession) -> list[DocOut]:
    counts = (
        select(LibraryChapter.doc_id, func.count().label("n"))
        .group_by(LibraryChapter.doc_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(LibraryDoc, func.coalesce(counts.c.n, 0))
            .outerjoin(counts, counts.c.doc_id == LibraryDoc.id)
            .order_by(LibraryDoc.created_at.desc(), LibraryDoc.id.desc())
            .limit(MAX_DOCS)
        )
    ).all()
    return [
        DocOut(
            id=d.id,
            title=d.title,
            kind=d.kind,
            status=d.status,
            n_chapters=int(n),
            trust=d.trust,
            flagged=bool(d.flagged),
            ready_at=d.ready_at,
        )
        for d, n in rows
    ]


def pages_label(start: int | None, end: int | None) -> str | None:
    if start is None:
        return None
    return str(start) if end is None or end == start else f"{start}-{end}"


@router.get("/docs/{doc_id}/chapters", response_model=list[ChapterOut])
async def chapters(doc_id: DbId, session: RoSession) -> list[ChapterOut]:
    if await session.get(LibraryDoc, doc_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    rows = (
        (
            await session.execute(
                select(LibraryChapter)
                .where(LibraryChapter.doc_id == doc_id)
                .order_by(LibraryChapter.ordinal)
                .limit(MAX_CHAPTERS)
            )
        )
        .scalars()
        .all()
    )
    return [
        ChapterOut(
            id=c.id,
            ordinal=c.ordinal,
            title=c.title,
            pages=pages_label(c.page_start, c.page_end),
            read=c.read_at is not None,
            has_summary=c.summary_path is not None,
        )
        for c in rows
    ]
