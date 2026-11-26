"""Library skill: each ready book and how many chapters are read, or a proposal to mark a
chapter read (a pending write: it runs only after my "yes")."""

from __future__ import annotations

from datetime import datetime

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import LibraryChapter, LibraryDoc
from techradar.jarvis.skill_impl.ask import find_book
from techradar.jarvis.skills import PendingWrite, SkillResult

BOOKS_MAX = 5
TITLE_MAX = 80


async def propose_mark_read(session: AsyncSession, book: str, chapter: int) -> SkillResult:
    """`Mark chapter 4 of Indian Economy as read?` bound to that chapter's id. Reads only."""
    doc = await find_book(session, book)
    if doc is None:
        return SkillResult(say=f"I can't find a book called {book} in your library.")
    row = (
        await session.execute(
            select(LibraryChapter.id, LibraryChapter.read_at).where(
                LibraryChapter.doc_id == doc.id, LibraryChapter.ordinal == chapter
            )
        )
    ).first()
    if row is None:
        return SkillResult(say=f"That book has no chapter {chapter}.")
    if row.read_at is not None:
        return SkillResult(say=f"Chapter {chapter} is already marked as read.")
    title = " ".join(doc.title.split())[:TITLE_MAX]
    args = {"chapter_id": int(row.id)}
    try:
        summary = f"Mark chapter {chapter} of {title} as read?"
        pending = PendingWrite(action="jarvis.mark_read", args=args, summary=summary)
    except ValidationError:  # a title that looks like a link is not spoken
        summary = f"Mark chapter {chapter} of that book as read?"
        pending = PendingWrite(action="jarvis.mark_read", args=args, summary=summary)
    return SkillResult(say=summary, pending=pending)


async def run(session: AsyncSession, now: datetime, *, book: str | None = None) -> SkillResult:
    """`library status`. Marking a chapter read is a write: it comes with a ticket."""
    stmt = (
        select(
            LibraryDoc.title,
            func.count(LibraryChapter.id),
            func.count(LibraryChapter.read_at),
        )
        .select_from(LibraryDoc)
        .outerjoin(LibraryChapter, LibraryChapter.doc_id == LibraryDoc.id)
        .where(LibraryDoc.status == "ready")
        .group_by(LibraryDoc.id, LibraryDoc.title)
        .order_by(LibraryDoc.title)
    )
    if book:
        stmt = stmt.where(LibraryDoc.title.ilike(f"%{book}%"))
    rows = (await session.execute(stmt)).all()
    if not rows:
        if book:
            return SkillResult(say=f"I can't find a book called {book} in your library.")
        return SkillResult(say="Your library has no books yet.")
    parts = [
        f"{title}: {read} of {total} chapters read." for title, total, read in rows[:BOOKS_MAX]
    ]
    more = len(rows) - BOOKS_MAX
    tail = f" And {more} more." if more > 0 else ""
    return SkillResult(say=" ".join(parts) + tail)
