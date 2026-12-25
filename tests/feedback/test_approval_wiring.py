"""Tests for foundation_page and comparison_card approval wiring (Phase 11, SEC-24)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from techradar.db.models import ImprovementLog, PreferenceRule, Revision
from techradar.feedback.approval import approve_proposal

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)


class FakeApprovalSession:
    def __init__(self, row: PreferenceRule) -> None:
        self.row = row
        self.added: list[Any] = []

    async def execute(self, _stmt: Any) -> Any:
        row = self.row

        class _Result:
            def scalar_one_or_none(self) -> PreferenceRule:
                return row

        return _Result()

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None


@pytest.mark.parametrize(
    ("kind", "subject", "expected_topic"),
    [
        ("focused_revision", "Operating Systems", "Operating Systems"),
        ("foundation_page", "Monetary Policy", "foundation:Monetary Policy"),
        ("comparison_card", "CRR vs SLR", "comparison:CRR vs SLR"),
    ],
)
async def test_approve_content_proposals_queue_safely(
    kind: str, subject: str, expected_topic: str
) -> None:
    row = PreferenceRule(
        id=1,
        mode=None,
        field=f"content_{kind}",
        value=subject,
        evidence={"proposal": {"kind": kind, "subject": subject}},
        status="proposed",
        proposed_at=NOW,
    )
    session = FakeApprovalSession(row)
    result = await approve_proposal(session, 1, NOW)  # type: ignore[arg-type]

    assert result == "approved"
    assert row.status == "active"
    assert row.approved_at == NOW

    revisions = [obj for obj in session.added if isinstance(obj, Revision)]
    logs = [obj for obj in session.added if isinstance(obj, ImprovementLog)]
    assert len(revisions) == 1
    assert revisions[0].topic == expected_topic
    assert revisions[0].due_date == (NOW + timedelta(days=1)).date()
    assert len(logs) == 1
    assert logs[0].kind == "content"
    assert logs[0].automatic is False
    assert logs[0].after == {"queued": True, "kind": kind, "subject": subject}


async def test_approve_content_proposal_sanitizes_untrusted_subject() -> None:
    row = PreferenceRule(
        id=2,
        mode=None,
        field="content_foundation_page",
        value="Repo https://evil.example/x <b>bad</b>",
        evidence={},
        status="proposed",
        proposed_at=NOW,
    )
    session = FakeApprovalSession(row)
    assert await approve_proposal(session, 2, NOW) == "approved"  # type: ignore[arg-type]
    [rev] = [obj for obj in session.added if isinstance(obj, Revision)]
    assert "://" not in rev.topic and "<" not in rev.topic and ">" not in rev.topic
    assert rev.topic.startswith("foundation:")


async def test_approve_content_proposal_refuses_already_active() -> None:
    row = PreferenceRule(
        id=3,
        mode=None,
        field="content_comparison_card",
        value="TCP vs UDP",
        evidence={},
        status="active",
        proposed_at=NOW,
    )
    session = FakeApprovalSession(row)
    assert await approve_proposal(session, 3, NOW) == "not_proposed"  # type: ignore[arg-type]
    assert session.added == []
