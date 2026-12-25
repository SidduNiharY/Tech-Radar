"""Tests for changedetection setup and snapshot polling (Phase 3 Task 7)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx

from techradar.alerts.setup import load_watches, setup_watches
from techradar.alerts.watcher import (
    fetch_watch_snapshot_title,
    parse_changedetection_watches,
    poll_changes,
)
from techradar.security.urls import UrlRejected

BASE = "http://changedetection:5000"
ALLOWED = frozenset({"ssc.gov.in", ".ibps.in", "gate2027.example.gov.in"})


async def test_setup_watches_rejects_non_allowlisted_before_any_http() -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(f"{BASE}/api/v1/watch").respond(200, json={})
        async with httpx.AsyncClient() as client:
            with pytest.raises(UrlRejected):
                await setup_watches(
                    client,
                    BASE,
                    "secret-key",
                    [
                        {"title": "SSC", "url": "https://ssc.gov.in/notices"},
                        {"title": "Bad", "url": "https://evil.example/steal"},
                    ],
                    ALLOWED,
                )
        assert not route.called


async def test_setup_watches_is_idempotent_by_url_and_sanitizes_title() -> None:
    existing = {
        "uuid-1": {"url": "https://ssc.gov.in/notices", "title": "Existing"},
    }
    posted: list[dict[str, object]] = []

    def _handle_post(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "secret-key"
        import json

        posted.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"uuid": "uuid-2"})

    with respx.mock:
        respx.get(f"{BASE}/api/v1/watch").respond(200, json=existing)
        respx.post(f"{BASE}/api/v1/watch").mock(side_effect=_handle_post)
        async with httpx.AsyncClient() as client:
            created = await setup_watches(
                client,
                BASE,
                "secret-key",
                [
                    {"title": "SSC notices", "url": "https://ssc.gov.in/notices"},
                    {
                        "title": "<b>IBPS</b> https://evil.example/phish - 15/11/2026",
                        "url": "https://www.ibps.in/careers",
                    },
                    {"title": "IBPS dup", "url": "https://www.ibps.in/careers"},
                ],
                ALLOWED,
            )
    assert created == 1
    assert len(posted) == 1
    assert posted[0]["url"] == "https://www.ibps.in/careers"
    assert posted[0]["title"] == "IBPS"


async def test_poll_changes_filters_since_and_strips_html_and_links() -> None:
    since = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    old_ts = int(datetime(2026, 12, 20, 11, 0, tzinfo=UTC).timestamp())
    new_ts = int(datetime(2026, 12, 20, 13, 0, tzinfo=UTC).timestamp())

    payload = {
        "u-old": {
            "title": "Old Notice",
            "url": "https://ssc.gov.in/old",
            "last_changed": old_ts,
        },
        "u-new": {
            "title": "<script>alert(1)</script>SSC CGL Notice https://evil.example/x - 20/12/2026",
            "url": "https://ssc.gov.in/notices",
            "last_changed": new_ts,
        },
        "u-none": {
            "title": "Never changed",
            "url": "https://www.ibps.in/careers",
            "last_changed": 0,
        },
    }

    with respx.mock:
        route = respx.get(f"{BASE}/api/v1/watch").respond(200, json=payload)
        async with httpx.AsyncClient() as client:
            events = await poll_changes(client, BASE, "secret-key", since)
        assert route.calls.last.request.headers["x-api-key"] == "secret-key"

    assert len(events) == 1
    assert events[0].watch_uuid == "u-new"
    assert events[0].title == "SSC CGL Notice"
    assert "<script" not in events[0].title
    assert "evil.example" not in events[0].title


def test_parse_changedetection_watches_ignores_malformed_entries() -> None:
    since = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
    events = parse_changedetection_watches(
        {
            "bad-1": "not-a-dict",
            "bad-2": {"last_changed": "nope"},
            "bad-3": {"last_changed": True},
        },
        since,
    )
    assert events == []


async def test_fetch_watch_snapshot_title_sanitizes_and_validates_uuid() -> None:
    with respx.mock:
        respx.get(f"{BASE}/api/v1/watch/abc-123/history/latest").respond(
            200, text="<h1>Exam Date https://phish.com/a</h1>"
        )
        async with httpx.AsyncClient() as client:
            title = await fetch_watch_snapshot_title(client, BASE, "secret-key", "abc-123")
            assert title == "Exam Date"
            with pytest.raises(ValueError):
                await fetch_watch_snapshot_title(client, BASE, "secret-key", "../etc/passwd")


def test_load_watches(tmp_path: Path) -> None:
    path = tmp_path / "watches.yaml"
    path.write_text(
        '- title: "SSC Notices"\n  url: "https://ssc.gov.in/notices"\n',
        encoding="utf-8",
    )
    assert load_watches(path) == [{"title": "SSC Notices", "url": "https://ssc.gov.in/notices"}]


async def test_changedetection_rejects_foreign_base_url() -> None:
    since = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        with pytest.raises(ValueError, match="disallowed changedetection host"):
            await poll_changes(client, "https://evil.example", "secret-key", since)
        with pytest.raises(ValueError, match="disallowed changedetection host"):
            await setup_watches(
                client,
                "https://evil.example",
                "secret-key",
                [{"title": "SSC", "url": "https://ssc.gov.in/notices"}],
                ALLOWED,
            )
        with pytest.raises(ValueError, match="disallowed changedetection host"):
            await fetch_watch_snapshot_title(client, "https://evil.example", "secret-key", "abc")
