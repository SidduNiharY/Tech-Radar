from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from techradar.intake.filetype import check_source
from techradar.world.factcheck import (
    SearxngClient,
    build_forward_parse_job,
)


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


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://evil.example",
        "http://user:pass@searxng:8080",
        "ftp://searxng:8080",
        "http://169.254.169.254",
    ],
)
def test_searxng_client_refuses_non_internal_hosts(bad_url: str) -> None:
    with pytest.raises(ValueError):
        SearxngClient(bad_url)


async def test_searxng_client_searches_and_sanitizes() -> None:
    payload = {
        "results": [
            {
                "title": "RBI Press\x00 Release\u202e",
                "url": "https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx",
                "content": "Repo rate unchanged at 5.5%.\n" + "x" * 400,
            },
            {
                "title": "JS link",
                "url": "javascript:alert(1)",
                "content": "Ignored bad scheme",
            },
            {
                "title": "Empty snippet",
                "url": "https://mospi.gov.in/cpi",
                "content": "   ",
            },
        ]
    }
    client = _FakeClient(_FakeResp(200, json.dumps(payload)))
    sx = SearxngClient("http://searxng:8080", client=client, timeout_s=4.0)
    results = await sx.search("repo rate India", max_results=5)
    assert len(results) == 1
    assert results[0].domain == "rbi.org.in"
    assert "\x00" not in results[0].title and "\u202e" not in results[0].title
    assert len(results[0].snippet) <= 300
    called_url, kwargs = client.calls[0]
    assert called_url.startswith("http://searxng:8080/search?")
    assert "format=json" in called_url
    assert kwargs["timeout"] == 4.0
    assert kwargs["follow_redirects"] is False


async def test_searxng_client_rejects_redirect_and_oversized() -> None:
    for resp in (_FakeResp(302, ""), _FakeResp(200, b"x" * 100)):
        sx = SearxngClient("http://127.0.0.1:8080", client=_FakeClient(resp), max_bytes=50)
        with pytest.raises(ValueError):
            await sx.search("test")


def test_build_forward_parse_job_writes_md_and_passes_source_check(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    text = "Breaking\x00 news:\u202e Repo rate is 5.5%."
    job = build_forward_parse_job(text, raw_dir=raw_dir)
    assert job.kind == "md"
    assert job.origin == "telegram"
    assert job.source_id == 0
    written = raw_dir / job.raw_name
    assert written.is_file()
    content = written.read_bytes()
    assert hashlib.sha256(content).hexdigest() + ".md" == job.raw_name
    assert b"\x00" not in content and b"Repo rate is 5.5%." in content

    step = check_source(job, frozenset())
    assert step.outcome == "ok"


def test_build_forward_parse_job_refuses_symlink_raw_dir(tmp_path: Path) -> None:
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link = tmp_path / "raw_link"
    link.symlink_to(real_dir)
    with pytest.raises(OSError):
        build_forward_parse_job("hello world", raw_dir=link)
