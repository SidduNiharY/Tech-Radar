"""Phase 8 Task 8 exam GET routes without a database. SEC: SEC-27, SEC-28, SEC-54.

The SQL is checked in test_exam_routes.py (marker `db`).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from starlette.testclient import TestClient

from techradar.api.main import create_app
from techradar.api.routes import exams as exams_route
from techradar.db.models import (
    Cutoff,
    DrillAttempt,
    MockResult,
    PyqQuestion,
    SyllabusTopic,
    TopicSource,
    Vocab,
)
from techradar.db.models import TopicWeight as WeightRow
from techradar.db.models import UserSettings as SettingsRow
from techradar.exams.drills import daily_set
from techradar.exams.syllabus import TopicCoverage
from tests.api.conftest import AUTH, FakeDefer, use_fakes
from tests.api.readfakes import ScriptedSession

TODAY = date(2026, 11, 22)


def _client(settings, session: ScriptedSession) -> TestClient:
    app = create_app(settings)
    use_fakes(app, session, FakeDefer())
    return TestClient(app)


# --- coverage ---------------------------------------------------------------------------


def test_coverage_cells(settings, monkeypatch) -> None:
    seen: list[str] = []

    async def fake(session, exam):
        seen.append(exam)
        return [
            TopicCoverage(
                subject="OS",
                topic="Deadlocks",
                studied_minutes=40,
                revisions_done=0,
                covered=True,
                n_sources=1,
                has_source=True,
            ),
            TopicCoverage(
                subject="OS",
                topic="Banker's algorithm",
                studied_minutes=0,
                revisions_done=0,
                covered=False,
            ),
        ]

    monkeypatch.setattr(exams_route, "coverage", fake)
    c = _client(settings, ScriptedSession())
    body = c.get("/v1/exams/coverage", params={"exam": "GATE"}, headers=AUTH).json()
    assert seen == ["GATE"]
    assert [(t["topic"], t["covered"], t["has_source"]) for t in body] == [
        ("Deadlocks", True, True),
        ("Banker's algorithm", False, False),
    ]


@pytest.mark.parametrize("path", ["/v1/exams/coverage", "/v1/exams/weights", "/v1/exams/pyq/next"])
def test_exam_is_required_and_bounded(settings, path: str) -> None:
    c = _client(settings, ScriptedSession())
    assert c.get(path, headers=AUTH).status_code == 422
    assert c.get(path, params={"exam": ""}, headers=AUTH).status_code == 422
    assert c.get(path, params={"exam": "x" * 41}, headers=AUTH).status_code == 422


# --- past papers ------------------------------------------------------------------------


def _pyq(**kw: Any) -> PyqQuestion:
    row = PyqQuestion(
        exam="GATE",
        year=2023,
        paper="CS",
        number=4,
        text="What is a deadlock?",
        options=kw.pop("options", ["a", "b", "c", "d"]),
        qtype="MCQ",
        answer_key="B",
        marks=2,
        topic_id=3,
        tag_status=kw.pop("tag_status", "suggested"),
    )
    row.id = 11
    return row


def test_next_pyq_never_carries_the_key_and_shows_a_suggested_tag_as_such(settings) -> None:
    session = ScriptedSession([(_pyq(), "Deadlocks")])
    body = (
        _client(settings, session)
        .get("/v1/exams/pyq/next", params={"exam": "GATE", "topic": "Deadlocks"}, headers=AUTH)
        .json()
    )
    assert body["id"] == 11 and body["topic"] == "Deadlocks"
    assert body["tag_status"] == "suggested"
    assert "answer_key" not in body and "B" not in str(body.get("text"))
    assert set(body) == {
        "id",
        "exam",
        "year",
        "paper",
        "number",
        "text",
        "options",
        "qtype",
        "marks",
        "topic",
        "tag_status",
    }
    assert session.only_selects() and session.wrote_nothing()


def test_next_pyq_none_is_404(settings) -> None:
    c = _client(settings, ScriptedSession([]))
    assert c.get("/v1/exams/pyq/next", params={"exam": "GATE"}, headers=AUTH).status_code == 404


def test_pyq_options_that_are_not_text_are_dropped(settings) -> None:
    session = ScriptedSession([(_pyq(options=["a", 5, None, "b"]), None)])
    body = (
        _client(settings, session)
        .get("/v1/exams/pyq/next", params={"exam": "GATE"}, headers=AUTH)
        .json()
    )
    assert body["options"] == ["a", "b"] and body["topic"] is None


# --- drills -----------------------------------------------------------------------------


def test_drills_today_hide_keys_and_show_what_is_answered(settings) -> None:
    done = DrillAttempt(
        day=TODAY, kind="x", item={"n": 1, "answer_index": 2}, chosen="a", correct=True, seconds=3
    )
    session = ScriptedSession([done])
    body = _client(settings, session).get("/v1/exams/drills/today", headers=AUTH).json()
    items = daily_set(TODAY)
    assert len(body) == len(items) == 20
    assert [d["n"] for d in body] == list(range(20))
    assert [d["answered"] for d in body] == [i == 1 for i in range(20)]
    assert body[0]["question"] == items[0].question and body[0]["options"] == items[0].options
    for d in body:
        assert set(d) == {"n", "kind", "question", "options", "answered"}


# --- typing -----------------------------------------------------------------------------


def test_typing_passage_is_printable_ascii_and_stable_for_the_day(settings) -> None:
    sentences = ["Learning is steady work.", "Naïve café ☃ sentence stays typeable."]
    vocab = [Vocab(word="w", sentence=s, meaning="m") for s in sentences]
    first = (
        _client(settings, ScriptedSession(vocab))
        .get("/v1/exams/typing/passage", headers=AUTH)
        .json()
    )
    again = (
        _client(settings, ScriptedSession(vocab))
        .get("/v1/exams/typing/passage", headers=AUTH)
        .json()
    )
    assert first == again
    assert first["passage"].isascii() and len(first["passage"]) >= 2000
    assert first["keys"] == len(first["passage"])


def test_typing_passage_without_notes_still_has_text(settings) -> None:
    body = (
        _client(settings, ScriptedSession([])).get("/v1/exams/typing/passage", headers=AUTH).json()
    )
    assert len(body["passage"]) >= 2000


# --- mocks, weights, countdown, sources ---------------------------------------------------


def test_mocks_with_cutoffs(settings) -> None:
    mock = MockResult(
        exam="SSC",
        taken_on=date(2026, 11, 1),
        total=123.5,
        max_total=200.0,
        sections=[{"name": "Quant", "score": 32.5, "max_score": 50}, {"junk": 1}, "x"],
        source="scorecard",
    )
    mock.id = 4
    cut = Cutoff(exam="SSC", year=2025, tier="1", category="General", score=136.0, source_url="u")
    body = (
        _client(settings, ScriptedSession([mock], [cut]))
        .get("/v1/exams/mocks", headers=AUTH)
        .json()
    )
    assert body["mocks"][0]["total"] == 123.5
    assert [s["name"] for s in body["mocks"][0]["sections"]] == ["Quant"]
    assert body["cutoffs"] == [
        {"exam": "SSC", "year": 2025, "tier": "1", "category": "General", "score": 136.0}
    ]


def test_weights_are_always_unverified_analysis(settings) -> None:
    rows = [
        WeightRow(
            exam="GATE", subject="OS", topic="Deadlocks", weight=6, source="analysis (unverified)"
        ),
        WeightRow(
            exam="GATE", subject="OS", topic="Paging", weight=2, source="analysis (unverified)"
        ),
    ]
    body = (
        _client(settings, ScriptedSession(rows))
        .get("/v1/exams/weights", params={"exam": "GATE"}, headers=AUTH)
        .json()
    )
    assert [(w["topic"], w["share"]) for w in body] == [("Deadlocks", 0.75), ("Paging", 0.25)]
    assert all(w["unverified"] is True for w in body)


def test_countdown_sorted_with_the_final_30_flag(settings) -> None:
    row = SettingsRow(
        key="exam_dates",
        value={"GATE": "2027-02-06", "SSC CGL": "2026-12-10", "Old": "2026-01-01", "Bad": "x"},
    )
    session = ScriptedSession(rows={(SettingsRow, "exam_dates"): row})
    body = _client(settings, session).get("/v1/exams/countdown", headers=AUTH).json()
    assert [(e["exam"], e["days_left"], e["final_30"]) for e in body] == [
        ("SSC CGL", 18, True),
        ("GATE", 76, False),
    ]


def test_countdown_with_no_dates_is_empty(settings) -> None:
    assert (
        _client(settings, ScriptedSession()).get("/v1/exams/countdown", headers=AUTH).json() == []
    )


def test_sources_default_to_suggested_and_refuse_other_statuses(settings) -> None:
    src = TopicSource(topic_id=3, kind="chapter", ref_id=9, label="OS Ch 7", status="suggested")
    src.id = 5
    topic = SyllabusTopic(exam="GATE", subject="OS", topic="Deadlocks", slug="d", vault_path="p")
    session = ScriptedSession([(src, topic)])
    c = _client(settings, session)
    body = c.get("/v1/exams/sources", params={"exam": "GATE"}, headers=AUTH).json()
    assert body == [
        {
            "id": 5,
            "topic": "Deadlocks",
            "subject": "OS",
            "kind": "chapter",
            "label": "OS Ch 7",
            "status": "suggested",
        }
    ]
    assert "suggested" in str(session.statements[0].compile().params.values())
    for bad in ("x", "'; drop table", "SUGGESTED"):
        r = c.get("/v1/exams/sources", params={"exam": "GATE", "status": bad}, headers=AUTH)
        assert r.status_code == 422
