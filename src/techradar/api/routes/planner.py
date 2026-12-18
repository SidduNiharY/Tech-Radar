"""Planner routes (Phase 5): daily check-in and study sessions. SEC: SEC-27, SEC-54.

GET routes use the read-only `tr_ro` session (`RoSession`).
POST routes mutate `checkins`, `study_sessions`, `revisions`, and `action_log` via `AppSession`.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from techradar.api.deps import AppSession, DbId, Now, RoSession
from techradar.api.schemas import (
    CheckinOut,
    CheckinRequest,
    StartSessionRequest,
    StopSessionOut,
    StudySessionOut,
)
from techradar.db.models import Revision, StudySession
from techradar.feedback.actions import log_action
from techradar.planner.checkin import get_checkin, record_checkin
from techradar.planner.sessions import (
    Goal,
    local_date,
    revision_dates,
    running_session,
    start_session,
)

router = APIRouter(prefix="/planner", tags=["planner"])


@router.get("/checkin", response_model=CheckinOut)
async def read_checkin(session: RoSession, now: Now) -> CheckinOut:
    """Return today's (India day) check-in scores, or None fields if not logged yet."""
    day = local_date(now)
    row = await get_checkin(session, day)
    if row is None:
        return CheckinOut(date=day)
    return CheckinOut(
        date=day,
        sleep_band=row.get("sleep_band"),
        energy=row.get("energy"),
        mood=row.get("mood"),
    )


@router.post("/checkin", response_model=CheckinOut)
async def write_checkin(body: CheckinRequest, session: AppSession, now: Now) -> CheckinOut:
    """Record today's sleep, energy, and/or mood check-in scores (1..5)."""
    day = local_date(now)
    if body.sleep is not None:
        await record_checkin(session, day, "sleep", body.sleep)
    if body.energy is not None:
        await record_checkin(session, day, "energy", body.energy)
    if body.mood is not None:
        await record_checkin(session, day, "mood", body.mood)
    row = await get_checkin(session, day)
    await session.commit()
    return CheckinOut(
        date=day,
        sleep_band=row.get("sleep_band") if row else body.sleep,
        energy=row.get("energy") if row else body.energy,
        mood=row.get("mood") if row else body.mood,
    )


@router.get("/sessions/current", response_model=StudySessionOut | None)
async def current_session(session: RoSession) -> StudySessionOut | None:
    """Return the currently running study session, or null when idle."""
    active = await running_session(session)
    if active is None:
        return None
    return StudySessionOut(
        id=active.id,
        goal=Goal(active.goal),
        topic=active.topic,
        started_at=active.started_at,
        ended_at=active.ended_at,
        minutes=active.minutes,
    )


@router.post("/sessions", response_model=StudySessionOut, status_code=status.HTTP_201_CREATED)
async def create_session(
    body: StartSessionRequest, session: AppSession, now: Now
) -> StudySessionOut:
    """Start a new study session; 409 if another session is already running."""
    outcome = await start_session(session, body.goal, body.topic, now)
    if outcome == "already_running":
        raise HTTPException(status.HTTP_409_CONFLICT, "A study session is already running")
    active = await running_session(session)
    if active is None:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Internal error")
    await log_action(
        session,
        "session_start",
        f"{body.goal.value}:{body.topic}"[:200],
        topic=body.topic,
        now=now,
    )
    await session.commit()
    return StudySessionOut(
        id=active.id,
        goal=Goal(active.goal),
        topic=active.topic,
        started_at=active.started_at,
        ended_at=active.ended_at,
        minutes=active.minutes,
    )


@router.post("/sessions/{session_id}/stop", response_model=StopSessionOut)
async def stop_study_session(session_id: DbId, session: AppSession, now: Now) -> StopSessionOut:
    """Stop one running study session by id and schedule its 1-7-30(+90) revisions."""
    row = (
        await session.execute(
            select(StudySession).where(StudySession.id == session_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if row.ended_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This study session has already ended")

    raw_min = int((now - row.started_at).total_seconds() / 60)
    minutes = max(1, min(240, raw_min))
    row.ended_at = now
    row.minutes = minutes

    existing_pending = (
        (
            await session.execute(
                select(Revision).where(
                    Revision.topic == row.topic,
                    Revision.done_at.is_(None),
                )
            )
        )
        .scalars()
        .first()
    )
    goal = Goal(row.goal)
    if existing_pending is None:
        rev_dates = revision_dates(local_date(now), goal)
        for rd in rev_dates:
            session.add(
                Revision(
                    goal=row.goal,
                    topic=row.topic,
                    due_date=rd,
                    session_id=row.id,
                )
            )
    else:
        rev_dates = []

    await log_action(
        session,
        "session_end",
        f"{row.goal}:{row.topic}"[:200],
        topic=row.topic,
        now=now,
    )
    await session.commit()
    return StopSessionOut(
        id=row.id,
        goal=goal,
        topic=row.topic,
        minutes=minutes,
        ended_at=now,
        revision_dates=rev_dates,
    )
