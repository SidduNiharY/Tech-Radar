"""Library screen routes (Phase 4 Tasks 5b & 6c). SEC: SEC-27, SEC-28, SEC-54, SEC-57.

GET routes use the read-only `tr_ro` session and never expose stored paths.
`POST /v1/library/uploads` streams raw file bytes with `X-TR-Filename` into
`data/library-uploads` using hardened O_NOFOLLOW writes (D48, SEC-57) and defers `index_sync`.
`POST /v1/library/chapters/{chapter_id}/read` defers `make_chapter_cards` (my click, no ticket).
"""

from __future__ import annotations

import logging
from collections import deque
from datetime import datetime, timedelta

from fastapi import APIRouter, Header, HTTPException, Request, status
from sqlalchemy import func, select

from techradar.api.deps import DbId, DeferJob, Now, RoSession, UploadLimitsDep, UploadsDir
from techradar.api.schemas import ChapterOut, ChapterReadResponse, DocOut, UploadResponse
from techradar.api.uploads import (
    SecurityError,
    UnsupportedUploadError,
    UploadStorageFullError,
    UploadTooLargeError,
    decode_upload_filename,
    save_library_upload_stream,
)
from techradar.db.models import LibraryChapter, LibraryDoc
from techradar.worker.names import MAKE_CHAPTER_CARDS

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/library", tags=["library"])

MAX_DOCS = 500
MAX_CHAPTERS = 1000
INDEX_SYNC_TASK = "techradar.worker.tasks.index_sync"
UPLOAD_WINDOW = timedelta(hours=1)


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


@router.post(
    "/chapters/{chapter_id}/read",
    response_model=ChapterReadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def mark_chapter_read(
    chapter_id: DbId, session: RoSession, defer: DeferJob
) -> ChapterReadResponse:
    """Queue chapter card/MCQ/revision generation for a chapter the owner marked as read."""
    chapter = await session.get(LibraryChapter, chapter_id)
    if chapter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if chapter.read_at is not None:
        return ChapterReadResponse(chapter_id=chapter_id, queued=False, already_read=True)
    try:
        await defer(MAKE_CHAPTER_CARDS, {"chapter_id": chapter_id})
    except Exception:
        logger.exception("could not queue make_chapter_cards")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Service unavailable") from None
    return ChapterReadResponse(chapter_id=chapter_id, queued=True, already_read=False)


def _upload_timestamps(request: Request) -> deque[datetime]:
    stamps = getattr(request.app.state, "upload_timestamps", None)
    if not isinstance(stamps, deque):
        stamps = deque()
        request.app.state.upload_timestamps = stamps
    return stamps


@router.post(
    "/uploads",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_library_file(
    request: Request,
    defer: DeferJob,
    now: Now,
    uploads_dir: UploadsDir,
    limits: UploadLimitsDep,
    x_tr_filename: str | None = Header(None),
) -> UploadResponse:
    """Save a raw uploaded file into `data/library-uploads` and defer `index_sync` (D48, SEC-57).

    Never parses or opens the file; the Intake Gateway and sandboxed parser inspect it.
    """
    content_type = (request.headers.get("content-type") or "").lower()
    if content_type.startswith("multipart/"):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Unsupported media type; send raw file bytes with X-TR-Filename",
        )

    stamps = _upload_timestamps(request)
    cutoff = now - UPLOAD_WINDOW
    while stamps and stamps[0] <= cutoff:
        stamps.popleft()
    if len(stamps) >= limits.max_per_hour:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many uploads; try again later",
        )

    try:
        filename = decode_upload_filename(x_tr_filename)
    except UnsupportedUploadError:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Unsupported file type",
        ) from None
    except ValueError, SecurityError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid filename") from None

    try:
        saved_path, size_bytes = await save_library_upload_stream(
            filename,
            request.stream(),
            uploads_dir,
            max_bytes=limits.max_bytes,
            max_dir_bytes=limits.max_dir_bytes,
        )
    except UploadTooLargeError:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "Request body too large",
        ) from None
    except UploadStorageFullError:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            "Upload folder full",
        ) from None
    except UnsupportedUploadError:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Unsupported file type",
        ) from None
    except FileExistsError:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Too many files with the same name",
        ) from None
    except ValueError, SecurityError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid upload") from None

    stamps.append(now)
    queued = True
    try:
        await defer(INDEX_SYNC_TASK, {})
    except Exception:
        logger.warning("upload saved but could not immediately queue index_sync")
        queued = False

    return UploadResponse(name=saved_path.name, size_bytes=size_bytes, queued=queued)
