"""Profile routes (Phase 11 Task 10). SEC: SEC-27, SEC-28, SEC-48, SEC-54.

- `GET /v1/profile`: read-only view via `tr_ro` (rules, mastery, weights, liked examples,
  changes, weekly reports).
- `PUT /v1/profile`: set structured style rules validated strictly by `StyleRule` (SEC-48).
- `POST /v1/profile/proposals/{rule_id}/approve` and `/ignore`: owner's tap on a weekly
  proposal (204 No Content).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import func, select

from techradar.api.deps import AppSession, DbId, Now, RoSession
from techradar.api.schemas import (
    ChangeOut,
    LikedExampleOut,
    MasteryOut,
    ProfileResponse,
    ProfileStyleUpdateRequest,
    ProfileStyleUpdateResponse,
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
from techradar.feedback.approval import approve_proposal, ignore_proposal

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


@router.put("/profile", response_model=ProfileStyleUpdateResponse)
async def update_profile_style(
    body: ProfileStyleUpdateRequest,
    session: AppSession,
    now: Now,
) -> ProfileStyleUpdateResponse:
    """Update active structured style rules (SEC-48: fixed fields/values only)."""
    activated: list[RuleOut] = []
    for item in body.rules:
        mode_val = item.mode.value if item.mode is not None else None
        stmt = select(PreferenceRule).where(
            PreferenceRule.status == "active",
            PreferenceRule.field == item.field,
            PreferenceRule.mode.is_(None) if mode_val is None else PreferenceRule.mode == mode_val,
        )
        if item.field == "skip_section":
            stmt = stmt.where(PreferenceRule.value == item.value)
        existing = (await session.execute(stmt)).scalars().all()
        replaced_ids: list[int] = []
        for old in existing:
            old.status = "undone"
            replaced_ids.append(old.id)

        row = PreferenceRule(
            mode=mode_val,
            field=item.field,
            value=item.value,
            evidence={"setup": True},
            status="active",
            proposed_at=now,
            approved_at=now,
        )
        session.add(row)
        await session.flush()
        session.add(
            ImprovementLog(
                kind="rule",
                key=f"rule:{row.id}",
                before={"replaced": replaced_ids},
                after={"mode": mode_val, "field": item.field, "value": item.value},
                automatic=False,
                at=now,
            )
        )
        activated.append(
            RuleOut(
                id=row.id,
                mode=row.mode,
                field=row.field,
                value=row.value,
                status="active",
                origin="setup",
                proposed_at=row.proposed_at,
                approved_at=row.approved_at,
            )
        )
    await session.commit()
    return ProfileStyleUpdateResponse(rules=activated)


@router.post(
    "/profile/proposals/{rule_id}/approve",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def approve_profile_proposal(rule_id: DbId, session: AppSession, now: Now) -> Response:
    """Approve one pending improvement proposal from the Profile screen."""
    outcome = await approve_proposal(session, rule_id, now)
    if outcome == "not_found":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if outcome == "not_proposed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Proposal is no longer pending")
    if outcome == "invalid":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid proposal")
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/profile/proposals/{rule_id}/ignore",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def ignore_profile_proposal(rule_id: DbId, session: AppSession) -> Response:
    """Ignore one pending improvement proposal from the Profile screen."""
    ok = await ignore_proposal(session, rule_id)
    if not ok:
        if await session.get(PreferenceRule, rule_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
        raise HTTPException(status.HTTP_409_CONFLICT, "Proposal is no longer pending")
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
