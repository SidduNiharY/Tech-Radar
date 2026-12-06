"""`GET /v1/progress` against the real database (marker `db`, server only)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from techradar.db.models import StudySession
from techradar.settings import Settings
from tests.api.conftest import AUTH
from tests.api.dbread import read_client_for
from tests.api.dbutil import run_db

pytestmark = pytest.mark.db

TABLES = ("study_sessions", "quiz_attempts", "checkins", "flashcards", "user_settings")


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    yield from read_client_for(settings, TABLES)


def test_minutes_of_the_named_week_only(client: TestClient) -> None:
    async def seed(session: AsyncSession) -> None:
        for day, minutes in ((17, 90), (3, 45)):  # Nov 17 is in 2026-W47, Nov 3 is not
            session.add(
                StudySession(
                    goal="dev",
                    topic="fastapi",
                    started_at=datetime(2026, 11, day, 4, 0, tzinfo=UTC),
                    ended_at=datetime(2026, 11, day, 5, 30, tzinfo=UTC),
                    minutes=minutes,
                )
            )

    run_db(seed)
    body = client.get("/v1/progress?week=2026-W47", headers=AUTH).json()
    assert body["minutes_by_goal"] == {"dev": 90}
    assert body["targets"]["dev"] == 600  # the default target, no settings row yet
    assert body["pattern"] is None


def test_an_empty_week_is_all_zero(client: TestClient) -> None:
    body = client.get("/v1/progress?week=2026-W10", headers=AUTH).json()
    assert body["minutes_by_goal"] == {}
    assert (body["streak_days"], body["cards_reviewed"], body["quiz_accuracy"]) == (0, 0, None)


def test_a_get_never_writes(client: TestClient) -> None:
    client.get("/v1/progress", headers=AUTH)

    async def count(session: AsyncSession) -> int:
        from sqlalchemy import func, select

        return int(
            (await session.execute(select(func.count()).select_from(StudySession))).scalar_one()
        )

    assert run_db(count, role="ro") == 0
