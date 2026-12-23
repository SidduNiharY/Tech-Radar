from __future__ import annotations

import json
from typing import Any

import pytest

from techradar.fetcher.wikipedia import (
    WIKIPEDIA_LICENSE,
    WikipediaFetchError,
    fetch_wikipedia_summary,
    wikipedia_summary_url,
    wikipedia_url,
)
from techradar.security.urls import UrlRejected


class _FakeResp:
    def __init__(self, status_code: int, body: bytes | str) -> None:
        self.status_code = status_code
        self.content = body if isinstance(body, bytes) else body.encode("utf-8")


class _FakeClient:
    def __init__(self, resp: _FakeResp) -> None:
        self.resp = resp
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def get(self, url: str, **kwargs: Any) -> _FakeResp:
        self.calls.append((url, kwargs))
        return self.resp


def test_wikipedia_url_quotes_title() -> None:
    assert (
        wikipedia_url("Reserve Bank of India")
        == "https://en.wikipedia.org/w/rest.php/v1/page/Reserve%20Bank%20of%20India/html"
    )


def test_wikipedia_summary_url_quotes_title() -> None:
    assert (
        wikipedia_summary_url("Monetary policy")
        == "https://en.wikipedia.org/api/rest_v1/page/summary/Monetary%20policy"
    )


async def test_fetch_wikipedia_summary_fails_closed_without_allowlist() -> None:
    client = _FakeClient(_FakeResp(200, "{}"))
    with pytest.raises(UrlRejected) as exc_info:
        await fetch_wikipedia_summary("Inflation", client, frozenset({"rbi.org.in"}))
    assert exc_info.value.reason == "not_allowlisted"
    assert client.calls == []


async def test_fetch_wikipedia_summary_returns_sanitized_summary() -> None:
    payload = {
        "title": "Inflation\u202e",
        "extract": "Inflation is a sustained\x00 increase in prices.",
        "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Inflation"}},
    }
    client = _FakeClient(_FakeResp(200, json.dumps(payload)))
    summary = await fetch_wikipedia_summary("Inflation", client, frozenset({"en.wikipedia.org"}))
    assert summary.title == "Inflation"
    assert "\x00" not in summary.extract
    assert summary.url == "https://en.wikipedia.org/wiki/Inflation"
    assert summary.license == WIKIPEDIA_LICENSE
    assert client.calls[0][1]["follow_redirects"] is False


async def test_fetch_wikipedia_summary_rejects_untrusted_content_url() -> None:
    payload = {
        "title": "Inflation",
        "extract": "Inflation overview.",
        "content_urls": {"desktop": {"page": "https://evil.example/phish"}},
    }
    client = _FakeClient(_FakeResp(200, json.dumps(payload)))
    summary = await fetch_wikipedia_summary("Inflation", client, frozenset({"en.wikipedia.org"}))
    assert summary.url == wikipedia_summary_url("Inflation")


@pytest.mark.parametrize(
    "resp",
    [
        _FakeResp(302, ""),
        _FakeResp(404, "not found"),
        _FakeResp(200, b"not json"),
        _FakeResp(200, json.dumps({"title": "Only title"})),
        _FakeResp(200, b"{" + b"a" * 300_000),
    ],
)
async def test_fetch_wikipedia_summary_rejects_bad_responses(resp: _FakeResp) -> None:
    client = _FakeClient(resp)
    with pytest.raises(WikipediaFetchError):
        await fetch_wikipedia_summary("Inflation", client, frozenset({"en.wikipedia.org"}))


async def test_fetch_wikipedia_summary_rejects_blank_topic() -> None:
    client = _FakeClient(_FakeResp(200, "{}"))
    with pytest.raises(ValueError, match="empty"):
        await fetch_wikipedia_summary("   ", client, frozenset({"en.wikipedia.org"}))
