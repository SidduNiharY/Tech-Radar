"""`GET /v1/profile` (Phase 11 Task 10) without a database. SEC: SEC-27, SEC-28, SEC-54.

The SQL is checked in test_profile_routes.py (marker `db`).
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from starlette.testclient import TestClient

from techradar.api.main import create_app
from techradar.db.models import (
    ImprovementLog,
    ImprovementReport,
    LikedExample,
    PreferenceRule,
    TopicMastery,
    Weight,
)
from tests.api.conftest import AUTH, FakeDefer, use_fakes
from tests.api.readfakes import ScriptedSession

AT = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)


def _rule(i: int, status: str, evidence: dict, report_id: int | None = None) -> PreferenceRule:
    r = PreferenceRule(
        mode="gate",
        field="order",
        value="formula_first",
        evidence=evidence,
        status=status,
        report_id=report_id,
    )
    r.id, r.proposed_at, r.approved_at = i, AT, AT if status == "active" else None
    return r


def _log(i: int, **kw) -> ImprovementLog:
    row = ImprovementLog(
        kind=kw.pop("kind", "weight"),
        key="topic:os",
        before={"value": 1.0},
        after={"value": 1.1},
        automatic=kw.pop("automatic", True),
        undone_at=kw.pop("undone_at", None),
    )
    row.id, row.at = i, AT
    return row


def _profile(settings, *results: list) -> tuple[dict, ScriptedSession]:
    app = create_app(settings)
    session = ScriptedSession(*results)
    use_fakes(app, session, FakeDefer())
    return TestClient(app).get("/v1/profile", headers=AUTH).json(), session


def test_profile_has_the_six_sections_and_each_rule_its_origin(settings) -> None:
    rules = [
        _rule(1, "active", {"setup": True}),
        _rule(2, "active", {}, report_id=5),
        _rule(3, "proposed", {"pattern": "x"}),
    ]
    liked = LikedExample(mode="gate", question="q", answer="a" * 2000, active=True)
    liked.id = 7
    report = ImprovementReport(week_start=date(2026, 11, 16), text="Weekly report", sent_at=AT)
    report.id = 2
    body, session = _profile(
        settings,
        rules,
        [
            TopicMastery(
                topic="Deadlocks",
                level="learning",
                quiz_accuracy=0.7,
                stability_days=3.0,
                reviews=4,
            )
        ],
        [Weight(kind="topic", key="os", value=1.2, floor=0.5, updated_at=AT)],
        [liked],
        [_log(9), _log(8, automatic=False, undone_at=AT)],
        [report],
    )
    assert set(body) == {"rules", "mastery", "weights", "liked_examples", "changes", "reports"}
    assert [(r["id"], r["origin"], r["status"]) for r in body["rules"]] == [
        (1, "setup", "active"),
        (2, "report", "active"),
        (3, "automatic", "proposed"),
    ]
    assert body["mastery"][0]["level"] == "learning"
    assert body["weights"][0]["key"] == "os"
    assert len(body["liked_examples"][0]["answer"]) <= 600  # shown as text, shortened
    assert [(c["id"], c["undone"]) for c in body["changes"]] == [(9, False), (8, True)]
    assert body["changes"][0]["after"] == {"value": 1.1}
    assert body["reports"][0]["text"] == "Weekly report"
    assert session.only_selects() and session.wrote_nothing()


def test_empty_profile(settings) -> None:
    body, _ = _profile(settings)
    assert body == {
        "rules": [],
        "mastery": [],
        "weights": [],
        "liked_examples": [],
        "changes": [],
        "reports": [],
    }


def test_the_sections_are_limited_in_the_query(settings) -> None:
    _, session = _profile(settings)
    limits = [s._limit_clause.value for s in session.statements]  # noqa: SLF001
    assert limits[2] == 50  # weights: top 50 by distance from 1.0
    assert limits[4] == 50  # changes: last 50
    assert limits[5] == 8  # reports: last 8
