"""Model download requests (Phase 10 Task 2). SEC-23, D10, D29.

The app only queues: an approved tag becomes one `pending` row; anything else is refused
before the database is touched.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import ModelRequest
from techradar.llm.roles import Role
from techradar.models.approved import APPROVED_PATH, load_approved
from techradar.models.requests import (
    NOT_APPROVED,
    mark_request,
    pending_requests,
    request_model,
)

APPROVED = load_approved(APPROVED_PATH)


async def test_unapproved_refused_before_any_query() -> None:
    for tag, role in (("random/model:latest", Role.WORKER), ("bge-m3", Role.WORKER)):
        r = await request_model(None, tag, role, APPROVED)  # type: ignore[arg-type]
        assert not r.ok and r.message == NOT_APPROVED == "Not on the approved list."


async def test_mark_only_pulled_or_rejected() -> None:
    with pytest.raises(ValueError):
        await mark_request(None, 1, "pending")  # type: ignore[arg-type]


db = pytest.mark.db


@db
async def test_approved_request_is_queued_once(session: AsyncSession) -> None:
    await session.execute(text("DELETE FROM techradar.model_requests"))
    first = await request_model(session, "qwen3.5:9b", Role.WORKER, APPROVED)
    again = await request_model(session, "qwen3.5:9b", Role.NIGHT, APPROVED)
    assert first.ok and again.ok and first.request_id == again.request_id
    assert await pending_requests(session) == [(first.request_id, "qwen3.5:9b")]
    assert first.request_id is not None
    assert await mark_request(session, first.request_id, "pulled")
    assert not await mark_request(session, first.request_id, "rejected")  # closed once
    row = await session.get(ModelRequest, first.request_id)
    assert row is not None and row.status == "pulled"
    assert await pending_requests(session) == []
