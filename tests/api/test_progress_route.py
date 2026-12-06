"""`GET /v1/progress?week=YYYY-Www` (Phase 5 Task 4). SEC: SEC-24, SEC-27, SEC-54."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from starlette.testclient import TestClient

from techradar.api.main import create_app
from techradar.api.routes import progress as progress_route
from techradar.planner.progress import Pattern, WeekProgress
from techradar.planner.sessions import Goal
from techradar.user_settings import default_settings
from tests.api.conftest import AUTH, FakeDefer, use_fakes
from tests.api.readfakes import ScriptedSession

WP = WeekProgress(
    minutes_by_goal={"dev": 120},
    targets={"dev": 600},
    streak_days=3,
    quiz_accuracy=0.75,
    cards_reviewed=12,
    pattern=Pattern(text="p", days_low=7, days_high=8, diff_points=12.0),
)


@pytest.fixture
def wired(settings, monkeypatch) -> tuple[TestClient, ScriptedSession, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    async def fake_week_progress(session, week_start, *, targets=None) -> WeekProgress:
        calls.append({"week_start": week_start, "targets": targets})
        return WP

    async def fake_load(session, defaults):
        return default_settings().model_copy(update={"weekly_targets_min": {Goal.DEV: 500}})

    monkeypatch.setattr(progress_route, "week_progress", fake_week_progress)
    monkeypatch.setattr(progress_route, "load_user_settings", fake_load)
    app = create_app(settings)
    session = ScriptedSession()
    use_fakes(app, session, FakeDefer())  # NOW is Sunday 2026-11-22
    return TestClient(app), session, calls


def test_a_named_week_is_turned_into_its_monday(wired) -> None:
    client, session, calls = wired
    r = client.get("/v1/progress?week=2026-W45", headers=AUTH)
    assert r.status_code == 200
    assert r.json() == WP.model_dump(mode="json")
    assert calls[0]["week_start"] == date(2026, 11, 2)
    assert session.wrote_nothing()


def test_no_week_means_this_weeks_monday(wired) -> None:
    client, _session, calls = wired
    assert client.get("/v1/progress", headers=AUTH).status_code == 200
    assert calls[0]["week_start"] == date(2026, 11, 16)  # NOW is Sunday 2026-11-22


def test_the_owners_weekly_targets_are_used(wired) -> None:
    client, _session, calls = wired
    client.get("/v1/progress", headers=AUTH)
    assert calls[0]["targets"] == {Goal.DEV: 500}


@pytest.mark.parametrize(
    "bad",
    [
        "2026-45",
        "2026-W5",
        "W45",
        "2026-W45x",
        "2026-w45",
        "2026-W00",
        "2026-W54",
        "0000-W01",
        "9999-W52",
        "1999-W52",
        "2101-W01",
        "x" * 50,
        "2026-W45%0A",
    ],
)
def test_a_bad_week_is_422_and_never_reaches_the_query(wired, bad: str) -> None:
    client, _session, calls = wired
    assert client.get("/v1/progress", params={"week": bad}, headers=AUTH).status_code == 422
    assert calls == []


def test_the_route_is_in_the_schema(client: TestClient) -> None:
    assert "/v1/progress" in client.get("/openapi.json").json()["paths"]
