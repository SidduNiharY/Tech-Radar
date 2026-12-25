"""Unit security tests for `techradar.ops.ollama_guard` (Phase 9, SEC-51)."""

from __future__ import annotations

import email.message
import io
import json
from types import SimpleNamespace
from typing import Any

import pytest

from techradar.ops.ollama_guard import (
    OllamaGuardConfig,
    OllamaGuardHandler,
    host_allowed,
    parse_allowed_hosts,
    validate_request_path,
    validate_upstream_url,
)


class _MemorySocket:
    """In-memory socket shim for exercising BaseHTTPRequestHandler without OS TCP sockets."""

    def __init__(self, raw_request: bytes) -> None:
        self._in = io.BytesIO(raw_request)
        self._out = io.BytesIO()

    def makefile(self, mode: str, *_args: Any, **_kwargs: Any) -> io.BytesIO:
        if "r" in mode:
            return self._in
        return self._out

    def sendall(self, data: bytes) -> None:
        self._out.write(data)

    def raw_response(self) -> bytes:
        return self._out.getvalue()


class _FakeUpstreamResponse:
    def __init__(
        self,
        status: int,
        reason: str,
        headers: list[tuple[str, str]],
        chunks: list[bytes],
    ) -> None:
        self.status = status
        self.reason = reason
        self._headers_list = headers
        self.headers = email.message.Message()
        for k, v in headers:
            self.headers[k] = v
        self._chunks = list(chunks)

    def getheaders(self) -> list[tuple[str, str]]:
        return list(self._headers_list)

    def read(self, _amt: int = -1) -> bytes:
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


class _RecordingUpstream:
    def __init__(
        self,
        recorded: list[dict[str, Any]],
        *,
        fail: bool = False,
    ) -> None:
        self._recorded = recorded
        self._fail = fail
        self._last_path = ""
        self.closed = False

    def __call__(self, host: str, port: int, timeout: float) -> _RecordingUpstream:
        self._host = host
        self._port = port
        self._timeout = timeout
        return self

    def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> None:
        if self._fail:
            raise ConnectionRefusedError("ollama down")
        self._last_path = path
        self._recorded.append(
            {
                "target": (self._host, self._port),
                "timeout": self._timeout,
                "method": method,
                "path": path,
                "headers": dict(headers or {}),
                "body": body,
            }
        )

    def getresponse(self) -> _FakeUpstreamResponse:
        if self._last_path == "/api/tags":
            payload = json.dumps({"models": [{"name": "qwen3.5:4b"}]}).encode("utf-8")
            return _FakeUpstreamResponse(
                200,
                "OK",
                [
                    ("Content-Type", "application/json"),
                    ("Content-Length", str(len(payload))),
                    ("Transfer-Encoding", "chunked"),  # hop-by-hop: must be stripped
                ],
                [payload],
            )
        if self._last_path == "/api/generate":
            return _FakeUpstreamResponse(
                200,
                "OK",
                [("Content-Type", "application/x-ndjson")],
                [
                    b'{"response":"hello ","done":false}\n',
                    b'{"response":"world","done":true}\n',
                ],
            )
        return _FakeUpstreamResponse(404, "Not Found", [("Content-Length", "0")], [])

    def close(self) -> None:
        self.closed = True


def _dispatch(
    raw_request: bytes,
    *,
    config: OllamaGuardConfig | None = None,
    recorded: list[dict[str, Any]] | None = None,
    fail_upstream: bool = False,
) -> tuple[int, dict[str, str], bytes]:
    cfg = config or OllamaGuardConfig(
        bind_host="127.0.0.1",
        bind_port=11435,
        upstream_url="http://ollama:11434",
        allowed_hosts=frozenset({"127.0.0.1:11435"}),
        max_body_bytes=1024,
    )
    recs = recorded if recorded is not None else []
    upstream = _RecordingUpstream(recs, fail=fail_upstream)
    sock = _MemorySocket(raw_request)
    server_stub = SimpleNamespace(config=cfg, upstream_factory=upstream)
    OllamaGuardHandler(sock, ("127.0.0.1", 54321), server_stub)  # type: ignore[arg-type]

    raw = sock.raw_response()
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").splitlines()
    code = int(lines[0].split()[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        k, _, v = line.partition(":")
        headers[k.strip().lower()] = v.strip()
    return code, headers, body


def test_validation_helpers_enforce_sec51_and_sec05() -> None:
    allowed = parse_allowed_hosts(["127.0.0.1:11435"])
    assert host_allowed("127.0.0.1:11435", allowed)
    assert not host_allowed("evil.example", allowed)
    assert not host_allowed("localhost:11435", allowed)
    assert not host_allowed(None, allowed)

    for bad in ("*", "*.local", "a,b", "bad host", "a/b"):
        with pytest.raises(ValueError):
            parse_allowed_hosts([bad])

    assert validate_upstream_url("http://ollama:11434") == ("ollama", 11434)
    for bad_up in (
        "https://ollama:11434",
        "http://evil.example:11434",
        "http://169.254.169.254:11434",
        "http://user:pass@ollama:11434",
        "http://ollama:11434/api",
        "http://ollama",
    ):
        with pytest.raises(ValueError):
            validate_upstream_url(bad_up)

    assert validate_request_path("/api/tags")
    assert not validate_request_path("//evil.example/api")
    assert not validate_request_path("http://evil.example/api")
    assert not validate_request_path("/api/\r\nInjected: 1")


def test_config_from_env_matches_compose_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TR_OLLAMA_UPSTREAM", "http://ollama:11434")
    monkeypatch.setenv("TR_OLLAMA_GUARD_PORT", "11435")
    monkeypatch.setenv("TR_ALLOWED_HOST", "127.0.0.1:11435")
    monkeypatch.delenv("TR_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("TR_OLLAMA_GUARD_HOST", raising=False)

    cfg = OllamaGuardConfig.from_env()
    assert cfg.bind_host == "127.0.0.1"
    assert cfg.bind_port == 11435
    assert cfg.upstream_url == "http://ollama:11434"
    assert cfg.allowed_hosts == frozenset({"127.0.0.1:11435"})


def test_allowed_host_proxies_get_and_post_and_strips_dangerous_headers() -> None:
    recorded: list[dict[str, Any]] = []
    req_get = (
        b"GET /api/tags HTTP/1.1\r\n"
        b"Host: 127.0.0.1:11435\r\n"
        b"Origin: https://evil.example\r\n"
        b"X-Forwarded-For: 1.2.3.4\r\n"
        b"Accept: application/json\r\n"
        b"Connection: close\r\n\r\n"
    )
    code, headers, body = _dispatch(req_get, recorded=recorded)
    assert code == 200
    assert json.loads(body) == {"models": [{"name": "qwen3.5:4b"}]}
    assert "transfer-encoding" not in headers
    assert len(recorded) == 1
    assert recorded[0]["target"] == ("ollama", 11434)
    assert recorded[0]["headers"]["Host"] == "ollama:11434"
    assert "Origin" not in recorded[0]["headers"]
    assert "X-Forwarded-For" not in recorded[0]["headers"]

    # POST forwarding with JSON body and multi-chunk NDJSON streaming response
    payload = json.dumps({"model": "qwen3.5:4b", "prompt": "hi"}).encode("utf-8")
    req_post = (
        f"POST /api/generate HTTP/1.1\r\n"
        f"Host: 127.0.0.1:11435\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("latin-1") + payload
    code, _, body = _dispatch(req_post, recorded=recorded)
    assert code == 200
    assert b'"response":"hello "' in body and b'"done":true' in body
    assert recorded[1]["body"] == payload


def test_foreign_missing_and_duplicate_host_return_400_without_hitting_upstream() -> None:
    recorded: list[dict[str, Any]] = []

    # Foreign Host on /api/tags -> 400
    code, _, body = _dispatch(
        b"GET /api/tags HTTP/1.1\r\nHost: evil.example\r\nConnection: close\r\n\r\n",
        recorded=recorded,
    )
    assert code == 400 and json.loads(body) == {"detail": "Invalid Host header"}

    # Foreign Host on /healthz -> 400
    code, _, _ = _dispatch(
        b"GET /healthz HTTP/1.1\r\nHost: attacker.local:11435\r\nConnection: close\r\n\r\n",
        recorded=recorded,
    )
    assert code == 400

    # Missing Host -> 400
    code, _, _ = _dispatch(
        b"GET /api/tags HTTP/1.1\r\nConnection: close\r\n\r\n",
        recorded=recorded,
    )
    assert code == 400

    # Duplicate Host headers (smuggling defence) -> 400
    dup = (
        b"GET /api/tags HTTP/1.1\r\n"
        b"Host: 127.0.0.1:11435\r\n"
        b"Host: evil.example\r\n"
        b"Connection: close\r\n\r\n"
    )
    code, _, _ = _dispatch(dup, recorded=recorded)
    assert code == 400

    # Upstream must NEVER have been contacted!
    assert recorded == []


def test_healthz_method_path_transfer_encoding_and_body_limits() -> None:
    recorded: list[dict[str, Any]] = []

    # Valid /healthz -> 200 without touching upstream
    code, _, body = _dispatch(
        b"GET /healthz HTTP/1.1\r\nHost: 127.0.0.1:11435\r\nConnection: close\r\n\r\n",
        recorded=recorded,
    )
    assert code == 200 and json.loads(body) == {"ok": True}

    # Disallowed method -> 405
    code, _, _ = _dispatch(
        b"TRACE /api/tags HTTP/1.1\r\nHost: 127.0.0.1:11435\r\nConnection: close\r\n\r\n",
        recorded=recorded,
    )
    assert code == 405

    # Scheme-relative path -> 400
    code, _, _ = _dispatch(
        b"GET //evil.example/x HTTP/1.1\r\nHost: 127.0.0.1:11435\r\nConnection: close\r\n\r\n",
        recorded=recorded,
    )
    assert code == 400

    # Transfer-Encoding rejected (request-smuggling defence) -> 400
    code, _, _ = _dispatch(
        b"POST /api/generate HTTP/1.1\r\n"
        b"Host: 127.0.0.1:11435\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"Connection: close\r\n\r\n",
        recorded=recorded,
    )
    assert code == 400

    # Non-digit Content-Length -> 400
    code, _, _ = _dispatch(
        b"POST /api/generate HTTP/1.1\r\n"
        b"Host: 127.0.0.1:11435\r\n"
        b"Content-Length: nope\r\n"
        b"Connection: close\r\n\r\n",
        recorded=recorded,
    )
    assert code == 400

    # Duplicate Content-Length (CL-CL smuggling defence) -> 400
    code, _, _ = _dispatch(
        b"POST /api/generate HTTP/1.1\r\n"
        b"Host: 127.0.0.1:11435\r\n"
        b"Content-Length: 2\r\n"
        b"Content-Length: 2\r\n"
        b"Connection: close\r\n\r\n{}",
        recorded=recorded,
    )
    assert code == 400

    # Oversized body (> max_body_bytes=1024) -> 413
    code, _, _ = _dispatch(
        b"POST /api/generate HTTP/1.1\r\n"
        b"Host: 127.0.0.1:11435\r\n"
        b"Content-Length: 2048\r\n"
        b"Connection: close\r\n\r\n",
        recorded=recorded,
    )
    assert code == 413
    assert recorded == []


def test_upstream_unreachable_returns_502() -> None:
    code, _, body = _dispatch(
        b"GET /api/tags HTTP/1.1\r\nHost: 127.0.0.1:11435\r\nConnection: close\r\n\r\n",
        fail_upstream=True,
    )
    assert code == 502
    assert json.loads(body) == {"detail": "Upstream unavailable"}
