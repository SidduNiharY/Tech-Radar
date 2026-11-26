"""`GET /v1/profile`: what the system has learned about how I like answers (Phase 11, read-only).

Rules, mastery, weights (the 50 furthest from 1.0), liked examples, the last 50 changes and the
last 8 weekly reports. Ignored and undone rules and retired examples are not shown. Every rule
says where it came from. Text is data: the web renders it as text.

Not here (they change data, so they need a ticket and Opus): `POST /profile/rules/{id}/delete`,
`/profile/examples/{id}/delete`, `/improvements/{log_id}/undo`, `/profile/proposals/{id}/approve`
and `/ignore`, and `POST /v1/feedback`.
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import func, select

from techradar.api.deps import RoSession
from techradar.api.schemas import (
    ChangeOut,
    LikedExampleOut,
    MasteryOut,
    ProfileResponse,
    ReportOut,
    RuleOut,
    WeightOut2,
)
from techradar.db.models import (
    ImprovementLog,
    ImprovementReport,
    LikedExample,
    PreferenceRule,
    TopicMastery,
    Weight,
)

router = APIRouter(tags=["profile"])

MAX_RULES = 100
MAX_MASTERY = 200
MAX_WEIGHTS = 50
MAX_EXAMPLES = 50
MAX_CHANGES = 50
MAX_REPORTS = 8
ANSWER_CHARS = 600


def rule_origin(rule: PreferenceRule) -> str:
    evidence = rule.evidence if isinstance(rule.evidence, dict) else {}
    if evidence.get("setup") is True:
        return "setup"
    return "report" if rule.report_id is not None else "automatic"


@router.get("/profile", response_model=ProfileResponse)
async def profile(session: RoSession) -> ProfileResponse:
    rules = (
        (
            await session.execute(
                select(PreferenceRule)
                .where(PreferenceRule.status.in_(("active", "proposed")))
                .order_by(PreferenceRule.status, PreferenceRule.id)
                .limit(MAX_RULES)
            )
        )
        .scalars()
        .all()
    )
    mastery = (
        (
            await session.execute(
                select(TopicMastery).order_by(TopicMastery.topic).limit(MAX_MASTERY)
            )
        )
        .scalars()
        .all()
    )
    weights = (
        (
            await session.execute(
                select(Weight)
                .order_by(func.abs(Weight.value - 1.0).desc(), Weight.kind, Weight.key)
                .limit(MAX_WEIGHTS)
            )
        )
        .scalars()
        .all()
    )
    liked = (
        (
            await session.execute(
                select(LikedExample)
                .where(LikedExample.active.is_(True))
                .order_by(LikedExample.id.desc())
                .limit(MAX_EXAMPLES)
            )
        )
        .scalars()
        .all()
    )
    changes = (
        (
            await session.execute(
                select(ImprovementLog)
                .order_by(ImprovementLog.at.desc(), ImprovementLog.id.desc())
                .limit(MAX_CHANGES)
            )
        )
        .scalars()
        .all()
    )
    reports = (
        (
            await session.execute(
                select(ImprovementReport)
                .order_by(ImprovementReport.week_start.desc())
                .limit(MAX_REPORTS)
            )
        )
        .scalars()
        .all()
    )
    return ProfileResponse(
        rules=[
            RuleOut(
                id=r.id,
                mode=r.mode,
                field=r.field,
                value=r.value,
                status=r.status,  # type: ignore[arg-type]
                origin=rule_origin(r),  # type: ignore[arg-type]
                proposed_at=r.proposed_at,
                approved_at=r.approved_at,
            )
            for r in rules
        ],
        mastery=[
            MasteryOut(
                topic=m.topic,
                level=m.level,
                quiz_accuracy=m.quiz_accuracy,
                stability_days=m.stability_days,
                reviews=m.reviews,
            )
            for m in mastery
        ],
        weights=[WeightOut2(kind=w.kind, key=w.key, value=w.value, floor=w.floor) for w in weights],
        liked_examples=[
            LikedExampleOut(
                id=e.id, mode=e.mode, question=e.question, answer=e.answer[:ANSWER_CHARS]
            )
            for e in liked
        ],
        changes=[
            ChangeOut(
                id=c.id,
                kind=c.kind,
                key=c.key,
                before=c.before if isinstance(c.before, dict) else None,
                after=c.after if isinstance(c.after, dict) else None,
                automatic=c.automatic,
                at=c.at,
                undone=c.undone_at is not None,
            )
            for c in changes
        ],
        reports=[
            ReportOut(id=r.id, week_start=r.week_start, text=r.text, sent_at=r.sent_at)
            for r in reports
        ],
    )
