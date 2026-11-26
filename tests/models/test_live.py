"""The worker's live role router and its `model_changed` listener (Phase 10 Task 1).

Unit tests use a fake connection and fake sessions; `test_notify_triggers_reload` (marker
`db`) runs the real LISTEN/NOTIFY against Postgres and commits, so it needs
TR_DB_TESTS_MAY_WIPE=1 and cleans up after itself.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from techradar.db.models import AuditEvent, ModelChange, ModelRegistry, ModelTest
from techradar.llm.roles import Role, RoleConfigError, RoleModel, load_roles
from techradar.models.live import RoleRouter, listen, refresh_router

ROLES_YAML = Path("infra/models/roles.yaml")
SEED = load_roles(ROLES_YAML)


def _with(tag: str, family: str = "qwen") -> dict[Role, RoleModel]:
    roles = dict(SEED)
    roles[Role.WORKER] = roles[Role.WORKER].model_copy(update={"ollama_tag": tag, "family": family})
    return roles


class Registry:
    """A fake registry: `rows` is the stamp, `load` what load_roles_from_db returns."""

    def __init__(self) -> None:
        self.rows: tuple[tuple[str, str, str], ...] = ()
        self.result: dict[Role, RoleModel] | Exception = SEED
        self.loads = 0
        self.reads = 0
        self.fail = False

    async def stamp(self, _session: Any) -> Any:
        self.reads += 1
        if self.fail:
            raise ConnectionError("db away")
        return self.rows

    async def load(self, _session: Any, _fallback: Path) -> dict[Role, RoleModel]:
        self.loads += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _router(reg: Registry) -> RoleRouter:
    return RoleRouter(ROLES_YAML, loader=reg.load, stamp=reg.stamp)


@asynccontextmanager
async def _fake_session() -> AsyncIterator[None]:
    yield None


def _sessions() -> Any:
    return _fake_session


def test_router_starts_from_the_yaml_seed() -> None:
    router = _router(Registry())
    assert router.roles() == SEED
    router.roles()[Role.WORKER] = None  # type: ignore[assignment]
    assert router.roles() == SEED  # callers get a copy


async def test_refresh_reloads_only_when_rows_change() -> None:
    reg = Registry()
    router = _router(reg)
    assert await router.refresh(None)  # type: ignore[arg-type]  # first load
    assert not await router.refresh(None)  # type: ignore[arg-type]
    reg.rows = (("worker", "qwen3.5:9b", "qwen"),)
    reg.result = _with("qwen3.5:9b")
    assert await router.refresh(None)  # type: ignore[arg-type]
    assert router.roles()[Role.WORKER].ollama_tag == "qwen3.5:9b"
    assert reg.loads == 2


async def test_a_rejected_registry_keeps_the_last_good_roles() -> None:
    """A family clash (or any invalid row) in the registry is never applied."""
    reg = Registry()
    router = _router(reg)
    reg.rows = (("worker", "qwen3.5:9b", "qwen"),)
    reg.result = _with("qwen3.5:9b")
    await router.refresh(None)  # type: ignore[arg-type]
    reg.rows = (("worker", "gemma4:e4b-it-qat", "gemma"),)
    reg.result = RoleConfigError("family conflict")
    assert not await router.refresh(None)  # type: ignore[arg-type]
    assert router.roles()[Role.WORKER].ollama_tag == "qwen3.5:9b"
    reg.result = ValueError("bad row")
    assert not await router.refresh(None)  # type: ignore[arg-type]
    assert router.roles()[Role.WORKER].ollama_tag == "qwen3.5:9b"


async def test_database_away_keeps_the_roles() -> None:
    reg = Registry()
    reg.fail = True
    router = _router(reg)
    await refresh_router(router, _sessions())  # logs, never raises
    assert router.roles() == SEED


class FakeConn:
    """`LISTEN` is recorded; `notifies` hands out queued payloads, or times out."""

    def __init__(self, queue: asyncio.Queue[str]) -> None:
        self.queue = queue
        self.listened: list[str] = []

    async def execute(self, query: Any, *a: Any, **k: Any) -> None:
        self.listened.append(str(query))

    async def notifies(self, *, timeout: float | None = None, stop_after: int | None = None):  # noqa: ASYNC109 (psycopg API)
        try:
            payload = await asyncio.wait_for(self.queue.get(), timeout=timeout)
        except TimeoutError:
            return
        yield type("Notify", (), {"channel": "model_changed", "payload": payload})()

    async def __aenter__(self) -> FakeConn:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None


async def _until(cond: Any, seconds: float = 2.0) -> None:
    for _ in range(int(seconds / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out")


async def test_a_notification_rebuilds_the_router() -> None:
    reg = Registry()
    router = _router(reg)
    queue: asyncio.Queue[str] = asyncio.Queue()
    conn = FakeConn(queue)

    async def connect() -> FakeConn:
        return conn

    stop = asyncio.Event()
    task = asyncio.create_task(listen(router, connect, _sessions(), poll_s=60, stop=stop))
    try:
        await _until(lambda: reg.loads == 1)  # the catch-up read after LISTEN
        assert conn.listened == ["LISTEN model_changed"]
        reg.rows = (("worker", "qwen3.5:9b", "qwen"),)
        reg.result = _with("qwen3.5:9b")
        await queue.put("worker")
        await _until(lambda: router.roles()[Role.WORKER].ollama_tag == "qwen3.5:9b")
    finally:
        stop.set()
        await queue.put("x")
        await asyncio.wait_for(task, 2)


async def test_the_payload_is_only_a_hint() -> None:
    """A stray NOTIFY (any payload) with unchanged rows reloads nothing."""
    reg = Registry()
    router = _router(reg)
    queue: asyncio.Queue[str] = asyncio.Queue()

    async def connect() -> FakeConn:
        return FakeConn(queue)

    stop = asyncio.Event()
    task = asyncio.create_task(listen(router, connect, _sessions(), poll_s=60, stop=stop))
    try:
        await _until(lambda: reg.loads == 1)
        for payload in ("worker", "checker:evil-model", "'; DROP TABLE x; --", "x" * 8000):
            await queue.put(payload)
        await _until(lambda: reg.reads >= 5)
        assert reg.loads == 1 and router.roles() == SEED
    finally:
        stop.set()
        await queue.put("x")
        await asyncio.wait_for(task, 2)


async def test_no_listen_connection_falls_back_to_polling() -> None:
    reg = Registry()
    router = _router(reg)
    attempts = 0

    async def connect() -> FakeConn:
        nonlocal attempts
        attempts += 1
        raise ConnectionError("no LISTEN")

    stop = asyncio.Event()
    task = asyncio.create_task(listen(router, connect, _sessions(), poll_s=0.02, stop=stop))
    try:
        reg.rows = (("worker", "qwen3.5:9b", "qwen"),)
        reg.result = _with("qwen3.5:9b")
        await _until(lambda: router.roles()[Role.WORKER].ollama_tag == "qwen3.5:9b")
        await _until(lambda: attempts >= 2)  # LISTEN is retried too
    finally:
        stop.set()
        await asyncio.wait_for(task, 2)


# --- database: the plan's test ---------------------------------------------------------------


@pytest.fixture
async def worker_listener(db_settings: Any) -> AsyncIterator[RoleRouter]:
    """A real listener (as tr_app) with a long poll, so only a NOTIFY can reload it fast."""
    if os.environ.get("TR_DB_TESTS_MAY_WIPE") != "1":
        pytest.skip("set TR_DB_TESTS_MAY_WIPE=1 (make test-db does): this test commits")
    import psycopg

    from techradar.db.engine import make_engine
    from techradar.settings import read_secret

    engine = make_engine("app", db_settings)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def connect() -> Any:
        return await psycopg.AsyncConnection.connect(
            host=db_settings.db_host,
            port=db_settings.db_port,
            dbname=db_settings.db_name,
            user="tr_app",
            password=read_secret("tr_app_password", db_settings.secrets_dir),
            autocommit=True,
        )

    router = RoleRouter(ROLES_YAML)
    stop = asyncio.Event()
    task = asyncio.create_task(listen(router, connect, sessions, poll_s=60, stop=stop))
    await _until(lambda: router.reloads >= 1, seconds=10)  # LISTEN is up and caught up
    yield router
    stop.set()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    await engine.dispose()


@pytest.mark.db
async def test_notify_triggers_reload(session: AsyncSession, worker_listener: RoleRouter) -> None:
    from techradar.models.registry import set_role_model

    before = (await session.execute(select(ModelRegistry))).scalars().all()
    saved = [(r.role, r.ollama_tag, r.family) for r in before]
    await session.execute(delete(ModelRegistry))
    await session.commit()
    await asyncio.sleep(0.2)
    test = ModelTest(
        role="worker",
        tag="qwen3.5:9b",
        metrics={"regression_failed": 0, "regression_failed_ids": []},
        passed=True,
    )
    session.add(test)
    await session.flush()
    change_id: int | None = None
    try:
        r = await set_role_model(
            session,
            Role.WORKER,
            "qwen3.5:9b",
            "qwen",
            test_id=test.id,
            actor="test",
            reason="notify test",
            installed={"qwen3.5:9b"},
        )
        assert r.ok, r.message
        change_id = r.change_id
        await session.commit()  # NOTIFY is delivered on commit
        await _until(
            lambda: worker_listener.roles()[Role.WORKER].ollama_tag == "qwen3.5:9b", seconds=5
        )
    finally:
        await session.rollback()
        await session.execute(delete(ModelRegistry))
        for role, tag, family in saved:
            session.add(ModelRegistry(role=role, ollama_tag=tag, family=family))
        if change_id is not None:
            await session.execute(delete(ModelChange).where(ModelChange.id == change_id))
        await session.execute(delete(ModelTest).where(ModelTest.id == test.id))
        await session.execute(
            delete(AuditEvent).where(
                AuditEvent.action == "model.change", AuditEvent.actor == "test"
            )
        )
        await session.commit()
