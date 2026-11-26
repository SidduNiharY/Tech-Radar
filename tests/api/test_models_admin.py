"""Models admin against the real database and real tickets (marker `db`). SEC-30, SEC-56.

The full two-step switch: ask, type `role:tag`, confirm once. Then every attack on it: no
ticket, a replayed, expired, cancelled or tampered ticket, another tab, the generic ticket
route, a mistyped text, a tag that is not installed or not tested, a family clash, and a
rollback of a change that is not the latest. Ollama is replaced by a fixed installed set.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from techradar.api import deps
from techradar.db.models import AuditEvent, ModelChange, ModelRegistry, ModelTest, PendingAction
from techradar.models.registry import PULL_FIRST
from techradar.settings import Settings
from tests.api.conftest import AUTH, NOW, OWNER, FakeDefer
from tests.api.dbutil import db_client, factory, may_wipe, run_db, wipe

pytestmark = pytest.mark.db

TAB = "tab0123456789abcdef"
OTHER_TAB = "tabffffffffffffffff"
HEADERS = {**AUTH, "X-TR-Session": TAB}
MODEL_TABLES = ("model_registry", "model_changes", "model_tests", "model_requests")
CLEAN_RUN = {"regression_failed": 0, "regression_failed_ids": []}
ALL = frozenset({"qwen3.5:4b", "qwen3.5:9b", "gemma4:e2b-it-qat", "gemma4:e4b-it-qat"})


def _wipe_models() -> None:
    async def go() -> None:
        async with factory("migrator")() as s:
            tables = ", ".join(f"techradar.{t}" for t in MODEL_TABLES)
            await s.execute(text(f"TRUNCATE {tables} RESTART IDENTITY"))
            await s.commit()

    asyncio.run(go())


class Installed:
    def __init__(self) -> None:
        self.tags: frozenset[str] | None = ALL

    async def __call__(self) -> frozenset[str] | None:
        return self.tags


@pytest.fixture
def installed() -> Installed:
    return Installed()


def _client(settings: Settings, installed: Installed, now: Any = NOW) -> TestClient:
    c = db_client(settings, FakeDefer(), now=now)
    c.app.dependency_overrides[deps.get_installed_tags] = installed  # type: ignore[attr-defined]
    return c


@pytest.fixture
def client(settings: Settings, installed: Installed) -> Iterator[TestClient]:
    may_wipe()
    wipe()
    _wipe_models()
    yield _client(settings, installed)
    wipe()
    _wipe_models()


def _tested(role: str, tag: str, metrics: dict[str, Any] | None = None) -> int:
    async def add(s: AsyncSession) -> int:
        row = ModelTest(role=role, tag=tag, metrics=metrics or CLEAN_RUN, passed=True)
        s.add(row)
        await s.flush()
        return row.id

    return run_db(add)


def _ask(client: TestClient, role: str, tag: str, headers=HEADERS) -> Any:
    return client.post(
        "/v1/models/changes", headers=headers, json={"role": role, "tag": tag, "reason": "test"}
    )


def _confirm(client: TestClient, pending: dict[str, Any], typed: str, headers=HEADERS) -> Any:
    return client.post(
        f"/v1/models/changes/{pending['pending_id']}/confirm",
        headers=headers,
        json={"confirm": typed, "token": pending["token"]},
    )


def _serving(role: str) -> str | None:
    async def get(s: AsyncSession) -> str | None:
        row = await s.get(ModelRegistry, role)
        return row.ollama_tag if row else None

    return run_db(get)


def _switch_worker_to_9b(client: TestClient) -> int:
    _tested("worker", "qwen3.5:9b")
    pending = _ask(client, "worker", "qwen3.5:9b").json()
    r = _confirm(client, pending, "worker:qwen3.5:9b")
    assert r.status_code == 200, r.json()
    return int(r.json()["change_id"])


# --- the happy path, once -------------------------------------------------------------------


def test_switch_applies_once_and_replay_is_refused(client: TestClient) -> None:
    _tested("worker", "qwen3.5:9b")
    r = _ask(client, "worker", "qwen3.5:9b")
    assert r.status_code == 200
    pending = r.json()
    assert pending["confirm_text"] == "worker:qwen3.5:9b"
    assert _serving("worker") is None  # asking changes nothing

    assert _confirm(client, pending, "worker:qwen3.5:9B").status_code == 400  # mistyped
    ok = _confirm(client, pending, "worker:qwen3.5:9b")  # the ticket was not used up
    assert ok.status_code == 200 and ok.json()["ok"] is True
    assert _serving("worker") == "qwen3.5:9b"

    replay = _confirm(client, pending, "worker:qwen3.5:9b")
    assert replay.status_code == 409 and replay.json() == {"detail": "used"}


def test_replayed_ticket_refused(client: TestClient) -> None:
    """The plan's test: a used ticket gives 409."""
    _switch_worker_to_9b(client)

    async def used(s: AsyncSession) -> dict[str, Any]:
        row = (await s.execute(select(PendingAction).order_by(PendingAction.id.desc()))).scalar()
        assert row is not None and row.used_at is not None
        return {"pending_id": row.id, "token": row.token}

    assert _confirm(client, run_db(used), "worker:qwen3.5:9b").status_code == 409


def test_admin_actions_audited(client: TestClient) -> None:
    change_id = _switch_worker_to_9b(client)

    async def actions(s: AsyncSession) -> list[tuple[str, str]]:
        rows = (await s.execute(select(AuditEvent).order_by(AuditEvent.id))).scalars().all()
        return [(a.actor, a.action) for a in rows if a.action.startswith("model")]

    seen = run_db(actions)
    assert (OWNER, "models.change.request") in seen
    assert (OWNER, "model.change") in seen  # written by set_role_model with the change id
    assert change_id > 0


# --- tickets ----------------------------------------------------------------------------------


def test_expired_ticket_refused(settings: Settings, client: TestClient, installed) -> None:
    _tested("worker", "qwen3.5:9b")
    pending = _ask(client, "worker", "qwen3.5:9b").json()
    late = _client(settings, installed, now=NOW + timedelta(seconds=61))
    r = _confirm(late, pending, "worker:qwen3.5:9b")
    assert r.status_code == 409 and r.json() == {"detail": "expired"}
    assert _serving("worker") is None


def test_other_tab_cannot_confirm(client: TestClient) -> None:
    _tested("worker", "qwen3.5:9b")
    pending = _ask(client, "worker", "qwen3.5:9b").json()
    other = {**HEADERS, "X-TR-Session": OTHER_TAB}
    assert _confirm(client, pending, "worker:qwen3.5:9b", headers=other).status_code == 404
    assert _serving("worker") is None


def test_new_ask_cancels_the_old_ticket(client: TestClient) -> None:
    _tested("worker", "qwen3.5:9b")
    _tested("vision", "qwen3.5:9b")
    first = _ask(client, "worker", "qwen3.5:9b").json()
    _ask(client, "vision", "qwen3.5:9b")
    r = _confirm(client, first, "worker:qwen3.5:9b")
    assert r.status_code == 409 and r.json() == {"detail": "cancelled"}


def test_switch_without_a_ticket(client: TestClient) -> None:
    _tested("worker", "qwen3.5:9b")
    pending = _ask(client, "worker", "qwen3.5:9b").json()
    forged = {**pending, "token": "0" * 32}
    assert _confirm(client, forged, "worker:qwen3.5:9b").status_code == 409
    nothing = {"pending_id": 999_999, "token": "0" * 32}
    assert _confirm(client, nothing, "worker:qwen3.5:9b").status_code == 404
    assert _serving("worker") is None


def test_generic_ticket_route_cannot_run_a_switch(client: TestClient) -> None:
    """/v1/tickets/confirm skips the typed text: it must refuse and leave the ticket unused."""
    _tested("worker", "qwen3.5:9b")
    pending = _ask(client, "worker", "qwen3.5:9b").json()
    r = client.post("/v1/tickets/confirm", headers=HEADERS, json={"token": pending["token"]})
    assert r.json() == {"result": "unknown", "message": None}
    assert _serving("worker") is None
    assert _confirm(client, pending, "worker:qwen3.5:9b").status_code == 200


def test_tampered_ticket_args_refused(client: TestClient) -> None:
    """Changing a stored ticket's tag breaks its hash: the claim fails, nothing switches."""
    _tested("worker", "qwen3.5:9b")
    _tested("worker", "qwen3.5:4b")
    pending = _ask(client, "worker", "qwen3.5:9b").json()

    async def tamper() -> None:
        async with factory("migrator")() as s:
            await s.execute(
                text(
                    "UPDATE techradar.pending_actions SET args = jsonb_set(args, '{tag}', "
                    "'\"qwen3.5:4b\"') WHERE id = :i"
                ),
                {"i": pending["pending_id"]},
            )
            await s.commit()

    asyncio.run(tamper())
    r = _confirm(client, pending, "worker:qwen3.5:4b")
    assert r.status_code == 409 and r.json() == {"detail": "tampered"}
    assert _serving("worker") is None


# --- the rules --------------------------------------------------------------------------------


def test_switch_requires_installed(client: TestClient, installed: Installed) -> None:
    _tested("worker", "qwen3.5:9b")
    installed.tags = frozenset({"qwen3.5:4b"})
    r = _ask(client, "worker", "qwen3.5:9b")
    assert r.status_code == 409 and r.json() == {"detail": PULL_FIRST}


def test_tag_removed_between_ask_and_confirm(client: TestClient, installed: Installed) -> None:
    _tested("worker", "qwen3.5:9b")
    pending = _ask(client, "worker", "qwen3.5:9b").json()
    installed.tags = frozenset({"qwen3.5:4b"})
    r = _confirm(client, pending, "worker:qwen3.5:9b")
    assert r.status_code == 409 and r.json() == {"detail": PULL_FIRST}
    assert _serving("worker") is None
    installed.tags = ALL
    assert _confirm(client, pending, "worker:qwen3.5:9b").json() == {"detail": "used"}


def test_ollama_away_refuses(client: TestClient, installed: Installed) -> None:
    _tested("worker", "qwen3.5:9b")
    installed.tags = None
    assert _ask(client, "worker", "qwen3.5:9b").status_code == 503


def test_untested_or_failing_tag_refused(client: TestClient) -> None:
    r = _ask(client, "worker", "qwen3.5:9b")
    assert r.status_code == 409 and "passed test" in r.json()["detail"]
    _tested("worker", "qwen3.5:9b", metrics={"regression_failed": 1})
    r = _ask(client, "worker", "qwen3.5:9b")
    assert r.status_code == 409 and r.json() == {"detail": "fails 1 regression cases"}


def test_unapproved_tag_refused(client: TestClient, installed: Installed) -> None:
    installed.tags = ALL | {"evil-model:latest", "evil-model"}
    _tested("worker", "evil-model")
    r = _ask(client, "worker", "evil-model")
    assert r.status_code == 409 and r.json() == {"detail": "Not on the approved list."}


def test_family_clash_refused(client: TestClient) -> None:
    _tested("worker", "gemma4:e4b-it-qat")  # the seed checker is gemma
    r = _ask(client, "worker", "gemma4:e4b-it-qat")
    assert r.status_code == 409 and "Family conflict" in r.json()["detail"]


# --- rollback ---------------------------------------------------------------------------------


def _rollback(client: TestClient, change_id: int, typed: str) -> Any:
    pending = client.post(f"/v1/models/changes/{change_id}/rollback", headers=HEADERS)
    if pending.status_code != 200:
        return pending
    p = pending.json()
    return client.post(
        f"/v1/models/rollbacks/{p['pending_id']}/confirm",
        headers=HEADERS,
        json={"confirm": typed, "token": p["token"]},
    )


def test_rollback_restores_previous(client: TestClient) -> None:
    change_id = _switch_worker_to_9b(client)
    assert _rollback(client, change_id, "worker:qwen3.5:9b").status_code == 400  # wrong text
    r = _rollback(client, change_id, "worker:qwen3.5:4b")
    assert r.status_code == 200 and _serving("worker") == "qwen3.5:4b"

    async def rolled(s: AsyncSession) -> bool:
        change = await s.get(ModelChange, change_id)
        return bool(change and change.rolled_back)

    assert run_db(rolled)


def test_rollback_of_a_change_that_is_not_the_latest(client: TestClient) -> None:
    first = _switch_worker_to_9b(client)
    _tested("worker", "qwen3.5:4b")
    pending = _ask(client, "worker", "qwen3.5:4b").json()
    assert _confirm(client, pending, "worker:qwen3.5:4b").status_code == 200
    r = client.post(f"/v1/models/changes/{first}/rollback", headers=HEADERS)
    assert r.status_code == 409 and "latest" in r.json()["detail"]
    assert _serving("worker") == "qwen3.5:4b"


def test_rollback_ticket_cannot_confirm_a_switch(client: TestClient) -> None:
    change_id = _switch_worker_to_9b(client)
    p = client.post(f"/v1/models/changes/{change_id}/rollback", headers=HEADERS).json()
    r = client.post(
        f"/v1/models/changes/{p['pending_id']}/confirm",
        headers=HEADERS,
        json={"confirm": "worker:qwen3.5:4b", "token": p["token"]},
    )
    assert r.status_code == 404 and _serving("worker") == "qwen3.5:9b"


# --- read-only routes and requests ------------------------------------------------------------


def test_registry_and_history_read_as_tr_ro(client: TestClient) -> None:
    change_id = _switch_worker_to_9b(client)
    reg = client.get("/v1/models/registry", headers=AUTH).json()
    assert {"role": "worker", "tag": "qwen3.5:9b", "family": "qwen"} in reg["roles"]
    assert "qwen3.5:9b" in reg["installed"]
    assert any(a["tag"] == "bge-m3" and not a["installed"] for a in reg["approved"])
    history = client.get("/v1/models/changes", headers=AUTH).json()
    assert history[0]["id"] == change_id and history[0]["actor"] == OWNER


def test_pull_request_is_only_queued(client: TestClient) -> None:
    r = client.post(
        "/v1/models/requests", headers=AUTH, json={"tag": "qwen3.5:9b", "role": "worker"}
    )
    assert r.status_code == 200 and r.json()["request_id"] > 0
    bad = client.post("/v1/models/requests", headers=AUTH, json={"tag": "bge-m3", "role": "worker"})
    assert bad.status_code == 409 and bad.json() == {"detail": "Not on the approved list."}
