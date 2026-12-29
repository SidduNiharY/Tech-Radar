"""Jarvis routes without a database (Phase 12 Task 4): the owner check and the input limits.

Every `/v1/jarvis` route is behind require_caller (also covered by
`test_every_v1_route_requires_auth`, which lists every /v1 route); these name them one by one,
for a stranger, a wrong owner and a missing token.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.testclient import TestClient

from techradar.api.routes.jarvis import FAST_WAIT_S
from techradar.settings import Settings
from techradar.tickets import TTL_S, open_window
from tests.api.conftest import AUTH, OWNER, TOKEN, FakeDefer, FakeSession, app_routes, use_fakes


@pytest.fixture
def fake_client(settings: Settings) -> TestClient:
    """No database: a route that got past validation would only see a fake session."""
    from techradar.api.main import create_app

    app = create_app(settings)
    use_fakes(app, FakeSession(), FakeDefer())
    return TestClient(app)


JARVIS_CALLS = [
    ("POST", "/v1/jarvis/sessions", {"device": "mac"}),
    ("POST", "/v1/jarvis/sessions/1/end", None),
    ("POST", "/v1/jarvis/turn", {"session_id": 1, "transcript": "status"}),
    ("POST", "/v1/jarvis/voice-turn", {"session_id": 1, "audio_b64": "T2dnUwAAAAAAAAAAAAAAAQ=="}),
    ("POST", "/v1/jarvis/slow/1", {"session_id": 1}),
    ("POST", "/v1/jarvis/tts-ended", {"session_id": 1, "ticket_id": 1}),
    ("POST", "/v1/jarvis/confirm", {"session_id": 1, "ticket_token": "a" * 32, "utterance": "yes"}),
    ("POST", "/v1/jarvis/greeting", {"device": "phone"}),
    ("GET", "/v1/jarvis/awaiting", None),
    ("GET", "/v1/jarvis/recent-changes", None),
    ("POST", "/v1/jarvis/writes/1/ticket", {"kind": "undo"}),
]


def test_all_jarvis_routes_are_listed(client: TestClient) -> None:
    listed = {
        (m, p)
        for p, methods in app_routes(client.app)
        if p.startswith("/v1/jarvis")
        for m in methods - {"HEAD", "OPTIONS"}
    }
    named = {(m, p.replace("/1", "/{x}")) for m, p, _ in JARVIS_CALLS}
    assert len(listed) == len(JARVIS_CALLS) == len(named)


@pytest.mark.parametrize(("method", "path", "body"), JARVIS_CALLS)
def test_a_stranger_gets_nothing(client: TestClient, method: str, path: str, body: object) -> None:
    assert client.request(method, path, json=body).status_code == 401
    wrong_token = {"X-Service-Token": "nope", "X-TR-User": OWNER}
    assert client.request(method, path, json=body, headers=wrong_token).status_code == 401
    wrong_owner = {"X-Service-Token": TOKEN, "X-TR-User": "friend@tailnet.test"}
    assert client.request(method, path, json=body, headers=wrong_owner).status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"session_id": 1, "transcript": "x" * 1001},
        {"session_id": 1, "transcript": ""},
        {"session_id": 0, "transcript": "hello"},
        {"session_id": 1, "transcript": "hello", "skill": "plan"},  # no smuggled call
        {"session_id": 1, "transcript": "hello", "context": {"last_skill": "plan"}},
    ],
)
def test_turn_input_is_limited(fake_client: TestClient, body: dict[str, object]) -> None:
    assert fake_client.post("/v1/jarvis/turn", json=body, headers=AUTH).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"session_id": 1, "ticket_token": "not-a-token", "utterance": "yes"},
        {"session_id": 1, "ticket_token": "a" * 32, "utterance": "yes" * 100},
        {"session_id": 1, "ticket_token": "a" * 32, "utterance": "yes", "action": "jarvis.undo"},
        {"session_id": 1, "ticket_token": "a" * 32, "utterance": "yes", "args": {"x": 1}},
    ],
)
def test_confirm_takes_only_the_token_and_my_words(
    fake_client: TestClient, body: dict[str, object]
) -> None:
    assert fake_client.post("/v1/jarvis/confirm", json=body, headers=AUTH).status_code == 422


def test_unknown_device_refused(fake_client: TestClient) -> None:
    r = fake_client.post("/v1/jarvis/sessions", json={"device": "tv"}, headers=AUTH)
    assert r.status_code == 422
    r = fake_client.post("/v1/jarvis/greeting", json={"device": "tv"}, headers=AUTH)
    assert r.status_code == 422


def test_tap_ticket_needs_a_browser_tab(fake_client: TestClient) -> None:
    """The undo or apply ticket belongs to one web tab (X-TR-Session); a voice id is refused."""
    r = fake_client.post("/v1/jarvis/writes/1/ticket", json={"kind": "undo"}, headers=AUTH)
    assert r.status_code == 400
    bad = {**AUTH, "X-TR-Session": "voice:1"}
    r = fake_client.post("/v1/jarvis/writes/1/ticket", json={"kind": "undo"}, headers=bad)
    assert r.status_code == 400


def test_fast_wait_is_eight_seconds() -> None:
    assert FAST_WAIT_S == 8.0


class _TicketSession:
    """Minimal async session stub holding one PendingAction-like row for open_window tests."""

    def __init__(self, row: SimpleNamespace) -> None:
        self.row = row
        self.flushes = 0
        self.commits = 0
        self.statements: list[str] = []

    async def execute(self, stmt: Any) -> Any:
        self.statements.append(str(stmt))
        row = self.row

        class _Res:
            def scalar_one_or_none(self) -> SimpleNamespace | None:
                return row if row.used_at is None and row.cancelled_at is None else None

            def first(self) -> tuple[int] | None:
                return (row.id,) if row.used_at is None and row.cancelled_at is None else None

        return _Res()

    async def flush(self) -> None:
        self.flushes += 1

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        pass


@pytest.mark.asyncio
async def test_open_window_is_one_shot_and_cannot_extend_or_resurrect() -> None:
    """SEC-56: open_window opens a waiting ticket once and refuses extend/resurrect calls."""
    t0 = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    row = SimpleNamespace(
        id=1,
        session_id="voice:1",
        channel="voice",
        created_at=t0,
        expires_at=t0 + timedelta(seconds=60 + TTL_S["voice"]),
        used_at=None,
        cancelled_at=None,
    )
    session = _TicketSession(row)

    # First open while Jarvis finished speaking early: starts the 10 s window.
    opened = await open_window(session, 1, at=t0 + timedelta(seconds=8))  # type: ignore[arg-type]
    assert opened is True
    expected_expiry = t0 + timedelta(seconds=8 + TTL_S["voice"])
    assert row.expires_at == expected_expiry
    assert session.flushes == 1

    # Re-calling at the same instant is refused.
    assert await open_window(session, 1, at=t0 + timedelta(seconds=8)) is False  # type: ignore[arg-type]
    assert row.expires_at == expected_expiry
    assert session.flushes == 1

    # Re-calling inside the active 10 s window cannot extend expiry.
    assert await open_window(session, 1, at=t0 + timedelta(seconds=15)) is False  # type: ignore[arg-type]
    assert row.expires_at == expected_expiry
    assert session.flushes == 1

    # Re-calling after expiry cannot resurrect the ticket.
    assert await open_window(session, 1, at=t0 + timedelta(seconds=30)) is False  # type: ignore[arg-type]
    assert row.expires_at == expected_expiry
    assert session.flushes == 1
    assert all("pending_actions.expires_at >" in sql for sql in session.statements)


@pytest.mark.asyncio
async def test_open_window_refuses_never_opened_expired_or_in_window_ticket() -> None:
    """SEC-56: an unopened ticket past starts_at or past expires_at cannot be extended/revived."""
    t0 = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    initial_expiry = t0 + timedelta(seconds=60 + TTL_S["voice"])
    row = SimpleNamespace(
        id=2,
        session_id="voice:1",
        channel="voice",
        created_at=t0,
        expires_at=initial_expiry,
        used_at=None,
        cancelled_at=None,
    )
    session = _TicketSession(row)

    # Natural window already began (8 s remaining <= 10 s TTL): refuse extension.
    assert await open_window(session, 2, at=t0 + timedelta(seconds=62)) is False  # type: ignore[arg-type]
    assert row.expires_at == initial_expiry

    # Already expired at exact boundary and after: refuse resurrection.
    assert await open_window(session, 2, at=initial_expiry) is False  # type: ignore[arg-type]
    assert await open_window(session, 2, at=initial_expiry + timedelta(seconds=5)) is False  # type: ignore[arg-type]
    assert row.expires_at == initial_expiry
    assert session.flushes == 0


def test_tts_ended_route_ignores_second_call_and_expired_ticket(settings: Settings) -> None:
    """SEC-56: POST /v1/jarvis/tts-ended opens the window once and never commits on replay."""
    from techradar.api import deps
    from techradar.api.main import create_app

    t0 = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    clock = [t0 + timedelta(seconds=5)]
    row = SimpleNamespace(
        id=9,
        session_id="voice:1",
        channel="voice",
        created_at=t0,
        expires_at=t0 + timedelta(seconds=60 + TTL_S["voice"]),
        used_at=None,
        cancelled_at=None,
    )
    session = _TicketSession(row)
    app = create_app(settings)
    use_fakes(app, FakeSession(), FakeDefer())

    async def _app_session() -> Any:
        return session

    app.dependency_overrides[deps.get_session] = _app_session
    app.dependency_overrides[deps.get_now] = lambda: clock[0]
    client = TestClient(app)
    body = {"session_id": 1, "ticket_id": 9}

    assert client.post("/v1/jarvis/tts-ended", headers=AUTH, json=body).status_code == 204
    expected_expiry = t0 + timedelta(seconds=5 + TTL_S["voice"])
    assert row.expires_at == expected_expiry
    assert session.commits == 1

    # Second /tts-ended mid-window must not extend or commit.
    clock[0] = t0 + timedelta(seconds=12)
    assert client.post("/v1/jarvis/tts-ended", headers=AUTH, json=body).status_code == 204
    assert row.expires_at == expected_expiry
    assert session.commits == 1

    # Third /tts-ended after expiry must not resurrect or commit.
    clock[0] = t0 + timedelta(seconds=40)
    assert client.post("/v1/jarvis/tts-ended", headers=AUTH, json=body).status_code == 204
    assert row.expires_at == expected_expiry
    assert session.commits == 1
