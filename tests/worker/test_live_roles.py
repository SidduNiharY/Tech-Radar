"""The worker uses the live role router (Phase 10 Task 1): wiring, and jobs never blocked."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from techradar.llm.roles import load_roles
from techradar.worker import live_roles
from techradar.worker.app import app


def test_every_worker_job_runs_through_the_reload_middleware() -> None:
    middleware = app.worker_defaults.get("worker_middleware") or []
    assert [m.__name__ for m in middleware] == ["_role_reload"]


def test_jobs_read_the_live_router_not_the_yaml() -> None:
    source = Path("src/techradar/worker/tasks.py").read_text(encoding="utf-8")
    assert 'load_roles(Path("infra/models/roles.yaml")' not in source
    assert live_roles.live_roles() == load_roles(Path("infra/models/roles.yaml"))


async def test_listener_failure_never_fails_a_job(monkeypatch) -> None:
    async def broken() -> None:
        raise RuntimeError("no database")

    monkeypatch.setattr(live_roles, "ensure_listener", broken)
    ran: list[bool] = []

    async def job() -> Any:
        ran.append(True)
        return "done"

    assert await live_roles.role_reload_middleware(job, None, None) == "done"
    assert ran == [True]


async def test_listener_starts_once(monkeypatch) -> None:
    started: list[Any] = []

    async def fake_listen(*a: Any, **k: Any) -> None:
        started.append(a)
        import asyncio

        await asyncio.Event().wait()  # runs until cancelled

    async def no_refresh(*a: Any, **k: Any) -> None:
        return None

    monkeypatch.setattr(live_roles, "listen", fake_listen)
    monkeypatch.setattr(live_roles, "refresh_router", no_refresh)
    monkeypatch.setattr(live_roles, "_task", None)
    monkeypatch.setattr("techradar.db.engine.make_session_factory", lambda *a, **k: object())
    await live_roles.ensure_listener()
    await live_roles.ensure_listener()
    task = live_roles._task
    assert task is not None
    import asyncio

    await asyncio.sleep(0)
    assert len(started) == 1
    task.cancel()
