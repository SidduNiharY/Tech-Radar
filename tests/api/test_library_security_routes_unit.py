"""Phase 4 Task 5b GET routes (library, quarantine, security) without a database.

SEC: SEC-27, SEC-28, SEC-56, SEC-66. The SQL is checked in test_library_security_routes.py
(marker `db`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from techradar.api.main import create_app
from techradar.db.models import LibraryChapter, LibraryDoc, QuarantineItem
from techradar.hostsec.alerts import Alert, AlertLog, Level
from tests.api.conftest import AUTH, NOW, FakeDefer, api_settings, use_fakes
from tests.api.readfakes import ScriptedSession

READY = datetime(2026, 11, 10, tzinfo=UTC)


def _client(settings, session: ScriptedSession) -> TestClient:
    app = create_app(settings)
    use_fakes(app, session, FakeDefer())
    return TestClient(app)


def _doc(i: int, **kw: Any) -> LibraryDoc:
    d = LibraryDoc(
        sha256="a" * 64,
        title=kw.pop("title", "Indian Economy"),
        kind="pdf",
        origin="library",
        original_path="/data/library/secret/path.pdf",
        size_bytes=1,
        status=kw.pop("status", "ready"),
        trust=kw.pop("trust", "open"),
        flagged=kw.pop("flagged", False),
        ready_at=READY,
    )
    d.id = i
    return d


def _chapter(i: int, **kw: Any) -> LibraryChapter:
    c = LibraryChapter(
        doc_id=1,
        ordinal=i,
        title=f"Ch {i}",
        page_start=kw.pop("ps", 10),
        page_end=kw.pop("pe", 30),
        text_path="/vault/private/ch.txt",
        summary_path=kw.pop("summary", None),
        read_at=kw.pop("read_at", None),
    )
    c.id = 100 + i
    return c


# --- library ----------------------------------------------------------------------------


def test_docs_show_status_trust_and_the_flag_but_no_paths(settings) -> None:
    session = ScriptedSession([(_doc(1), 12), (_doc(2, status="quarantined", flagged=True), 0)])
    body = _client(settings, session).get("/v1/library/docs", headers=AUTH).json()
    assert [(d["id"], d["status"], d["n_chapters"], d["flagged"]) for d in body] == [
        (1, "ready", 12, False),
        (2, "quarantined", 0, True),
    ]
    assert set(body[0]) == {
        "id",
        "title",
        "kind",
        "status",
        "n_chapters",
        "trust",
        "flagged",
        "ready_at",
    }
    assert "path" not in str(body) and session.only_selects()


def test_chapters(settings) -> None:
    session = ScriptedSession(
        [_chapter(1, summary="s.md", read_at=READY), _chapter(2, ps=None, pe=None)],
        rows={(LibraryDoc, 1): _doc(1)},
    )
    body = _client(settings, session).get("/v1/library/docs/1/chapters", headers=AUTH).json()
    assert body == [
        {
            "id": 101,
            "ordinal": 1,
            "title": "Ch 1",
            "pages": "10-30",
            "read": True,
            "has_summary": True,
        },
        {
            "id": 102,
            "ordinal": 2,
            "title": "Ch 2",
            "pages": None,
            "read": False,
            "has_summary": False,
        },
    ]


def test_chapters_of_an_unknown_doc_is_404_and_ids_are_bounded(settings) -> None:
    c = _client(settings, ScriptedSession())
    assert c.get("/v1/library/docs/5/chapters", headers=AUTH).status_code == 404
    for bad in ("0", "-3", str(2**63), "x"):
        assert c.get(f"/v1/library/docs/{bad}/chapters", headers=AUTH).status_code == 422


def test_mark_chapter_read_defers_make_chapter_cards(settings) -> None:
    unread = _chapter(1, read_at=None)
    already = _chapter(2, read_at=READY)
    session = ScriptedSession(rows={(LibraryChapter, 101): unread, (LibraryChapter, 102): already})
    defer = FakeDefer()
    app = create_app(settings)
    use_fakes(app, session, defer)
    c = TestClient(app)

    r = c.post("/v1/library/chapters/101/read", headers=AUTH)
    assert r.status_code == 202
    assert r.json() == {"chapter_id": 101, "queued": True, "already_read": False}
    assert defer.calls == [("make_chapter_cards", {"chapter_id": 101})]

    r2 = c.post("/v1/library/chapters/102/read", headers=AUTH)
    assert r2.status_code == 202
    assert r2.json() == {"chapter_id": 102, "queued": False, "already_read": True}
    assert len(defer.calls) == 1

    assert c.post("/v1/library/chapters/999/read", headers=AUTH).status_code == 404
    assert c.post("/v1/library/chapters/0/read", headers=AUTH).status_code == 422


def test_mark_chapter_read_503_when_queue_unavailable(settings) -> None:
    session = ScriptedSession(rows={(LibraryChapter, 101): _chapter(1, read_at=None)})
    app = create_app(settings)
    use_fakes(app, session, FakeDefer(fail=True))
    r = TestClient(app).post("/v1/library/chapters/101/read", headers=AUTH)
    assert r.status_code == 503
    assert r.json() == {"detail": "Service unavailable"}


# --- quarantine -------------------------------------------------------------------------


def test_quarantine_list_shows_a_name_not_a_path(settings) -> None:
    item = QuarantineItem(
        job_id="j" * 32,
        path="/data/quarantine/ab/evil.pdf",
        origin="telegram upload",
        reasons=["macro", "script"],
    )
    item.id, item.expires_at = 3, NOW + timedelta(days=7)
    session = ScriptedSession([item])
    body = _client(settings, session).get("/v1/quarantine", headers=AUTH).json()
    assert body == [
        {
            "id": 3,
            "name": "evil.pdf",
            "origin": "telegram upload",
            "reasons": ["macro", "script"],
            "expires_at": "2026-11-29T09:00:00Z",
        }
    ]
    assert session.only_selects() and session.wrote_nothing()


def test_quarantine_propose_release_and_delete_issue_tickets_without_acting(
    settings, monkeypatch
) -> None:
    from techradar.api.routes import quarantine as qroute
    from techradar.db.models import PendingAction
    from techradar.tickets import ACTIONS, Ticket

    tab = "tab0123456789abcdef"
    created: list[dict[str, Any]] = []

    async def fake_release_prompt(_session: Any, item_id: int) -> str | None:
        return "Release evil.pdf? It will be processed as flagged." if item_id == 3 else None

    async def fake_delete_prompt(_session: Any, item_id: int) -> str | None:
        return "Delete evil.pdf? The held file is removed for good." if item_id == 3 else None

    async def fake_create_ticket(_session: Any, **kw: Any) -> Ticket:
        created.append(kw)
        return Ticket(
            id=len(created),
            token="a" * 32,
            summary=kw["summary"],
            expires_at=kw["now"] + timedelta(seconds=60),
        )

    monkeypatch.setattr(qroute, "release_prompt", fake_release_prompt)
    monkeypatch.setattr(qroute, "delete_prompt", fake_delete_prompt)
    monkeypatch.setattr(qroute, "create_ticket", fake_create_ticket)

    session = ScriptedSession()
    app = create_app(settings)
    use_fakes(app, session, FakeDefer())
    c = TestClient(app)

    r_rel = c.post(
        "/v1/quarantine/3/propose-release",
        headers={**AUTH, "X-TR-Session": tab},
    )
    assert r_rel.status_code == 200
    assert r_rel.json()["ticket"]["token"] == "a" * 32
    assert r_rel.json()["ticket"]["expires_at"] == "2026-11-22T09:01:00Z"
    assert created[0]["action"] == "quarantine.release"
    assert created[0]["action"] in ACTIONS
    assert created[0]["args"] == {"id": 3}
    assert created[0]["channel"] == "web"
    assert created[0]["session_id"] == f"web:{tab}"

    r_del = c.post(
        "/v1/quarantine/3/propose-delete",
        headers={**AUTH, "X-TR-Session": tab},
    )
    assert r_del.status_code == 200
    assert created[1]["action"] == "quarantine.delete"
    assert created[1]["action"] in ACTIONS
    assert created[1]["args"] == {"id": 3}
    assert session.commits == 2
    assert not any(isinstance(o, PendingAction) for o in session.deleted)

    # Unknown / already handled item -> 404
    assert (
        c.post(
            "/v1/quarantine/999/propose-release", headers={**AUTH, "X-TR-Session": tab}
        ).status_code
        == 404
    )
    assert (
        c.post(
            "/v1/quarantine/999/propose-delete", headers={**AUTH, "X-TR-Session": tab}
        ).status_code
        == 404
    )

    # Missing or invalid X-TR-Session -> 400
    assert c.post("/v1/quarantine/3/propose-release", headers=AUTH).status_code == 400
    assert (
        c.post(
            "/v1/quarantine/3/propose-delete", headers={**AUTH, "X-TR-Session": "bad"}
        ).status_code
        == 400
    )
    # Missing auth -> 401
    assert (
        c.post("/v1/quarantine/3/propose-release", headers={"X-TR-Session": tab}).status_code == 401
    )


# --- security: alerts and heartbeat -----------------------------------------------------


def _log(tmp_path: Path, secrets_dir: Path, alerts: list[Alert], **kw: Any) -> TestClient:
    path = tmp_path / "alerts.jsonl"
    log = AlertLog(path)
    for a in alerts:
        log.append(a)
    app = create_app(api_settings(secrets_dir, alert_log=path, **kw))
    use_fakes(app, ScriptedSession(), FakeDefer())
    return TestClient(app)


def _alert(minutes_ago: int, level: Level = Level.WARNING, **kw: Any) -> Alert:
    return Alert(
        level=level,
        source=kw.pop("source", "falco"),
        rule=kw.pop("rule", "shell in container"),
        service="api",
        summary=kw.pop("summary", "x"),
        at=NOW - timedelta(minutes=minutes_ago),
    )


def test_alert_summary_comes_back_as_data(tmp_path: Path, secrets_dir: Path) -> None:
    c = _log(tmp_path, secrets_dir, [_alert(5, summary="<img src=x> seen")])
    body = c.get("/v1/security/alerts", headers=AUTH).json()
    assert body[0]["summary"] == "<img src=x> seen"
    assert set(body[0]) == {"level", "source", "rule", "service", "summary", "at"}


def test_alerts_newest_first_within_the_days_asked(tmp_path: Path, secrets_dir: Path) -> None:
    c = _log(
        tmp_path,
        secrets_dir,
        [_alert(60 * 24 * 10, rule="old"), _alert(120, rule="b"), _alert(10, rule="a")],
    )
    assert [a["rule"] for a in c.get("/v1/security/alerts", headers=AUTH).json()] == ["a", "b"]
    wide = c.get("/v1/security/alerts", params={"days": 30}, headers=AUTH).json()
    assert [a["rule"] for a in wide] == ["a", "b", "old"]


@pytest.mark.parametrize("days", ["0", "-1", "31", "x", "1.5"])
def test_alert_days_are_bounded(tmp_path: Path, secrets_dir: Path, days: str) -> None:
    c = _log(tmp_path, secrets_dir, [])
    assert c.get("/v1/security/alerts", params={"days": days}, headers=AUTH).status_code == 422


def test_alerts_are_capped_at_500(tmp_path: Path, secrets_dir: Path) -> None:
    c = _log(tmp_path, secrets_dir, [_alert(i % 1000 + 1) for i in range(520)])
    assert len(c.get("/v1/security/alerts", headers=AUTH).json()) == 500


def test_a_token_in_a_summary_is_redacted(tmp_path: Path, secrets_dir: Path) -> None:
    token = "123456789:AAH" + "x" * 32
    c = _log(tmp_path, secrets_dir, [_alert(5, summary=f"leak {token}")])
    assert token not in c.get("/v1/security/alerts", headers=AUTH).text


def test_missing_or_damaged_log_is_an_empty_list(tmp_path: Path, secrets_dir: Path) -> None:
    app = create_app(api_settings(secrets_dir, alert_log=tmp_path / "none.jsonl"))
    use_fakes(app, ScriptedSession(), FakeDefer())
    c = TestClient(app)
    assert c.get("/v1/security/alerts", headers=AUTH).json() == []
    hb = c.get("/v1/security/heartbeat", headers=AUTH).json()
    assert hb == {"last_sent": None, "critical_24h": 0, "warnings_24h": 0}
    (tmp_path / "bad.jsonl").write_text("not json\n{}\n", encoding="utf-8")
    app2 = create_app(api_settings(secrets_dir, alert_log=tmp_path / "bad.jsonl"))
    use_fakes(app2, ScriptedSession(), FakeDefer())
    assert TestClient(app2).get("/v1/security/alerts", headers=AUTH).json() == []


def test_heartbeat_counts_the_last_24_hours(tmp_path: Path, secrets_dir: Path) -> None:
    beat = _alert(30, Level.INFO, source="alerter", rule="heartbeat")
    c = _log(
        tmp_path,
        secrets_dir,
        [
            _alert(10, Level.CRITICAL),
            _alert(20, Level.WARNING),
            _alert(25, Level.WARNING),
            _alert(60 * 30, Level.CRITICAL),
            beat,
        ],
    )
    hb = c.get("/v1/security/heartbeat", headers=AUTH).json()
    assert (hb["critical_24h"], hb["warnings_24h"]) == (1, 2)
    assert hb["last_sent"] == "2026-11-22T08:30:00Z"
