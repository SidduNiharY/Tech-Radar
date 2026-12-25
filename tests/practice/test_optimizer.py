"""Tests for bounded FSRS-6 parameter optimizer (Phase 11 Task 9)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fsrs import Rating, ReviewLog
from fsrs.scheduler import (
    DEFAULT_PARAMETERS,
    LOWER_BOUNDS_PARAMETERS,
    UPPER_BOUNDS_PARAMETERS,
)

from techradar.db.models import ActionLog, ImprovementLog, UserSettings
from techradar.practice import optimizer as opt
from techradar.practice.optimizer import (
    FSRS_PARAMS_KEY,
    MIN_REVIEW_LOGS,
    clamp_parameters,
    compute_log_loss,
    optimize,
    optimize_reviews,
)

START = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)


def _synthetic_logs(count: int, *, rating: Rating = Rating.Good) -> list[ReviewLog]:
    logs: list[ReviewLog] = []
    for i in range(count):
        card_id = (i % 20) + 1
        logs.append(
            ReviewLog(
                card_id=card_id,
                rating=rating if i % 5 != 0 else Rating.Again,
                review_datetime=START + timedelta(days=i // 4, hours=i % 4),
                review_duration=None,
            )
        )
    return logs


class FakeAsyncSession:
    def __init__(self, rows: list[ActionLog] | None = None, existing: UserSettings | None = None):
        self.rows = list(rows or [])
        self.settings: dict[str, UserSettings] = {}
        if existing is not None:
            self.settings[existing.key] = existing
        self.logs: list[ImprovementLog] = []

    async def get(self, model: Any, key: Any) -> Any:
        if model is UserSettings:
            return self.settings.get(key)
        return None

    async def execute(self, _stmt: Any) -> Any:
        rows = self.rows

        class _Result:
            def scalars(self) -> Any:
                class _Scalars:
                    def all(self) -> list[ActionLog]:
                        return rows

                return _Scalars()

        return _Result()

    def add(self, obj: Any) -> None:
        if isinstance(obj, UserSettings):
            self.settings[obj.key] = obj
        elif isinstance(obj, ImprovementLog):
            self.logs.append(obj)

    async def flush(self) -> None:
        return None


def test_clamp_parameters_enforces_bounds_and_rejects_bad_values() -> None:
    wild = [-100.0 if i % 2 == 0 else 9999.0 for i in range(len(DEFAULT_PARAMETERS))]
    clamped = clamp_parameters(wild)
    assert len(clamped) == len(DEFAULT_PARAMETERS)
    for val, lo, hi in zip(clamped, LOWER_BOUNDS_PARAMETERS, UPPER_BOUNDS_PARAMETERS, strict=True):
        assert lo <= val <= hi

    with pytest.raises(ValueError):
        clamp_parameters([1.0, 2.0])
    with pytest.raises(ValueError):
        clamp_parameters([math.nan, *DEFAULT_PARAMETERS[1:]])
    with pytest.raises(ValueError):
        clamp_parameters([math.inf, *DEFAULT_PARAMETERS[1:]])


def test_optimize_reviews_requires_minimum_count() -> None:
    logs = _synthetic_logs(MIN_REVIEW_LOGS - 1)
    res = optimize_reviews(logs)
    assert res.status == "not_enough"
    assert res.review_count == MIN_REVIEW_LOGS - 1


def test_optimize_reviews_keeps_worse_parameters(monkeypatch: pytest.MonkeyPatch) -> None:
    logs = _synthetic_logs(120)

    class WorseOptimizer:
        def __init__(self, _logs: Any) -> None:
            pass

        def compute_optimal_parameters(self, verbose: bool = False) -> list[float]:
            return [float(x) + 0.1 for x in DEFAULT_PARAMETERS]

    # Force current loss lower than candidate loss to verify fail-safe keep behavior.
    def _fake_loss(params: Any, _logs: Any) -> float:
        return 0.40 if abs(params[0] - DEFAULT_PARAMETERS[0]) < 1e-3 else 0.55

    monkeypatch.setattr(opt, "compute_log_loss", _fake_loss)
    res = optimize_reviews(logs, optimizer_cls=WorseOptimizer)
    assert res.status == "kept"
    assert res.current_loss == 0.40
    assert res.candidate_loss == 0.55


def test_optimize_reviews_adopts_clamped_better_parameters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logs = _synthetic_logs(120)

    class ExtremeOptimizer:
        def __init__(self, _logs: Any) -> None:
            pass

        def compute_optimal_parameters(self, verbose: bool = False) -> list[float]:
            # Returns out-of-bounds values; optimizer must clamp them before evaluation/adoption.
            return [9999.0 if i == 0 else float(x) for i, x in enumerate(DEFAULT_PARAMETERS)]

    def _fake_loss(params: Any, _logs: Any) -> float:
        return 0.30 if params[0] == UPPER_BOUNDS_PARAMETERS[0] else 0.50

    monkeypatch.setattr(opt, "compute_log_loss", _fake_loss)
    res = optimize_reviews(logs, optimizer_cls=ExtremeOptimizer)
    assert res.status == "adopted"
    assert res.new_params is not None
    assert res.new_params[0] == UPPER_BOUNDS_PARAMETERS[0]
    assert res.candidate_loss == 0.30


def test_optimize_reviews_handles_optimizer_errors() -> None:
    logs = _synthetic_logs(120)

    class BrokenOptimizer:
        def __init__(self, _logs: Any) -> None:
            pass

        def compute_optimal_parameters(self, verbose: bool = False) -> list[float]:
            raise RuntimeError("boom")

    res = optimize_reviews(logs, optimizer_cls=BrokenOptimizer)
    assert res.status == "failed"
    assert res.reason == "optimizer error: RuntimeError"


def test_compute_log_loss_returns_finite_value() -> None:
    logs = _synthetic_logs(40)
    loss = compute_log_loss(DEFAULT_PARAMETERS, logs)
    assert math.isfinite(loss) and loss > 0.0


async def test_optimize_persists_settings_and_log_on_adopt(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [
        ActionLog(
            id=i + 1,
            kind="card_review",
            target=f"card:{(i % 15) + 1}",
            source="3" if i % 4 else "1",
            at=START + timedelta(days=i // 4, hours=i % 4),
        )
        for i in range(120)
    ]
    session = FakeAsyncSession(rows=rows)

    class BetterOptimizer:
        def __init__(self, _logs: Any) -> None:
            pass

        def compute_optimal_parameters(self, verbose: bool = False) -> list[float]:
            return [round(float(x) + 0.01, 6) for x in DEFAULT_PARAMETERS]

    def _fake_loss(params: Any, _logs: Any) -> float:
        return 0.25 if abs(params[0] - (DEFAULT_PARAMETERS[0] + 0.01)) < 1e-4 else 0.55

    monkeypatch.setattr(opt, "compute_log_loss", _fake_loss)
    now = datetime(2026, 12, 1, 22, 0, tzinfo=UTC)
    res = await optimize(session, now, optimizer_cls=BetterOptimizer)  # type: ignore[arg-type]

    assert res.status == "adopted"
    assert FSRS_PARAMS_KEY in session.settings
    assert session.settings[FSRS_PARAMS_KEY].value == res.new_params
    assert len(session.logs) == 1
    assert session.logs[0].kind == "fsrs"
    assert session.logs[0].automatic is True
