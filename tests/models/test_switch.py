"""Model switch and rollback checks (Phase 10 Tasks 1 and 5). SEC-23, SEC-30, SEC-56.

No-database tests pin the refusals that happen before any query and the re-checks a
confirmed ticket runs before `set_role_model`. The `db` tests run the real checks.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import ModelChange, ModelTest
from techradar.llm.roles import Role
from techradar.models import switch
from techradar.models.approved import APPROVED_PATH, load_approved
from techradar.models.registry import PULL_FIRST, ChangeResult, current_model, set_role_model
from techradar.models.switch import (
    CHANGE_ACTION,
    OLLAMA_AWAY,
    ROLLBACK_ACTION,
    change_action,
    confirm_text,
    expected_text,
    model_actions,
    plan_change,
    plan_rollback,
    rollback_action,
)

APPROVED = load_approved(APPROVED_PATH)
INSTALLED = frozenset({"qwen3.5:4b", "qwen3.5:9b", "gemma4:e2b-it-qat", "gemma4:e4b-it-qat"})
ARGS: dict[str, Any] = {
    "role": "worker",
    "tag": "qwen3.5:9b",
    "family": "qwen",
    "test_id": 5,
    "reason": "better tags",
    "actor": "owner@tailnet.test",
}


def test_confirm_text_is_role_colon_tag() -> None:
    assert confirm_text(Role.WORKER, "qwen3.5:9b") == "worker:qwen3.5:9b"
    assert expected_text(CHANGE_ACTION, ARGS) == "worker:qwen3.5:9b"
    roll = {"change_id": 3, "role": "checker", "tag": "gemma4:e2b-it-qat", "actor": "o"}
    assert expected_text(ROLLBACK_ACTION, roll) == "checker:gemma4:e2b-it-qat"


@pytest.mark.parametrize(
    "args",
    [
        {},
        {**ARGS, "role": "boss"},
        {**ARGS, "tag": "Evil Tag"},
        {**ARGS, "extra": 1},
        {**ARGS, "test_id": 0},
        {k: v for k, v in ARGS.items() if k != "family"},
    ],
)
def test_expected_text_of_malformed_args_is_none(args: dict[str, Any]) -> None:
    assert expected_text(CHANGE_ACTION, args) is None


async def test_plan_refusals_before_any_query() -> None:
    """Not approved (or approved for another role), Ollama away, not installed."""
    cases = [
        (Role.WORKER, "random/model:latest", INSTALLED, "Not on the approved list."),
        (Role.WORKER, "bge-m3", INSTALLED | {"bge-m3"}, "Not on the approved list."),
        (Role.EMBED, "qwen3.5:9b", INSTALLED, "Not on the approved list."),
        (Role.WORKER, "qwen3.5:9b", None, OLLAMA_AWAY),
        (Role.WORKER, "qwen3.5:9b", frozenset({"qwen3.5:4b"}), PULL_FIRST),
        (Role.NIGHT, "gemma4:26b-a4b-it-qat", INSTALLED, PULL_FIRST),
    ]
    for role, tag, installed, message in cases:
        plan = await plan_change(
            None,  # type: ignore[arg-type]  # never touched
            role,
            tag,
            "t",
            actor="o",
            approved=APPROVED,
            installed=installed,
        )
        assert not plan.ok and plan.message == message and plan.args is None, (role, tag)


async def test_confirmed_change_rechecks_before_set_role_model(monkeypatch) -> None:
    """A ticket whose args no longer pass (list changed, family swapped, junk) never switches."""
    called: list[Any] = []

    async def fake_set(*a: Any, **kw: Any) -> ChangeResult:
        called.append((a, kw))
        return ChangeResult(ok=True, message="done", change_id=1)

    monkeypatch.setattr(switch, "set_role_model", fake_set)
    for args in (
        {**ARGS, "family": "gemma"},  # family must be the approved one
        {**ARGS, "tag": "qwen3.5:400b"},  # no longer (or never) approved
        {**ARGS, "role": "embed"},  # approved tag, wrong role
        {**ARGS, "extra": "x"},
        {"role": "worker"},
    ):
        r = await change_action(None, args, approved=APPROVED, installed=INSTALLED)  # type: ignore[arg-type]
        assert not r.ok, args
    assert called == []
    r = await change_action(None, ARGS, approved=APPROVED, installed=INSTALLED)  # type: ignore[arg-type]
    assert r.ok
    ((a, kw),) = called
    assert a[1:4] == (Role.WORKER, "qwen3.5:9b", "qwen")
    assert kw["installed"] == INSTALLED and kw["test_id"] == 5 and kw["actor"] == ARGS["actor"]


async def test_model_actions_report_the_full_result(monkeypatch) -> None:
    async def fake_set(*a: Any, **kw: Any) -> ChangeResult:
        return ChangeResult(ok=False, message=PULL_FIRST)

    monkeypatch.setattr(switch, "set_role_model", fake_set)
    outcome: list[ChangeResult] = []
    actions = model_actions(approved=APPROVED, installed=INSTALLED, outcome=outcome)
    assert set(actions) == {CHANGE_ACTION, ROLLBACK_ACTION}
    assert await actions[CHANGE_ACTION](None, ARGS) == PULL_FIRST  # type: ignore[arg-type]
    assert outcome == [ChangeResult(ok=False, message=PULL_FIRST)]


async def test_rollback_action_refuses_malformed_args() -> None:
    for args in ({}, {"change_id": 0, "role": "worker", "tag": "a:b", "actor": "o"}):
        r = await rollback_action(None, args, installed=INSTALLED)  # type: ignore[arg-type]
        assert not r.ok


# --- database ---------------------------------------------------------------------------------

db = pytest.mark.db
CLEAN_RUN = {"regression_failed": 0, "regression_failed_ids": []}


async def _clean(session: AsyncSession) -> None:
    await session.execute(text("DELETE FROM techradar.model_registry"))
    await session.execute(text("DELETE FROM techradar.model_changes"))
    await session.execute(text("DELETE FROM techradar.model_tests"))


async def _test(session: AsyncSession, role: Role, tag: str, **kw: Any) -> int:
    row = ModelTest(
        role=role.value,
        tag=tag,
        metrics=kw.get("metrics", CLEAN_RUN),
        passed=kw.get("passed", True),
    )
    session.add(row)
    await session.flush()
    return row.id


async def _plan(session: AsyncSession, role: Role, tag: str, installed=INSTALLED):
    return await plan_change(
        session, role, tag, "t", actor="o", approved=APPROVED, installed=installed
    )


@db
async def test_plan_needs_a_passed_test(session: AsyncSession) -> None:
    await _clean(session)
    assert (await _plan(session, Role.WORKER, "qwen3.5:9b")).message.startswith("No passed test")
    await _test(session, Role.WORKER, "qwen3.5:9b", passed=False)
    await _test(session, Role.CHECKER, "qwen3.5:9b")
    assert not (await _plan(session, Role.WORKER, "qwen3.5:9b")).ok
    test_id = await _test(session, Role.WORKER, "qwen3.5:9b")
    plan = await _plan(session, Role.WORKER, "qwen3.5:9b")
    assert plan.ok and plan.test_id == test_id and plan.confirm_text == "worker:qwen3.5:9b"
    assert plan.args is not None and plan.args["family"] == "qwen"


@db
async def test_plan_refuses_a_regression_failure(session: AsyncSession) -> None:
    await _clean(session)
    await _test(session, Role.WORKER, "qwen3.5:9b", metrics={"regression_failed": 2})
    assert (await _plan(session, Role.WORKER, "qwen3.5:9b")).message == "fails 2 regression cases"


@db
async def test_plan_refuses_a_family_clash(session: AsyncSession) -> None:
    await _clean(session)  # seed: checker is gemma
    await _test(session, Role.WORKER, "gemma4:e4b-it-qat")
    plan = await _plan(session, Role.WORKER, "gemma4:e4b-it-qat")
    assert not plan.ok and "Family conflict" in plan.message


@db
async def test_plan_rollback_only_the_latest(session: AsyncSession) -> None:
    await _clean(session)
    ids = []
    for tag in ("qwen3.5:9b", "qwen3.5:4b"):
        test_id = await _test(session, Role.WORKER, tag)
        r = await set_role_model(
            session,
            Role.WORKER,
            tag,
            "qwen",
            test_id=test_id,
            actor="o",
            reason="t",
            installed=INSTALLED,
        )
        assert r.change_id is not None
        ids.append(r.change_id)
    old = await plan_rollback(session, ids[0], actor="o", installed=INSTALLED)
    assert not old.ok and "latest" in old.message
    gone = await plan_rollback(session, ids[1], actor="o", installed=frozenset({"qwen3.5:4b"}))
    assert not gone.ok and gone.message == PULL_FIRST  # the tag it restores is not installed
    ok = await plan_rollback(session, ids[1], actor="o", installed=INSTALLED)
    assert ok.ok and ok.confirm_text == "worker:qwen3.5:9b"
    # A ticket whose tag is not the one this change replaced cannot roll it back.
    bad = {**(ok.args or {}), "tag": "qwen3.5:4b"}
    assert not (await rollback_action(session, bad, installed=INSTALLED)).ok
    assert (await rollback_action(session, ok.args or {}, installed=INSTALLED)).ok
    assert await current_model(session, Role.WORKER) == ("qwen3.5:9b", "qwen")
    change = await session.get(ModelChange, ids[1])
    assert change is not None and change.rolled_back
