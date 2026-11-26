"""`GET /v1/progress?week=YYYY-Www`: one week of study progress (Phase 5 Task 4, read-only).

The week is checked twice: the pattern keeps junk out, then `parse_week_id` refuses a week that
does not exist. The years are limited so a date can never overflow. No week means this week.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from techradar.api.deps import Now, RoSession
from techradar.api.schemas import WeekProgress
from techradar.planner.progress import parse_week_id, week_bounds, week_progress
from techradar.planner.sessions import local_date
from techradar.user_settings import default_settings, load_user_settings

router = APIRouter(prefix="/progress", tags=["progress"])

MIN_YEAR, MAX_YEAR = 2000, 2100

WeekQuery = Annotated[str | None, Query(pattern=r"^\d{4}-W\d{2}$", max_length=8)]


@router.get("", response_model=WeekProgress)
async def progress(session: RoSession, now: Now, week: WeekQuery = None) -> WeekProgress:
    if week is None:
        week_start, _ = week_bounds(local_date(now))
    else:
        parsed = parse_week_id(week)
        if parsed is None or not MIN_YEAR <= parsed.year <= MAX_YEAR:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not a week")
        week_start = parsed
    mine = await load_user_settings(session, default_settings())
    return await week_progress(session, week_start, targets=dict(mine.weekly_targets_min))
