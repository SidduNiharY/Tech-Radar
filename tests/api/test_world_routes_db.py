"""`GET /v1/world/econ` against the real database (marker `db`, server only)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from techradar.settings import Settings
from techradar.world.econ import record_manual, store_points
from tests.api.conftest import AUTH
from tests.api.dbread import read_client_for
from tests.api.dbutil import run_db

pytestmark = pytest.mark.db


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    yield from read_client_for(settings, ("econ_series",))


def test_econ_reads_points_and_prefers_a_typed_value_for_the_same_month(
    client: TestClient,
) -> None:
    async def seed(session: AsyncSession) -> None:
        await store_points(
            session,
            "cpi_inflation",
            [(date(2026, 10, 1), 4.1), (date(2026, 11, 1), 4.0)],
            source_kind="official_fact",
        )
        await record_manual(session, "gold_10g", date(2026, 11, 1), 78450.0)

    run_db(seed)
    body = {s["series"]: s for s in client.get("/v1/world/econ", headers=AUTH).json()}
    assert set(body) == {"cpi_inflation", "gold_10g"}
    assert body["cpi_inflation"]["points"] == [["2026-10-01", 4.1], ["2026-11-01", 4.0]]
    assert body["cpi_inflation"]["kind"] == "official_fact"
    assert body["gold_10g"]["change"] == "Gold (10 g) is ₹78,450."


def test_no_rows_is_an_empty_list(client: TestClient) -> None:
    assert client.get("/v1/world/econ", headers=AUTH).json() == []
