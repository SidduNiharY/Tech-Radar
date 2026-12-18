"""`POST /v1/feedback`: owner feedback signals from the web app (Phase 11 Task 2).

SEC: SEC-27, SEC-49. Only the owner reaches this route (behind `require_caller`);
deduplication (once per target/signal/day) and the 120/hour cap are enforced in
`record_feedback`.
"""

from __future__ import annotations

from fastapi import APIRouter

from techradar.api.deps import AppSession, AppSettings, Now
from techradar.api.schemas import FeedbackRequest, FeedbackResponse
from techradar.feedback.signals import record_feedback

router = APIRouter(prefix="/feedback", tags=["feedback"])


@router.post("", response_model=FeedbackResponse)
async def submit_feedback(
    body: FeedbackRequest,
    session: AppSession,
    settings: AppSettings,
    now: Now,
) -> FeedbackResponse:
    """Record one owner feedback signal (`recorded`, `duplicate`, `ignored`, `rate_limited`)."""
    result = await record_feedback(
        session,
        kind=body.kind,
        target_id=body.target_id,
        signal=body.signal,
        actor="web",
        chat_id=None,
        owner_id=settings.telegram_owner_chat_id,
        now=now,
    )
    if result == "recorded":
        await session.commit()
    return FeedbackResponse(result=result)
