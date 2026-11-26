"""`GET /v1/profile` against the real database (marker `db`, server only).

SEC: SEC-27, SEC-28, SEC-54. Run with `make test-db`.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from techradar.db.models import ImprovementLog, PreferenceRule, Weight
from techradar.settings import Settings
from tests.api.conftest import AUTH
from tests.api.dbread import read_client_for
from tests.api.dbutil import run_db

pytestmark = pytest.mark.db

TABLES = (
    "preference_rules",
    "topic_mastery",
    "weights",
    "liked_examples",
    "improvement_log",
    "improvement_reports",
)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    yield from read_client_for(settings, TABLES)


def test_only_active_and_proposed_rules_with_their_origin(client: TestClient) -> None:
    async def seed(session: AsyncSession) -> None:
        for status, evidence in (
            ("active", {"setup": True}),
            ("proposed", {}),
            ("ignored", {}),
            ("undone", {}),
        ):
            session.add(
                PreferenceRule(
                    mode="gate",
                    field="order",
                    value="formula_first",
                    evidence=evidence,
                    status=status,
                )
            )

    run_db(seed)
    rules = client.get("/v1/profile", headers=AUTH).json()["rules"]
    assert sorted((r["status"], r["origin"]) for r in rules) == [
        ("active", "setup"),
        ("proposed", "automatic"),
    ]


def test_weights_are_the_50_furthest_from_one_and_changes_are_capped(client: TestClient) -> None:
    async def seed(session: AsyncSession) -> None:
        session.add_all([Weight(kind="topic", key=f"t{i}", value=1.0 + i / 100) for i in range(60)])
        session.add_all(
            [
                ImprovementLog(
                    kind="weight", key=f"t{i}", before=None, after={"v": i}, automatic=True
                )
                for i in range(60)
            ]
        )

    run_db(seed)
    body = client.get("/v1/profile", headers=AUTH).json()
    assert len(body["weights"]) == 50 and body["weights"][0]["key"] == "t59"
    assert "t0" not in {w["key"] for w in body["weights"]}
    assert len(body["changes"]) == 50


def test_empty_database_gives_empty_sections(client: TestClient) -> None:
    body = client.get("/v1/profile", headers=AUTH).json()
    assert all(v == [] for v in body.values())
