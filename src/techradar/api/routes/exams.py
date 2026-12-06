"""The exam screen's GET routes (Phase 8 Task 8, read-only). SEC: SEC-27, SEC-28, SEC-54.

Past papers and drills never carry their answer key here. Imported weightage is always
`analysis (unverified)`; a topic tag that is only suggested says so.

Not here (they change data, so they need a ticket and Opus): `POST /pyq/{id}/answer`,
`/drills/{n}/answer`, `/typing/score`, `/pyq/{id}/tag/confirm`, `/sources/{id}/decide`.
Weights for GATE computed from confirmed questions are not served either: the table only holds
imported weightage.
"""

from __future__ import annotations

import random
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import func, select

from techradar.api.deps import AppSettings, Now, RoSession
from techradar.api.schemas import (
    CountdownOut,
    CoverageCell,
    CutoffOut,
    DrillOut,
    MockOut,
    MocksResponse,
    PyqOut,
    SectionOut,
    SourceOut,
    TypingPassage,
    WeightOut,
)
from techradar.db.models import (
    Cutoff,
    MockResult,
    PyqQuestion,
    SyllabusTopic,
    TopicSource,
    Vocab,
)
from techradar.db.models import TopicWeight as WeightRow
from techradar.exams.deliver import day_attempts
from techradar.exams.drills import daily_set, typing_passage
from techradar.exams.final30 import final_30, load_exam_dates
from techradar.exams.syllabus import coverage

router = APIRouter(prefix="/exams", tags=["exams"])

MAX_MOCKS = 100
MAX_CUTOFFS = 200
MAX_WEIGHTS = 500
MAX_SOURCES = 200
MAX_TYPING_SENTENCES = 200

ExamQuery = Annotated[str, Query(min_length=1, max_length=40)]
TopicQuery = Annotated[str | None, Query(min_length=1, max_length=120)]
SourceStatus = Literal["suggested", "confirmed", "dismissed"]


@router.get("/coverage", response_model=list[CoverageCell])
async def exam_coverage(exam: ExamQuery, session: RoSession) -> list[CoverageCell]:
    return [CoverageCell(**c.model_dump()) for c in await coverage(session, exam)]


@router.get("/pyq/next", response_model=PyqOut)
async def next_pyq(exam: ExamQuery, session: RoSession, topic: TopicQuery = None) -> PyqOut:
    stmt = (
        select(PyqQuestion, SyllabusTopic.topic)
        .outerjoin(SyllabusTopic, PyqQuestion.topic_id == SyllabusTopic.id)
        .where(PyqQuestion.exam == exam)
    )
    if topic is not None:
        stmt = stmt.where(func.lower(SyllabusTopic.topic) == topic.lower())
    row = (await session.execute(stmt.order_by(func.random()).limit(1))).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    q, topic_name = row[0], row[1]
    options = [o for o in q.options if isinstance(o, str)] if isinstance(q.options, list) else None
    return PyqOut(
        id=q.id,
        exam=q.exam,
        year=q.year,
        paper=q.paper,
        number=q.number,
        text=q.text,
        options=options,
        qtype=q.qtype,
        marks=float(q.marks),
        topic=topic_name,
        tag_status=q.tag_status,
    )


@router.get("/drills/today", response_model=list[DrillOut])
async def drills_today(session: RoSession, now: Now, settings: AppSettings) -> list[DrillOut]:
    day = now.astimezone(ZoneInfo(settings.tz)).date()
    answered = {
        a.item.get("n") for a in await day_attempts(session, day) if isinstance(a.item, dict)
    }
    return [
        DrillOut(n=n, kind=i.kind, question=i.question, options=i.options, answered=n in answered)
        for n, i in enumerate(daily_set(day))
    ]


@router.get("/typing/passage", response_model=TypingPassage)
async def typing_today(session: RoSession, now: Now, settings: AppSettings) -> TypingPassage:
    """Today's passage, built from the owner's vocabulary sentences (same all day)."""
    day = now.astimezone(ZoneInfo(settings.tz)).date()
    sentences = (
        (
            await session.execute(
                select(Vocab.sentence).order_by(Vocab.id).limit(MAX_TYPING_SENTENCES)
            )
        )
        .scalars()
        .all()
    )
    rng = random.Random(day.toordinal())  # noqa: S311 (a seeded shuffle, not a secret)
    passage = typing_passage([s for s in sentences if isinstance(s, str)], rng)
    return TypingPassage(passage=passage, keys=len(passage))


def _sections(raw: object) -> list[SectionOut]:
    out: list[SectionOut] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            out.append(SectionOut.model_validate({k: item.get(k) for k in SectionOut.model_fields}))
        except ValidationError:
            continue
    return out


@router.get("/mocks", response_model=MocksResponse)
async def mocks(session: RoSession) -> MocksResponse:
    rows = (
        (
            await session.execute(
                select(MockResult)
                .order_by(MockResult.taken_on.desc(), MockResult.id.desc())
                .limit(MAX_MOCKS)
            )
        )
        .scalars()
        .all()
    )
    cuts = (
        (
            await session.execute(
                select(Cutoff)
                .order_by(Cutoff.exam, Cutoff.year.desc(), Cutoff.tier, Cutoff.category)
                .limit(MAX_CUTOFFS)
            )
        )
        .scalars()
        .all()
    )
    return MocksResponse(
        mocks=[
            MockOut(
                id=m.id,
                exam=m.exam,
                taken_on=m.taken_on,
                total=m.total,
                max_total=m.max_total,
                sections=_sections(m.sections),
                source=m.source,
            )
            for m in rows
        ],
        cutoffs=[
            CutoffOut(exam=c.exam, year=c.year, tier=c.tier, category=c.category, score=c.score)
            for c in cuts
        ],
    )


@router.get("/weights", response_model=list[WeightOut])
async def weights(exam: ExamQuery, session: RoSession) -> list[WeightOut]:
    rows = (
        (
            await session.execute(
                select(WeightRow)
                .where(WeightRow.exam == exam)
                .order_by(WeightRow.weight.desc(), WeightRow.subject, WeightRow.topic)
                .limit(MAX_WEIGHTS)
            )
        )
        .scalars()
        .all()
    )
    total = sum(max(r.weight, 0.0) for r in rows)
    return [
        WeightOut(
            subject=r.subject,
            topic=r.topic,
            weight=r.weight,
            share=(max(r.weight, 0.0) / total) if total > 0 else 0.0,
            source=r.source,
        )
        for r in rows
    ]


@router.get("/countdown", response_model=list[CountdownOut])
async def countdown(session: RoSession, now: Now, settings: AppSettings) -> list[CountdownOut]:
    today = now.astimezone(ZoneInfo(settings.tz)).date()
    dates = await load_exam_dates(session)
    near = final_30(dates, today)
    upcoming = sorted(
        ((d, e) for e, d in dates.items() if d >= today),
        key=lambda x: (x[0], x[1]),
    )
    return [
        CountdownOut(exam=e, date=d, days_left=(d - today).days, final_30=e == near)
        for d, e in upcoming
    ]


@router.get("/sources", response_model=list[SourceOut])
async def sources(
    exam: ExamQuery, session: RoSession, status: SourceStatus = "suggested"
) -> list[SourceOut]:
    rows = (
        await session.execute(
            select(TopicSource, SyllabusTopic)
            .join(SyllabusTopic, TopicSource.topic_id == SyllabusTopic.id)
            .where(SyllabusTopic.exam == exam, TopicSource.status == status)
            .order_by(TopicSource.created_at, TopicSource.id)
            .limit(MAX_SOURCES)
        )
    ).all()
    return [
        SourceOut(
            id=src.id,
            topic=t.topic,
            subject=t.subject,
            kind=src.kind,
            label=src.label,
            status=src.status,
        )
        for src, t in rows
    ]
