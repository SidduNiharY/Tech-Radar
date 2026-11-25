"""Helpers for the `db` tests of the read-only routes (server only, `make test-db`).

Same rules as `dbutil`: the dev Postgres on 127.0.0.1:55432, TR_DB_TESTS_MAY_WIPE=1, and the
tables a test touches are emptied before and after it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

from sqlalchemy import text
from starlette.testclient import TestClient

from techradar.settings import Settings
from tests.api.conftest import FakeDefer
from tests.api.dbutil import db_client, factory, may_wipe


def wipe_tables(*tables: str) -> None:
    async def go() -> None:
        async with factory("migrator")() as session:
            names = ", ".join(f"techradar.{t}" for t in tables)
            await session.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
            await session.commit()

    asyncio.run(go())


def read_client_for(settings: Settings, tables: tuple[str, ...]) -> Iterator[TestClient]:
    """For a `client` fixture: wipe `tables`, yield the real app on real sessions, wipe again."""
    may_wipe()
    wipe_tables(*tables)
    yield db_client(settings, FakeDefer())
    wipe_tables(*tables)
