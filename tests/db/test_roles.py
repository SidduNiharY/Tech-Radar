"""Integration tests for database role privileges and constraints."""

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from techradar.db.engine import make_engine
from techradar.settings import Settings

pytestmark = pytest.mark.db


@pytest.fixture
def db_settings() -> Settings:
    return Settings(
        telegram_owner_chat_id=1,
        db_host="127.0.0.1",
        db_port=55432,
        db_name="techradar",
        secrets_dir=Path("secrets"),
    )


@pytest.fixture
async def app_conn(db_settings: Settings):
    engine = make_engine("app", db_settings)
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        yield conn
    await engine.dispose()


@pytest.fixture
async def ro_conn(db_settings: Settings):
    engine = make_engine("ro", db_settings)
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        yield conn
    await engine.dispose()


@pytest.fixture
async def bot_conn(db_settings: Settings):
    engine = make_engine("bot", db_settings)
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        yield conn
    await engine.dispose()


@pytest.fixture
async def bot_tx(db_settings: Settings):
    """Transactional tr_bot connection rolled back on exit so test rows never leak."""
    engine = make_engine("bot", db_settings)
    async with engine.connect() as conn:
        trans = await conn.begin()
        try:
            yield conn
        finally:
            await trans.rollback()
    await engine.dispose()


async def test_app_can_insert_audit_event(app_conn):
    await app_conn.execute(
        text("INSERT INTO audit_log(actor, action, detail) VALUES ('test','ping','{}')")
    )


async def test_ro_cannot_insert(ro_conn):
    with pytest.raises(DBAPIError, match="permission denied"):
        await ro_conn.execute(
            text("INSERT INTO audit_log(actor, action, detail) VALUES ('t','x','{}')")
        )


async def test_app_cannot_create_table(app_conn):
    with pytest.raises(DBAPIError, match="permission denied"):
        await app_conn.execute(text("CREATE TABLE evil(id int)"))


async def test_app_cannot_drop_table(app_conn):
    with pytest.raises(DBAPIError, match="must be owner"):
        await app_conn.execute(text("DROP TABLE audit_log"))


async def test_vector_extension_installed(ro_conn):
    result = await ro_conn.execute(text("SELECT 1 FROM pg_extension WHERE extname='vector'"))
    assert result.scalar() == 1


async def test_bot_can_write_allowed_tables_and_defer_procrastinate_job(bot_tx):
    res = await bot_tx.execute(
        text("INSERT INTO action_log(kind, target) VALUES ('open', 'test:tr_bot') RETURNING id")
    )
    assert res.scalar_one() > 0

    job_res = await bot_tx.execute(
        text(
            "SELECT unnest(procrastinate_defer_jobs_v1("
            "ARRAY[ROW('io', 'test_tr_bot_noop', 0, NULL, NULL, '{}'::jsonb, NULL)"
            "::procrastinate_job_to_defer_v1]))"
        )
    )
    assert job_res.scalar_one() > 0


async def test_bot_cannot_access_jarvis_turns_or_admin_tables(bot_conn):
    for stmt in (
        "SELECT count(*) FROM techradar.jarvis_turns",
        "SELECT count(*) FROM techradar.jarvis_writes",
        "SELECT count(*) FROM techradar.audit_log",
        "SELECT count(*) FROM techradar.user_settings",
        "SELECT count(*) FROM techradar.sources",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            await bot_conn.execute(text(stmt))


async def test_bot_has_no_excess_dml_or_ddl(bot_conn):
    with pytest.raises(DBAPIError, match="permission denied"):
        await bot_conn.execute(text("DELETE FROM techradar.outbox WHERE id = -1"))
    with pytest.raises(DBAPIError, match="permission denied"):
        await bot_conn.execute(text("UPDATE techradar.action_log SET target = 'x' WHERE id = -1"))
    with pytest.raises(DBAPIError, match="permission denied"):
        await bot_conn.execute(text("CREATE TABLE techradar.bot_evil(id int)"))
    with pytest.raises(DBAPIError, match="must be owner"):
        await bot_conn.execute(text("DROP TABLE techradar.outbox"))
