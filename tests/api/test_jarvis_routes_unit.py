"""Jarvis routes without a database (Phase 12 Task 4): the owner check and the input limits.

Every `/v1/jarvis` route is behind require_caller (also covered by
`test_every_v1_route_requires_auth`, which lists every /v1 route); these name them one by one,
for a stranger, a wrong owner and a missing token.
"""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from techradar.api.routes.jarvis import FAST_WAIT_S
from techradar.settings import Settings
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
