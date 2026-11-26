"""`GET /v1/world/econ` (Phase 7 Task 7/9). SEC: SEC-20, SEC-27, SEC-54."""

from __future__ import annotations

from datetime import date

import pytest
from starlette.testclient import TestClient

from techradar.api.main import create_app
from techradar.api.routes import world as world_route
from techradar.world.econ import SERIES
from tests.api.conftest import AUTH, FakeDefer, use_fakes
from tests.api.readfakes import ScriptedSession

DATA = {
    "repo_rate": [(date(2026, 11, 1), 5.5), (date(2026, 10, 1), 5.5)],
    "cpi_inflation": [(date(2026, 11, 1), 4.6), (date(2026, 10, 1), 4.1)],
    "gold_10g": [(date(2026, 11, 1), 78450.0)],
}


@pytest.fixture
def client(settings, monkeypatch) -> TestClient:
    async def fake_read(session, series, limit=24):
        return DATA.get(series, [])[:limit]

    monkeypatch.setattr(world_route, "read_series", fake_read)
    app = create_app(settings)
    use_fakes(app, ScriptedSession(), FakeDefer())
    return TestClient(app)


def test_econ_lists_only_series_with_data_oldest_first_with_the_change_sentence(client) -> None:
    body = client.get("/v1/world/econ", headers=AUTH).json()
    assert [s["series"] for s in body] == ["repo_rate", "cpi_inflation", "gold_10g"]
    repo, cpi, gold = body
    assert repo["points"] == [["2026-10-01", 5.5], ["2026-11-01", 5.5]]
    assert repo["change"] == "Repo rate stayed at 5.5%."
    assert cpi["change"] == "CPI inflation rose from 4.1% to 4.6% (+0.5 points)."
    assert gold["change"] == "Gold (10 g) is ₹78,450."
    assert (repo["label"], repo["unit"]) == ("Repo rate", "%")


def test_each_series_says_where_it_came_from(client) -> None:
    kinds = {s["series"]: s["kind"] for s in client.get("/v1/world/econ", headers=AUTH).json()}
    assert kinds == {k: SERIES[k].kind for k in kinds}
    assert kinds["gold_10g"] == "manual"  # typed by the owner, not a verified fact


def test_econ_with_no_data_is_an_empty_list(settings, monkeypatch) -> None:
    async def none(session, series, limit=24):
        return []

    monkeypatch.setattr(world_route, "read_series", none)
    app = create_app(settings)
    use_fakes(app, ScriptedSession(), FakeDefer())
    assert TestClient(app).get("/v1/world/econ", headers=AUTH).json() == []
