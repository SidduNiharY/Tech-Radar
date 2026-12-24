"""Models admin routes without a database (Phase 10 Tasks 2 and 5). SEC-27, SEC-30, SEC-56.

The ticket and registry functions are replaced by recorders, so these tests pin the ORDER of
the checks: owner first, then the tab, then the typed text, then the token, then Ollama, and
only then the one-time claim. The real tickets and registry run in test_models_admin.py (db).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from starlette.testclient import TestClient

from techradar.api import deps
from techradar.api.main import create_app
from techradar.api.routes import models_admin as route
from techradar.db.models import AuditEvent, PendingAction
from techradar.models.approved import load_approved
from techradar.models.registry import PULL_FIRST, ChangeResult
from techradar.models.switch import CHANGE_ACTION, OLLAMA_AWAY, ROLLBACK_ACTION, Plan
from techradar.tickets import Ticket
from tests.api.conftest import AUTH, NOW, OWNER, FakeDefer, FakeSession, use_fakes

TAB = "tab0123456789abcdef"
TOKEN = "b" * 32
HEADERS = {**AUTH, "X-TR-Session": TAB}
ARGS = {
    "role": "worker",
    "tag": "qwen3.5:9b",
    "family": "qwen",
    "test_id": 5,
    "reason": "better tags",
    "actor": OWNER,
}
ROLL_ARGS = {"change_id": 3, "role": "worker", "tag": "qwen3.5:4b", "actor": OWNER}


class Session(FakeSession):
    def __init__(self) -> None:
        super().__init__()
        self.rollbacks = 0

    async def rollback(self) -> None:
        self.rollbacks += 1
        self.added.clear()


class World:
    """Recorders for everything the routes call; tests set what they return."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, settings: Any) -> None:
        self.app = create_app(settings)
        self.session = Session()
        use_fakes(self.app, self.session, FakeDefer())
        self.installed: frozenset[str] | None = frozenset({"qwen3.5:9b", "qwen3.5:4b"})
        self.ollama_reads = 0
        self.approved: Any = load_approved()
        self.app.dependency_overrides[deps.get_installed_tags] = self._installed
        self.app.dependency_overrides[deps.get_approved] = lambda: self.approved
        self.plan = Plan(
            ok=True,
            message="Switch worker from qwen3.5:4b to qwen3.5:9b?",
            args=ARGS,
            confirm_text="worker:qwen3.5:9b",
            test_id=5,
        )
        self.pending: PendingAction | None = PendingAction(
            id=11, token=TOKEN, session_id=f"web:{TAB}", action=CHANGE_ACTION, args=ARGS
        )
        self.claim: str = "ok"
        self.outcome = ChangeResult(ok=True, message="worker is now qwen3.5:9b", change_id=8)
        self.calls: dict[str, list[Any]] = {
            k: [] for k in ("plan", "ticket", "load", "run", "request")
        }
        for name, fake in {
            "plan_change": self._plan,
            "plan_rollback": self._plan,
            "create_ticket": self._ticket,
            "load_pending": self._load,
            "run_confirmed": self._run,
            "model_actions": self._actions,
        }.items():
            monkeypatch.setattr(route, name, fake)
        self.client = TestClient(self.app)

    async def _installed(self) -> frozenset[str] | None:
        self.ollama_reads += 1
        return self.installed

    async def _plan(self, session: Any, *args: Any, **kw: Any) -> Plan:
        self.calls["plan"].append((args, kw))
        return self.plan

    async def _ticket(self, session: Any, **kw: Any) -> Ticket:
        self.calls["ticket"].append(kw)
        return Ticket(id=11, token=TOKEN, summary=kw["summary"], expires_at=NOW + timedelta(60))

    async def _load(self, session: Any, pending_id: int, session_id: str, action: str) -> Any:
        self.calls["load"].append((pending_id, session_id, action))
        p = self.pending
        if p is None or p.id != pending_id or p.session_id != session_id or p.action != action:
            return None
        return p

    def _actions(self, *, approved: Any, installed: Any, outcome: list[ChangeResult]) -> Any:
        async def act(session: Any, args: Any) -> str:
            outcome.append(self.outcome)
            return self.outcome.message

        return {CHANGE_ACTION: act, ROLLBACK_ACTION: act}

    async def _run(self, session: Any, token: str, session_id: str, now: Any, **kw: Any) -> Any:
        self.calls["run"].append((token, session_id, kw))
        if self.claim != "ok":
            return self.claim, None
        (only,) = kw["actions"].values()
        return "ok", await only(session, ARGS)

    def audits(self) -> list[str]:
        return [a.action for a in self.session.added if isinstance(a, AuditEvent)]

    def confirm(self, text: str, token: str = TOKEN, pending: int = 11, headers=HEADERS) -> Any:
        return self.client.post(
            f"/v1/models/changes/{pending}/confirm",
            headers=headers,
            json={"confirm": text, "token": token},
        )


@pytest.fixture
def w(monkeypatch: pytest.MonkeyPatch, settings: Any) -> World:
    return World(monkeypatch, settings)


ADMIN_ROUTES = [
    ("get", "/v1/models/registry", None),
    ("get", "/v1/models/changes", None),
    ("post", "/v1/models/changes", {"role": "worker", "tag": "qwen3.5:9b", "reason": "x"}),
    ("post", "/v1/models/changes/3/rollback", None),
    ("post", "/v1/models/changes/11/confirm", {"confirm": "worker:qwen3.5:9b", "token": TOKEN}),
    ("post", "/v1/models/rollbacks/11/confirm", {"confirm": "worker:qwen3.5:4b", "token": TOKEN}),
    ("post", "/v1/models/requests", {"tag": "qwen3.5:9b", "role": "worker"}),
]


# --- the owner only -------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ROUTES)
def test_non_owner_caller_is_refused_before_anything(w: World, method, path, body) -> None:
    wrong_user = {**HEADERS, "X-TR-User": "someone@tailnet.test"}
    no_token = {k: v for k, v in HEADERS.items() if k != "X-Service-Token"}
    wrong_token = {**HEADERS, "X-Service-Token": "nope"}
    for headers, code in ((wrong_user, 403), (no_token, 401), (wrong_token, 401)):
        r = w.client.request(method, path, headers=headers, json=body)
        assert r.status_code == code, (path, headers)
    assert w.ollama_reads == 0
    assert all(v == [] for v in w.calls.values())
    assert w.session.commits == 0 and w.session.added == []


def test_post_routes_need_the_tab_session(w: World) -> None:
    for method, path, body in ADMIN_ROUTES:
        if method != "post" or path.endswith("/requests"):
            continue
        for bad in ({}, {"X-TR-Session": "short"}, {"X-TR-Session": "tg:1234567890123456"}):
            r = w.client.post(path, headers={**AUTH, **bad}, json=body)
            assert r.status_code == 400, (path, bad)
    assert w.calls["run"] == [] and w.calls["ticket"] == []


# --- ask --------------------------------------------------------------------------------------


def test_ask_stores_a_web_ticket_of_this_tab(w: World) -> None:
    r = w.client.post(
        "/v1/models/changes",
        headers=HEADERS,
        json={"role": "worker", "tag": "qwen3.5:9b", "reason": "better tags"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["pending_id"] == 11 and body["token"] == TOKEN
    assert body["confirm_text"] == "worker:qwen3.5:9b" and body["test"] == {"id": 5, "passed": True}
    (kw,) = w.calls["ticket"]
    assert kw["session_id"] == f"web:{TAB}" and kw["channel"] == "web"
    assert kw["action"] == CHANGE_ACTION and kw["args"] == ARGS
    (_, plan_kw) = w.calls["plan"][0]
    assert plan_kw["actor"] == OWNER  # the actor is the checked owner login, not a field
    assert w.audits() == ["models.change.request"] and w.session.commits == 1
    assert w.calls["run"] == []  # nothing is applied by asking


@pytest.mark.parametrize(
    "body",
    [
        {"role": "worker", "tag": "qwen3.5:9b", "reason": "x", "family": "gemma"},  # no family
        {"role": "worker", "tag": "qwen3.5:9b", "reason": "x", "test_id": 1},
        {"role": "worker", "tag": "qwen3.5:9b", "reason": "x", "actor": "me"},
        {"role": "boss", "tag": "qwen3.5:9b", "reason": "x"},
        {"role": "worker", "tag": "Evil Tag", "reason": "x"},
        {"role": "worker", "tag": "qwen3.5:9b", "reason": ""},
        {"role": "worker", "tag": "qwen3.5:9b", "reason": "x" * 301},
        {"role": "worker", "tag": "q" * 101, "reason": "x"},
    ],
)
def test_ask_body_is_strict(w: World, body: dict[str, Any]) -> None:
    assert w.client.post("/v1/models/changes", headers=HEADERS, json=body).status_code == 422
    assert w.calls["plan"] == [] and w.calls["ticket"] == []


@pytest.mark.parametrize(
    "message",
    [
        "Not on the approved list.",
        PULL_FIRST,
        "No passed test for this role and tag",
        "fails 1 regression cases",
        "Family conflict: worker and checker cannot both be 'gemma'",
    ],
)
def test_refused_ask_makes_no_ticket_and_is_audited(w: World, message: str) -> None:
    w.plan = Plan(ok=False, message=message)
    r = w.client.post(
        "/v1/models/changes",
        headers=HEADERS,
        json={"role": "worker", "tag": "qwen3.5:9b", "reason": "x"},
    )
    assert r.status_code == 409 and r.json() == {"detail": message}
    assert w.calls["ticket"] == []
    assert w.audits() == ["models.change.refused"] and w.session.commits == 1


def test_ask_with_ollama_away_is_503(w: World) -> None:
    w.plan = Plan(ok=False, message=OLLAMA_AWAY)
    body = {"role": "worker", "tag": "qwen3.5:9b", "reason": "x"}
    assert w.client.post("/v1/models/changes", headers=HEADERS, json=body).status_code == 503


def test_ask_without_an_approved_list_is_503(w: World) -> None:
    w.approved = None
    body = {"role": "worker", "tag": "qwen3.5:9b", "reason": "x"}
    assert w.client.post("/v1/models/changes", headers=HEADERS, json=body).status_code == 503
    assert w.calls["plan"] == []


def test_ask_rollback_stores_a_rollback_ticket(w: World) -> None:
    w.plan = Plan(ok=True, message="Roll worker back?", args=ROLL_ARGS, confirm_text="worker:x")
    r = w.client.post("/v1/models/changes/3/rollback", headers=HEADERS)
    assert r.status_code == 200 and r.json()["test"] is None
    assert w.calls["ticket"][0]["action"] == ROLLBACK_ACTION
    w.plan = Plan(ok=False, message="Only the latest change of a role can be rolled back")
    r = w.client.post("/v1/models/changes/2/rollback", headers=HEADERS)
    assert r.status_code == 409 and "latest" in r.json()["detail"]
    assert len(w.calls["ticket"]) == 1


# --- confirm ----------------------------------------------------------------------------------


def test_confirm_applies_once_through_the_typed_claim(w: World) -> None:
    r = w.confirm("worker:qwen3.5:9b")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "message": "worker is now qwen3.5:9b", "change_id": 8}
    ((token, session_id, kw),) = w.calls["run"]
    assert (token, session_id) == (TOKEN, f"web:{TAB}")
    assert kw["typed"] is True and list(kw["actions"]) == [CHANGE_ACTION]
    assert w.calls["load"] == [(11, f"web:{TAB}", CHANGE_ACTION)]
    assert w.session.commits == 1


@pytest.mark.parametrize(
    "typed",
    [
        "worker:qwen3.5:9B",
        " worker:qwen3.5:9b",
        "worker:qwen3.5:9b ",
        "worker:qwen3.5:9b\n",
        "Worker:qwen3.5:9b",
        "checker:qwen3.5:9b",
        "worker:qwen3.5:4b",
        "worker qwen3.5:9b",
        "worker：qwen3.5:9b",  # a full-width colon
        "qwen3.5:9b",
        "",
    ],
)
def test_mistyped_role_tag_is_400_and_the_ticket_stays_unused(w: World, typed: str) -> None:
    r = w.confirm(typed)
    assert (
        r.status_code == 400 and r.json()["detail"] == "Type worker:qwen3.5:9b exactly to confirm"
    )
    assert w.calls["run"] == []  # never claimed: the owner can retype within the 60 s
    assert w.audits() == ["models.change.mistyped"]


def test_confirm_without_a_ticket_is_refused(w: World) -> None:
    """No token, a malformed one, or someone else's: the switch never runs."""
    for body in ({"confirm": "worker:qwen3.5:9b"}, {"confirm": "worker:qwen3.5:9b", "token": "x"}):
        r = w.client.post("/v1/models/changes/11/confirm", headers=HEADERS, json=body)
        assert r.status_code == 422
    assert w.confirm("worker:qwen3.5:9b", token="c" * 32).status_code == 409
    assert w.calls["run"] == []


def test_confirm_of_another_tab_or_action_or_id_is_404(w: World) -> None:
    assert w.confirm("worker:qwen3.5:9b", pending=12).status_code == 404
    other = {**HEADERS, "X-TR-Session": "tabffffffffffffffff"}
    assert w.confirm("worker:qwen3.5:9b", headers=other).status_code == 404
    r = w.client.post(
        "/v1/models/rollbacks/11/confirm",
        headers=HEADERS,
        json={"confirm": "worker:qwen3.5:9b", "token": TOKEN},
    )
    assert r.status_code == 404  # a change ticket is not a rollback ticket
    assert w.calls["run"] == []


@pytest.mark.parametrize("claim", ["used", "expired", "cancelled", "wrong_session", "tampered"])
def test_replayed_or_expired_ticket_is_409(w: World, claim: str) -> None:
    w.claim = claim
    r = w.confirm("worker:qwen3.5:9b")
    assert r.status_code == 409 and r.json() == {"detail": claim}
    assert w.session.rollbacks == 1
    assert w.audits() == ["models.change.ticket"]


def test_confirm_with_ollama_away_never_claims(w: World) -> None:
    w.installed = None
    assert w.confirm("worker:qwen3.5:9b").status_code == 503
    assert w.calls["run"] == []


def test_confirm_with_malformed_stored_args_is_refused(w: World) -> None:
    assert w.pending is not None
    w.pending.args = {"role": "worker"}
    assert w.confirm("worker:qwen3.5:9b").status_code == 409
    assert w.calls["run"] == []


def test_refused_switch_uses_up_the_ticket(w: World) -> None:
    w.outcome = ChangeResult(ok=False, message=PULL_FIRST)
    r = w.confirm("worker:qwen3.5:9b")
    assert r.status_code == 409 and r.json() == {"detail": PULL_FIRST}
    assert w.session.commits == 1 and w.audits() == ["models.change.refused"]


def test_rollback_confirm_runs_only_the_rollback_action(w: World) -> None:
    w.pending = PendingAction(
        id=11, token=TOKEN, session_id=f"web:{TAB}", action=ROLLBACK_ACTION, args=ROLL_ARGS
    )
    r = w.client.post(
        "/v1/models/rollbacks/11/confirm",
        headers=HEADERS,
        json={"confirm": "worker:qwen3.5:4b", "token": TOKEN},
    )
    assert r.status_code == 200
    ((_, _, kw),) = w.calls["run"]
    assert kw["typed"] is True and list(kw["actions"]) == [ROLLBACK_ACTION]


# --- pull requests ----------------------------------------------------------------------------


def test_pull_request_refuses_unapproved_and_never_pulls(w: World) -> None:
    r = w.client.post(
        "/v1/models/requests", headers=AUTH, json={"tag": "random-model:latest", "role": "worker"}
    )
    assert r.status_code == 409 and r.json() == {"detail": "Not on the approved list."}
    assert w.audits() == ["models.request"] and w.ollama_reads == 0


def test_pull_request_body_is_strict(w: World) -> None:
    for body in (
        {"tag": "hf.co/x/y:q4", "role": "worker"},
        {"tag": "qwen3.5:9b", "role": "worker", "url": "http://evil"},
        {"tag": "qwen3.5:9b"},
    ):
        assert w.client.post("/v1/models/requests", headers=AUTH, json=body).status_code == 422


def test_models_gpu_route_returns_stats_or_null(settings: Any) -> None:
    from techradar.api.routes import models as models_route
    from techradar.models.gpu_stats import GpuStats

    app = create_app(settings)
    sample = GpuStats(
        name="RTX 4050",
        mem_total=6 * 2**30,
        mem_used=1 * 2**30,
        temp_c=49,
        util_pct=12,
    )
    app.dependency_overrides[models_route.get_gpu_stats] = lambda: sample
    resp = TestClient(app).get("/v1/models/gpu", headers=AUTH)
    assert resp.status_code == 200
    assert resp.json() == sample.model_dump()

    app.dependency_overrides[models_route.get_gpu_stats] = lambda: None
    resp_none = TestClient(app).get("/v1/models/gpu", headers=AUTH)
    assert resp_none.status_code == 200
    assert resp_none.json() is None
