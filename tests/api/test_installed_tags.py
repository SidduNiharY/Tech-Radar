"""Installed Ollama tags from `/api/tags` (Phase 10 Task 2). SEC-23.

A tiny HTTP server on 127.0.0.1 plays Ollama, so the real fetch code runs: no proxy, a short
timeout, a size cap, no redirects. Anything odd means "unknown" (None), and callers refuse.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from techradar.api import resources
from techradar.api.resources import MAX_TAGS_BYTES, ollama_tags, parse_ollama_tags


class _Ollama(BaseHTTPRequestHandler):
    body: bytes = b"{}"
    status: int = 200
    headers_out: dict[str, str] = {}
    paths: list[str] = []

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        type(self).paths.append(self.path)
        self.send_response(self.status)
        for k, v in self.headers_out.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def ollama() -> Iterator[type[_Ollama]]:
    handler = type("H", (_Ollama,), {"paths": [], "headers_out": {}})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    handler.url = f"http://127.0.0.1:{server.server_address[1]}"  # type: ignore[attr-defined]
    yield handler
    server.shutdown()
    server.server_close()


def _set(h: type[_Ollama], body: object, status: int = 200) -> None:
    h.body = body if isinstance(body, bytes) else json.dumps(body).encode()
    h.status = status


# --- parsing --------------------------------------------------------------------------


def test_parse_keeps_valid_names_only() -> None:
    payload = {
        "models": [
            {"name": "qwen3.5:4b", "size": 1},
            {"name": "bge-m3:latest"},
            {"name": "Evil Tag"},
            {"name": "hf.co/someone/model:q4"},
            {"name": ""},
            {"name": 7},
            {"name": "x" * 300},
            "junk",
            None,
        ]
    }
    assert parse_ollama_tags(payload) == frozenset({"qwen3.5:4b", "bge-m3:latest", "bge-m3"})


@pytest.mark.parametrize(
    "payload", [None, [], "x", {"models": "x"}, {"nothing": []}, {"models": None}]
)
def test_parse_malformed_reply_is_unknown(payload: object) -> None:
    assert parse_ollama_tags(payload) is None


def test_parse_caps_the_number_of_entries() -> None:
    many = {"models": [{"name": f"m{i}:1b"} for i in range(5000)]}
    tags = parse_ollama_tags(many)
    assert tags is not None and len(tags) <= resources.MAX_TAGS


# --- the fetch ------------------------------------------------------------------------


async def test_reads_installed_tags(ollama) -> None:
    _set(ollama, {"models": [{"name": "qwen3.5:9b"}, {"name": "bge-m3:latest"}]})
    assert await ollama_tags(ollama.url) == frozenset({"qwen3.5:9b", "bge-m3:latest", "bge-m3"})
    assert ollama.paths == ["/api/tags"]


async def test_oversized_reply_is_unknown(ollama) -> None:
    pad = "x" * (MAX_TAGS_BYTES + 10)
    _set(ollama, json.dumps({"models": [{"name": "qwen3.5:9b"}], "pad": pad}).encode())
    assert await ollama_tags(ollama.url) is None


async def test_malformed_reply_is_unknown(ollama) -> None:
    for body in (b"not json", b"\xff\xfe\x00", b'{"models": ', b"[]", b'{"models": {}}'):
        _set(ollama, body)
        assert await ollama_tags(ollama.url) is None, body


async def test_error_status_is_unknown(ollama) -> None:
    _set(ollama, {"models": [{"name": "qwen3.5:9b"}]}, status=500)
    assert await ollama_tags(ollama.url) is None


async def test_redirect_is_not_followed(ollama) -> None:
    _set(ollama, b"", status=302)
    ollama.headers_out = {"Location": "http://127.0.0.1:9/api/tags"}
    assert await ollama_tags(ollama.url) is None
    assert ollama.paths == ["/api/tags"]


async def test_no_proxy_is_used(ollama, monkeypatch) -> None:
    """A proxy in the environment is ignored: Ollama is on the internal network."""
    for var in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    _set(ollama, {"models": [{"name": "qwen3.5:9b"}]})
    assert await ollama_tags(ollama.url) == frozenset({"qwen3.5:9b"})


async def test_unreachable_or_odd_url_is_unknown() -> None:
    assert await ollama_tags("http://127.0.0.1:9") is None
    for url in ("file:///etc/passwd", "https://ollama:11434", "ftp://x", ""):
        assert await ollama_tags(url) is None, url


def test_timeout_is_short() -> None:
    assert resources.OLLAMA_TIMEOUT_S <= 5
