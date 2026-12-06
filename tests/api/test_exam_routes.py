"""Phase 8 Task 8 exam GET routes against the real database (marker `db`, server only).

SEC: SEC-27, SEC-28, SEC-54. Run with `make test-db`.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from techradar.db.models import PyqQuestion, SyllabusTopic, TopicSource
from techradar.db.models import TopicWeight as WeightRow
from techradar.settings import Settings
from tests.api.conftest import AUTH
from tests.api.dbread import read_client_for
from tests.api.dbutil import run_db

pytestmark = pytest.mark.db

TABLES = (
    "pyq_questions",
    "topic_sources",
    "topic_weights",
    "drill_attempts",
    "syllabus_topics",
    "user_settings",
    "vocab",
)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    yield from read_client_for(settings, TABLES)


def _seed() -> None:
    async def go(session: AsyncSession) -> None:
        dead = SyllabusTopic(
            exam="GATE", subject="OS", topic="Deadlocks", slug="deadlocks", vault_path="a"
        )
        other = SyllabusTopic(
            exam="GATE", subject="OS", topic="Paging", slug="paging", vault_path="b"
        )
        session.add_all([dead, other])
        await session.flush()
        session.add_all(
            [
                PyqQuestion(
                    exam="GATE",
                    year=2023,
                    paper="CS",
                    number=1,
                    text="Deadlock?",
                    options=["a", "b"],
                    qtype="MCQ",
                    answer_key="B",
                    marks=2,
                    topic_id=dead.id,
                    tag_status="suggested",
                ),
                PyqQuestion(
                    exam="GATE",
                    year=2023,
                    paper="CS",
                    number=2,
                    text="Paging?",
                    options=None,
                    qtype="NAT",
                    answer_key="4",
                    marks=1,
                    topic_id=other.id,
                    tag_status="confirmed",
                ),
                TopicSource(
                    topic_id=dead.id, kind="chapter", ref_id=1, label="OS Ch 7", status="suggested"
                ),
                TopicSource(
                    topic_id=dead.id, kind="chapter", ref_id=2, label="OS Ch 8", status="confirmed"
                ),
                WeightRow(
                    exam="GATE",
                    subject="OS",
                    topic="Deadlocks",
                    weight=6,
                    source="analysis (unverified)",
                ),
                WeightRow(
                    exam="SSC",
                    subject="GK",
                    topic="Polity",
                    weight=3,
                    source="analysis (unverified)",
                ),
            ]
        )

    run_db(go)


def test_next_pyq_filters_by_topic_and_hides_the_key(client: TestClient) -> None:
    _seed()
    body = client.get(
        "/v1/exams/pyq/next", params={"exam": "GATE", "topic": "deadlocks"}, headers=AUTH
    ).json()
    assert (body["number"], body["topic"], body["tag_status"]) == (1, "Deadlocks", "suggested")
    assert "answer_key" not in body
    assert client.get("/v1/exams/pyq/next", params={"exam": "SSC"}, headers=AUTH).status_code == 404


def test_drills_today_hides_keys(client: TestClient) -> None:
    body = client.get("/v1/exams/drills/today", headers=AUTH).json()
    assert len(body) == 20
    assert all("answer_index" not in d and "explanation" not in d for d in body)


def test_sources_default_to_suggested_for_that_exam(client: TestClient) -> None:
    _seed()
    body = client.get("/v1/exams/sources", params={"exam": "GATE"}, headers=AUTH).json()
    assert [s["label"] for s in body] == ["OS Ch 7"]
    done = client.get(
        "/v1/exams/sources", params={"exam": "GATE", "status": "confirmed"}, headers=AUTH
    ).json()
    assert [s["label"] for s in done] == ["OS Ch 8"]


def test_weights_are_per_exam_and_unverified(client: TestClient) -> None:
    _seed()
    body = client.get("/v1/exams/weights", params={"exam": "GATE"}, headers=AUTH).json()
    assert [(w["topic"], w["share"], w["unverified"]) for w in body] == [("Deadlocks", 1.0, True)]


def test_coverage_marks_a_topic_without_a_confirmed_source(client: TestClient) -> None:
    _seed()
    body = client.get("/v1/exams/coverage", params={"exam": "GATE"}, headers=AUTH).json()
    by = {t["topic"]: t for t in body}
    assert by["Deadlocks"]["has_source"] is True and by["Paging"]["has_source"] is False


def test_countdown_and_mocks_and_typing_work_on_empty_tables(client: TestClient) -> None:
    assert client.get("/v1/exams/countdown", headers=AUTH).json() == []
    assert client.get("/v1/exams/mocks", headers=AUTH).json() == {"mocks": [], "cutoffs": []}
    assert len(client.get("/v1/exams/typing/passage", headers=AUTH).json()["passage"]) >= 2000
