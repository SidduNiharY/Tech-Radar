"""Phase 4 Task 5b GET routes against the real database (marker `db`, server only).

SEC: SEC-27, SEC-28, SEC-56, SEC-66. Run with `make test-db`.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from techradar.db.models import LibraryChapter, LibraryDoc, QuarantineItem
from techradar.settings import Settings
from tests.api.conftest import AUTH
from tests.api.dbread import read_client_for
from tests.api.dbutil import run_db

pytestmark = pytest.mark.db

TABLES = ("library_chapters", "library_parts", "book_evals", "library_docs", "quarantine_items")


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    yield from read_client_for(settings, TABLES)


def _doc(n: int, **kw: object) -> LibraryDoc:
    return LibraryDoc(
        sha256=f"{n:064x}",
        title=f"Book {n}",
        kind="pdf",
        origin="library",
        original_path="/data/library/x.pdf",
        size_bytes=10,
        status=kw.get("status", "ready"),
        trust=kw.get("trust", "open"),
        flagged=kw.get("flagged", False),
    )


def test_docs_count_chapters_and_show_the_flag(client: TestClient) -> None:
    async def seed(session: AsyncSession) -> None:
        a, b = _doc(1), _doc(2, status="ready", flagged=True)
        session.add_all([a, b])
        await session.flush()
        for i in (1, 2, 3):
            session.add(
                LibraryChapter(
                    doc_id=a.id,
                    ordinal=i,
                    title=f"Ch {i}",
                    page_start=i,
                    page_end=i + 5,
                    text_path="/t",
                    summary_path="/s" if i == 1 else None,
                    read_at=datetime(2026, 11, 1, tzinfo=UTC) if i == 2 else None,
                )
            )

    run_db(seed)
    docs = {d["title"]: d for d in client.get("/v1/library/docs", headers=AUTH).json()}
    assert docs["Book 1"]["n_chapters"] == 3 and docs["Book 2"]["n_chapters"] == 0
    assert docs["Book 2"]["flagged"] is True and docs["Book 1"]["flagged"] is False
    doc_id = docs["Book 1"]["id"]
    chapters = client.get(f"/v1/library/docs/{doc_id}/chapters", headers=AUTH).json()
    assert [(c["ordinal"], c["pages"], c["read"], c["has_summary"]) for c in chapters] == [
        (1, "1-6", False, True),
        (2, "2-7", True, False),
        (3, "3-8", False, False),
    ]
    assert client.get("/v1/library/docs/999/chapters", headers=AUTH).status_code == 404


def test_quarantine_lists_only_held_items(client: TestClient) -> None:
    async def seed(session: AsyncSession) -> None:
        now = datetime(2026, 11, 22, tzinfo=UTC)
        session.add_all(
            [
                QuarantineItem(
                    job_id="a" * 32, path="/q/held.pdf", origin="telegram", reasons=["macro"]
                ),
                QuarantineItem(
                    job_id="b" * 32,
                    path="/q/released.pdf",
                    origin="telegram",
                    reasons=[],
                    released_at=now,
                ),
                QuarantineItem(
                    job_id="c" * 32,
                    path="/q/deleted.pdf",
                    origin="telegram",
                    reasons=[],
                    deleted_at=now,
                ),
            ]
        )

    run_db(seed)
    body = client.get("/v1/quarantine", headers=AUTH).json()
    assert [(q["name"], q["reasons"]) for q in body] == [("held.pdf", ["macro"])]


def test_security_routes_need_no_database_rows(client: TestClient) -> None:
    assert client.get("/v1/security/alerts", headers=AUTH).status_code == 200
    assert client.get("/v1/security/heartbeat", headers=AUTH).status_code == 200
