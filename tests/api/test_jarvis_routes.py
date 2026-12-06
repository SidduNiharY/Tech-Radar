"""`/v1/jarvis` against the real database (marker `db`). Phase 12 Tasks 3, 4 and 9.

The routes commit, so the tables are emptied before and after (TR_DB_TESTS_MAY_WIPE=1).
The turn job is not run here (the queue is a recording fake); `run_turn` is called directly
where a reply is needed.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from techradar.api.routes import jarvis as jarvis_routes
from techradar.db.models import JarvisGreeting, JarvisWrite, PendingAction, Plan
from techradar.jarvis.skills import PendingWrite
from techradar.jarvis.tools import ticket_for, voice_session_id
from techradar.jarvis.turn import TurnDeps, run_turn
from techradar.settings import Settings
from techradar.tickets import create_ticket
from tests.api.conftest import AUTH, NOW, FakeDefer
from tests.api.dbutil import db_client, may_wipe, run_db, wipe
from tests.fakes import FakeCompleter

pytestmark = pytest.mark.db

TAB = "tab0123456789abcdef"
TOMORROW = NOW.date() + timedelta(days=1)
LINE = "🎓 GOV: polity (60 min) at 19:00"


@pytest.fixture
def defer() -> FakeDefer:
    return FakeDefer()


@pytest.fixture
def client(settings: Settings, defer: FakeDefer) -> Iterator[TestClient]:
    may_wipe()
    wipe()
    c = db_client(settings, defer)
    c.app.dependency_overrides[jarvis_routes.get_turn_wait] = lambda: 0.0
    yield c
    wipe()


def _session(client: TestClient, device: str = "mac") -> int:
    r = client.post("/v1/jarvis/sessions", json={"device": device}, headers=AUTH)
    assert r.status_code == 200
    return int(r.json()["session_id"])


def _plan_ticket(jsid: int) -> tuple[int, str]:
    async def make(session: AsyncSession) -> tuple[int, str]:
        p = PendingWrite(
            action="jarvis.plan_add", args={"day": TOMORROW.isoformat(), "lines": [LINE]},
            summary="Add 60 minutes of polity tomorrow at 19:00.",
        )  # fmt: skip
        t = await ticket_for(session, jsid, p, NOW)
        return t.id, t.token

    return run_db(make)


def _lines() -> list[str]:
    async def read(session: AsyncSession) -> list[str]:
        row = await session.get(Plan, TOMORROW)
        return list(row.lines) if row else []

    return run_db(read)


def test_turn_timeout_goes_slow(client: TestClient, defer: FakeDefer) -> None:
    jsid = _session(client)
    r = client.post(
        "/v1/jarvis/turn",
        headers=AUTH,
        json={"session_id": jsid, "transcript": "Explain the Taylor rule"},
    )
    body = r.json()
    assert r.status_code == 200
    assert body["say"] == "Let me think about that." and body["slow"] is True
    assert body["ticket_id"] is None
    assert defer.calls == [("jarvis_turn", {"turn_id": body["turn_id"]})]


def test_turn_returns_the_reply_with_its_token(client: TestClient, defer: FakeDefer) -> None:
    jsid = _session(client)
    r = client.post(
        "/v1/jarvis/turn", headers=AUTH,
        json={"session_id": jsid, "transcript": "add an hour of polity tomorrow at seven"},
    )  # fmt: skip
    turn_id = r.json()["turn_id"]
    reply = (
        '{"skill": "plan", "args": {"op": "add", "goal": "gov", "topic": "polity", '
        '"minutes": 60, "day": "tomorrow", "at": "19:00"}}'
    )
    run_db(lambda s: run_turn(s, turn_id, TurnDeps(FakeCompleter([reply])), NOW))
    r = client.post(f"/v1/jarvis/slow/{turn_id}", headers=AUTH, json={"session_id": jsid})
    assert r.status_code == 200 and r.json()["ticket_token"] and _lines() == []
    # Another session cannot read it.
    other = _session(client)
    r = client.post(f"/v1/jarvis/slow/{turn_id}", headers=AUTH, json={"session_id": other})
    assert r.status_code == 404


def test_turn_in_an_ended_session_is_refused(client: TestClient) -> None:
    jsid = _session(client)
    assert client.post(f"/v1/jarvis/sessions/{jsid}/end", headers=AUTH).status_code == 204
    r = client.post("/v1/jarvis/turn", headers=AUTH, json={"session_id": jsid, "transcript": "hi"})
    assert r.status_code == 409


def test_confirm_runs_once_inside_the_window(client: TestClient) -> None:
    jsid = _session(client)
    ticket_id, token = _plan_ticket(jsid)
    body = {"session_id": jsid, "ticket_token": token, "utterance": "yes"}
    # Before Jarvis finished speaking, a yes is not a yes (and cancels the ticket).
    assert client.post("/v1/jarvis/confirm", headers=AUTH, json=body).json()["outcome"] == "other"
    ticket_id, token = _plan_ticket(jsid)
    body["ticket_token"] = token
    tts = {"session_id": jsid, "ticket_id": ticket_id}
    assert client.post("/v1/jarvis/tts-ended", headers=AUTH, json=tts).status_code == 204
    r = client.post("/v1/jarvis/confirm", headers=AUTH, json=body)
    assert r.json() == {"outcome": "done", "say": "Done."}
    replay = client.post("/v1/jarvis/confirm", headers=AUTH, json=body)
    assert replay.json()["outcome"] == "expired"
    assert _lines() == [LINE]


def test_tts_ended_of_another_session_opens_nothing(client: TestClient) -> None:
    jsid, other = _session(client), _session(client)
    ticket_id, token = _plan_ticket(jsid)
    tts = {"session_id": other, "ticket_id": ticket_id}
    assert client.post("/v1/jarvis/tts-ended", headers=AUTH, json=tts).status_code == 204
    body = {"session_id": jsid, "ticket_token": token, "utterance": "yes"}
    assert client.post("/v1/jarvis/confirm", headers=AUTH, json=body).json()["outcome"] == "other"
    assert _lines() == []


def test_confirm_refuses_other_actions(client: TestClient) -> None:
    jsid = _session(client)

    async def make(session: AsyncSession) -> str:
        t = await create_ticket(
            session, session_id=voice_session_id(jsid), channel="voice",
            action="quarantine.release", args={"id": 1}, summary="Release?", now=NOW,
        )  # fmt: skip
        return t.token

    token = run_db(make)
    r = client.post(
        "/v1/jarvis/confirm", headers=AUTH,
        json={"session_id": jsid, "ticket_token": token, "utterance": "yes"},
    )  # fmt: skip
    assert r.status_code == 403


def test_voice_ticket_cannot_be_used_from_the_web(client: TestClient) -> None:
    jsid = _session(client)
    ticket_id, token = _plan_ticket(jsid)
    client.post(
        "/v1/jarvis/tts-ended", headers=AUTH, json={"session_id": jsid, "ticket_id": ticket_id}
    )
    r = client.post(
        "/v1/tickets/confirm", headers={**AUTH, "X-TR-Session": TAB}, json={"token": token}
    )
    assert r.json()["result"] in ("unknown", "wrong_session") and _lines() == []


def test_undo_through_a_web_tap(client: TestClient) -> None:
    jsid = _session(client)
    ticket_id, token = _plan_ticket(jsid)
    client.post(
        "/v1/jarvis/tts-ended", headers=AUTH, json={"session_id": jsid, "ticket_id": ticket_id}
    )
    body = {"session_id": jsid, "ticket_token": token, "utterance": "yes"}
    assert client.post("/v1/jarvis/confirm", headers=AUTH, json=body).json()["outcome"] == "done"
    changes = client.get("/v1/jarvis/recent-changes", headers=AUTH).json()
    assert changes[0]["can_undo"] is True
    web = {**AUTH, "X-TR-Session": TAB}
    t = client.post(
        f"/v1/jarvis/writes/{changes[0]['write_id']}/ticket", headers=web, json={"kind": "undo"}
    )
    assert t.status_code == 200
    r = client.post("/v1/tickets/confirm", headers=web, json={"token": t.json()["ticket"]["token"]})
    assert r.json()["result"] == "ok" and _lines() == []
    again = client.post(
        f"/v1/jarvis/writes/{changes[0]['write_id']}/ticket", headers=web, json={"kind": "undo"}
    )
    assert again.status_code == 404


def test_greeting_once_per_device_per_day(client: TestClient) -> None:
    async def seed(session: AsyncSession) -> None:
        session.add(
            JarvisGreeting(
                date=NOW.date(),
                greeting={"opening": "Good afternoon.", "suggestions": []},
                shown_devices=[],
            )
        )

    run_db(seed)
    first = client.post("/v1/jarvis/greeting", headers=AUTH, json={"device": "mac"})
    assert first.status_code == 200 and first.json()["text"].startswith("Good afternoon.")
    assert first.json()["speak"] is True  # 14:30 in Asia/Kolkata is outside quiet hours
    assert (
        client.post("/v1/jarvis/greeting", headers=AUTH, json={"device": "mac"}).status_code == 204
    )
    assert (
        client.post("/v1/jarvis/greeting", headers=AUTH, json={"device": "phone"}).status_code
        == 200
    )

    async def shown(session: AsyncSession) -> list[str]:
        row = await session.get(JarvisGreeting, NOW.date())
        return list(row.shown_devices) if row else []

    assert sorted(run_db(shown)) == ["mac", "phone"]


def test_no_greeting_is_204(client: TestClient) -> None:
    assert (
        client.post("/v1/jarvis/greeting", headers=AUTH, json={"device": "mac"}).status_code == 204
    )


def test_rate_limit_through_the_route(client: TestClient) -> None:
    jsid = _session(client)

    async def five(session: AsyncSession) -> None:
        for i in range(5):
            t = await create_ticket(
                session, session_id=f"voice:old{i}", channel="voice", action="jarvis.plan_add",
                args={"i": i}, summary="x", now=NOW,
            )  # fmt: skip
            session.add(
                JarvisWrite(ticket_id=t.id, action="jarvis.plan_add", args={}, summary="x",
                            status="done", at=NOW - timedelta(seconds=20))
            )  # fmt: skip

    run_db(five)
    ticket_id, token = _plan_ticket(jsid)
    client.post(
        "/v1/jarvis/tts-ended", headers=AUTH, json={"session_id": jsid, "ticket_id": ticket_id}
    )
    body = {"session_id": jsid, "ticket_token": token, "utterance": "yes"}
    r = client.post("/v1/jarvis/confirm", headers=AUTH, json=body).json()
    assert r["outcome"] == "rate_limited" and _lines() == []

    async def status(session: AsyncSession) -> bool:
        row = (
            await session.execute(select(PendingAction).where(PendingAction.id == ticket_id))
        ).scalar_one()
        return row.cancelled_at is not None

    assert run_db(status)
