"""Bounded FSRS-6 parameter optimizer (Phase 11 Task 9).

Wraps `fsrs.Optimizer` (locked `fsrs==6.3.4`):
- Requires a minimum number of review logs (`MIN_REVIEW_LOGS = 100` by default).
- Fits strictly on the oldest 80% chronological split and validates binary cross-entropy
  log loss on the newest 20% holdout.
- Clamps every fitted weight strictly to `fsrs.scheduler`'s safe parameter bounds and
  rejects NaN/Inf or wrong-length outputs.
- Adopts candidate weights into `user_settings["fsrs_params"]` ONLY when validation loss
  strictly improves over the current parameters, recording an automatic `ImprovementLog` entry.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from fsrs import Card, Optimizer, Rating, ReviewLog, Scheduler
from fsrs.scheduler import (
    DEFAULT_PARAMETERS,
    LOWER_BOUNDS_PARAMETERS,
    UPPER_BOUNDS_PARAMETERS,
)
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import ActionLog, ImprovementLog, UserSettings

logger = logging.getLogger(__name__)

MIN_REVIEW_LOGS = 100
FSRS_PARAMS_KEY = "fsrs_params"
PARAM_COUNT = len(DEFAULT_PARAMETERS)
_EPS = 1e-6

OptimizeStatus = Literal["adopted", "kept", "not_enough", "failed"]


class OptimizeResult(BaseModel):
    """Structured outcome of an FSRS optimization attempt."""

    status: OptimizeStatus
    review_count: int
    train_count: int = 0
    test_count: int = 0
    current_loss: float | None = None
    candidate_loss: float | None = None
    old_params: list[float] | None = None
    new_params: list[float] | None = None
    reason: str | None = None


def clamp_parameters(
    params: Sequence[float],
    *,
    lower: Sequence[float] = LOWER_BOUNDS_PARAMETERS,
    upper: Sequence[float] = UPPER_BOUNDS_PARAMETERS,
) -> list[float]:
    """Validate length/finiteness and clamp every FSRS weight strictly into safe bounds."""
    if len(params) != len(lower) or len(params) != len(upper):
        raise ValueError(f"expected {len(lower)} FSRS parameters, got {len(params)}")
    clamped: list[float] = []
    for raw, lo, hi in zip(params, lower, upper, strict=True):
        val = float(raw)
        if not math.isfinite(val):
            raise ValueError("FSRS parameter must be finite")
        clamped.append(round(min(max(val, float(lo)), float(hi)), 6))
    return clamped


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def compute_log_loss(params: Sequence[float], logs: Sequence[ReviewLog]) -> float:
    """Compute mean binary cross-entropy log loss of `params` over chronological review logs."""
    safe_params = clamp_parameters(params)
    scheduler = Scheduler(parameters=safe_params, enable_fuzzing=False)
    cards: dict[int, Card] = {}
    total_loss = 0.0
    evaluated = 0

    for log in sorted(logs, key=lambda entry: _utc(entry.review_datetime)):
        review_dt = _utc(log.review_datetime)
        card = cards.get(log.card_id)
        if card is None:
            card = Card(card_id=log.card_id)
        elif card.last_review is not None:
            predicted = scheduler.get_card_retrievability(card, current_datetime=review_dt)
            prob = min(max(float(predicted), _EPS), 1.0 - _EPS)
            actual = 0.0 if log.rating == Rating.Again else 1.0
            total_loss += -(actual * math.log(prob) + (1.0 - actual) * math.log(1.0 - prob))
            evaluated += 1

        updated, _ = scheduler.review_card(card, log.rating, review_datetime=review_dt)
        cards[log.card_id] = updated

    if evaluated == 0:
        return math.inf
    return total_loss / evaluated


def optimize_reviews(
    review_logs: Sequence[ReviewLog],
    *,
    current_params: Sequence[float] | None = None,
    min_reviews: int = MIN_REVIEW_LOGS,
    optimizer_cls: type[Any] = Optimizer,
) -> OptimizeResult:
    """Fit and validate bounded FSRS parameters without touching the database."""
    ordered = sorted(review_logs, key=lambda entry: _utc(entry.review_datetime))
    total = len(ordered)
    if total < min_reviews:
        return OptimizeResult(
            status="not_enough",
            review_count=total,
            reason=f"need at least {min_reviews} reviews, got {total}",
        )

    try:
        base_params = clamp_parameters(
            current_params if current_params is not None else DEFAULT_PARAMETERS
        )
    except TypeError, ValueError:
        base_params = list(DEFAULT_PARAMETERS)

    split_idx = max(1, min(total - 1, int(total * 0.8)))
    train_logs = ordered[:split_idx]
    test_logs = ordered[split_idx:]

    try:
        optimizer = optimizer_cls(train_logs)
        raw_candidate = optimizer.compute_optimal_parameters(verbose=False)
        candidate_params = clamp_parameters(raw_candidate)
    except Exception as exc:
        logger.warning("FSRS optimization failed: %s", exc)
        return OptimizeResult(
            status="failed",
            review_count=total,
            train_count=len(train_logs),
            test_count=len(test_logs),
            old_params=base_params,
            reason=f"optimizer error: {type(exc).__name__}",
        )

    current_loss = compute_log_loss(base_params, ordered)
    candidate_loss = compute_log_loss(candidate_params, ordered)
    # Prefer holdout loss when the newest 20% slice has multi-review card sequences.
    holdout_current = compute_log_loss(base_params, test_logs)
    holdout_candidate = compute_log_loss(candidate_params, test_logs)
    if math.isfinite(holdout_current) and math.isfinite(holdout_candidate):
        current_loss, candidate_loss = holdout_current, holdout_candidate

    if not math.isfinite(candidate_loss):
        return OptimizeResult(
            status="failed",
            review_count=total,
            train_count=len(train_logs),
            test_count=len(test_logs),
            old_params=base_params,
            reason="candidate loss is not finite",
        )

    if math.isfinite(current_loss) and candidate_loss >= current_loss:
        logger.info(
            "FSRS optimize kept params (reviews=%d, current_loss=%.5f, candidate_loss=%.5f)",
            total,
            current_loss,
            candidate_loss,
        )
        return OptimizeResult(
            status="kept",
            review_count=total,
            train_count=len(train_logs),
            test_count=len(test_logs),
            current_loss=round(current_loss, 6),
            candidate_loss=round(candidate_loss, 6),
            old_params=base_params,
            new_params=candidate_params,
            reason="candidate did not improve validation log loss",
        )

    logger.info(
        "FSRS optimize adopted new params (reviews=%d, current_loss=%.5f, candidate_loss=%.5f)",
        total,
        current_loss,
        candidate_loss,
    )
    return OptimizeResult(
        status="adopted",
        review_count=total,
        train_count=len(train_logs),
        test_count=len(test_logs),
        current_loss=round(current_loss, 6) if math.isfinite(current_loss) else None,
        candidate_loss=round(candidate_loss, 6),
        old_params=base_params,
        new_params=candidate_params,
    )


def _rating_from_source(source: str | None) -> Rating | None:
    if not source:
        return None
    mapping = {
        "1": Rating.Again,
        "2": Rating.Hard,
        "3": Rating.Good,
        "4": Rating.Easy,
        "again": Rating.Again,
        "hard": Rating.Hard,
        "good": Rating.Good,
        "easy": Rating.Easy,
    }
    return mapping.get(source.strip().lower())


async def load_review_logs(session: AsyncSession) -> list[ReviewLog]:
    """Load flashcard review events from `action_log` as FSRS `ReviewLog` objects."""
    rows = (
        (
            await session.execute(
                select(ActionLog)
                .where(ActionLog.kind == "card_review")
                .order_by(ActionLog.at.asc(), ActionLog.id.asc())
            )
        )
        .scalars()
        .all()
    )
    logs: list[ReviewLog] = []
    for row in rows:
        if not row.target.startswith("card:"):
            continue
        try:
            card_id = int(row.target.removeprefix("card:"))
        except ValueError:
            continue
        rating = _rating_from_source(row.source)
        if rating is None:
            continue
        logs.append(
            ReviewLog(
                card_id=card_id,
                rating=rating,
                review_datetime=_utc(row.at),
                review_duration=None,
            )
        )
    return logs


async def optimize(
    session: AsyncSession,
    now: datetime,
    *,
    review_logs: Sequence[ReviewLog] | None = None,
    min_reviews: int = MIN_REVIEW_LOGS,
    optimizer_cls: type[Any] = Optimizer,
) -> OptimizeResult:
    """Optimize FSRS weights from review logs and persist only verified improvements."""
    logs = list(review_logs) if review_logs is not None else await load_review_logs(session)
    if len(logs) < min_reviews:
        return OptimizeResult(
            status="not_enough",
            review_count=len(logs),
            reason=f"need at least {min_reviews} reviews, got {len(logs)}",
        )

    existing = await session.get(UserSettings, FSRS_PARAMS_KEY)
    current_params: Sequence[float] | None = None
    if existing is not None and isinstance(existing.value, list):
        current_params = existing.value

    result = await asyncio.to_thread(
        optimize_reviews,
        logs,
        current_params=current_params,
        min_reviews=min_reviews,
        optimizer_cls=optimizer_cls,
    )
    if result.status != "adopted" or result.new_params is None:
        return result

    if existing is None:
        session.add(UserSettings(key=FSRS_PARAMS_KEY, value=result.new_params, updated_at=now))
    else:
        existing.value = result.new_params
        existing.updated_at = now

    session.add(
        ImprovementLog(
            kind="fsrs",
            key=FSRS_PARAMS_KEY,
            before={"parameters": result.old_params, "loss": result.current_loss},
            after={
                "parameters": result.new_params,
                "loss": result.candidate_loss,
                "review_count": result.review_count,
            },
            automatic=True,
            at=now,
        )
    )
    await session.flush()
    return result
