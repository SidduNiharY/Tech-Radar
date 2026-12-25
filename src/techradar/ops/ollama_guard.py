"""Hardened loopback HTTP reverse proxy for Ollama enforcing SEC-51 Host allowlisting.

Built with Python stdlib only so the minimal `ollama-guard` image needs zero extra runtime
dependencies. Listens on `127.0.0.1:11435` by default and forwards validated requests to
internal `http://ollama:11434`, returning `400 Bad Request` on any missing, duplicate, or
foreign `Host` header before touching the upstream Ollama server.

Run directly with:
    python -m techradar.ops.ollama_guard
"""

from __future__ import annotations

import http.client
import json
import logging
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

DEFAULT_BIND_HOST = "127.0.0.1"
DEFAULT_BIND_PORT = 11435
DEFAULT_UPSTREAM_URL = "http://ollama:11434"
DEFAULT_ALLOWED_HOST = "127.0.0.1:11435"
DEFAULT_TIMEOUT_S = 300.0
DEFAULT_MAX_BODY_BYTES = 16 * 1024 * 1024  # 16 MiB
STREAM_CHUNK_BYTES = 65_536

ALLOWED_METHODS: frozenset[str] = frozenset({"GET", "POST", "HEAD", "DELETE"})
ALLOWED_UPSTREAM_HOSTS: frozenset[str] = frozenset({"ollama", "127.0.0.1", "localhost"})

HOP_BY_HOP_HEADERS: frozenset[str] = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)
STRIPPED_REQUEST_HEADERS: frozenset[str] = HOP_BY_HOP_HEADERS | frozenset(
    {
        "host",
        "origin",
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-proto",
        "forwarded",
    }
)


def _normalize_host_entry(raw: str) -> str | None:
    cleaned = raw.strip().lower()
    if not cleaned or "*" in cleaned or "," in cleaned:
        return None
    if any(ch.isspace() for ch in cleaned):
        return None
    if "/" in cleaned or "\\" in cleaned or "@" in cleaned:
        return None
    return cleaned


def parse_allowed_hosts(entries: Iterable[str]) -> frozenset[str]:
    """Validate and normalize allowed `Host` header values (SEC-51)."""
    valid: list[str] = []
    for raw in entries:
        norm = _normalize_host_entry(raw)
        if norm is None:
            raise ValueError(f"Invalid allowed Host entry: {raw!r}")
        valid.append(norm)
    if not valid:
        raise ValueError("allowed_hosts must contain at least one valid Host entry")
    return frozenset(valid)


def host_allowed(host: str | None, allowed_hosts: frozenset[str]) -> bool:
    """Return True iff `host` is a single normalized entry in `allowed_hosts` (SEC-51)."""
    if not host:
        return False
    norm = _normalize_host_entry(host)
    if norm is None:
        return False
    return norm in allowed_hosts


def validate_upstream_url(url: str) -> tuple[str, int]:
    """Validate that the upstream Ollama URL targets only an internal/local HTTP endpoint."""
    parsed = urlsplit(url.strip())
    if parsed.scheme != "http":
        raise ValueError(f"ollama-guard upstream must use http scheme: {url!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("ollama-guard upstream must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("ollama-guard upstream must not contain query or fragment")
    if parsed.path not in ("", "/"):
        raise ValueError(f"ollama-guard upstream must not contain a base path: {parsed.path!r}")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_UPSTREAM_HOSTS:
        raise ValueError(f"SEC-05: disallowed ollama-guard upstream host: {host!r}")
    port = parsed.port
    if port is None or not (1 <= port <= 65535):
        raise ValueError(f"ollama-guard upstream requires an explicit valid port: {url!r}")
    return host, port


def validate_request_path(path: str) -> bool:
    """Reject non-origin-form, scheme-relative (`//`), or control-character paths."""
    if not path.startswith("/") or path.startswith("//"):
        return False
    return not any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in path)


@dataclass(frozen=True)
class OllamaGuardConfig:
    """Immutable validated configuration for the `ollama-guard` reverse proxy."""

    bind_host: str = DEFAULT_BIND_HOST
    bind_port: int = DEFAULT_BIND_PORT
    upstream_url: str = DEFAULT_UPSTREAM_URL
    allowed_hosts: frozenset[str] = frozenset({DEFAULT_ALLOWED_HOST})
    timeout_s: float = DEFAULT_TIMEOUT_S
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES

    def __post_init__(self) -> None:
        if not self.bind_host or any(ch.isspace() for ch in self.bind_host):
            raise ValueError(f"Invalid bind_host: {self.bind_host!r}")
        if not (0 <= self.bind_port <= 65535):
            raise ValueError(f"Invalid bind_port: {self.bind_port!r}")
        validate_upstream_url(self.upstream_url)
        if not self.allowed_hosts:
            raise ValueError("allowed_hosts must not be empty")
        parse_allowed_hosts(self.allowed_hosts)
        if self.timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        if self.max_body_bytes <= 0:
            raise ValueError("max_body_bytes must be positive")

    @property
    def upstream_host_port(self) -> tuple[str, int]:
        return validate_upstream_url(self.upstream_url)

    @classmethod
    def from_env(cls) -> OllamaGuardConfig:
        bind_host = os.environ.get("TR_OLLAMA_GUARD_HOST", DEFAULT_BIND_HOST).strip()
        bind_port = int(os.environ.get("TR_OLLAMA_GUARD_PORT", str(DEFAULT_BIND_PORT)))
        upstream_url = os.environ.get("TR_OLLAMA_UPSTREAM", DEFAULT_UPSTREAM_URL).strip()
        raw_hosts = os.environ.get(
            "TR_ALLOWED_HOSTS",
            os.environ.get("TR_ALLOWED_HOST", f"127.0.0.1:{bind_port}"),
        )
        allowed = parse_allowed_hosts(h.strip() for h in raw_hosts.split(",") if h.strip())
        timeout_s = float(os.environ.get("TR_OLLAMA_GUARD_TIMEOUT_S", str(DEFAULT_TIMEOUT_S)))
        return cls(
            bind_host=bind_host,
            bind_port=bind_port,
            upstream_url=upstream_url,
            allowed_hosts=allowed,
            timeout_s=timeout_s,
        )


class OllamaGuardServer(ThreadingHTTPServer):
    """Multi-threaded stdlib HTTP server carrying `OllamaGuardConfig`."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        config: OllamaGuardConfig,
        *,
        upstream_factory: Callable[[str, int, float], Any] = http.client.HTTPConnection,
    ) -> None:
        self.config = config
        self.upstream_factory = upstream_factory
        super().__init__((config.bind_host, config.bind_port), OllamaGuardHandler)


class OllamaGuardHandler(BaseHTTPRequestHandler):
    """Reverse-proxy handler enforcing strict Host allowlist before proxying to Ollama."""

    protocol_version = "HTTP/1.1"
    server: OllamaGuardServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        # Log minimal metadata only; never echo request headers or bodies.
        logger.debug("ollama-guard: " + format, *args)

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def _check_host(self) -> bool:
        raw_hosts = self.headers.get_all("Host") or []
        if len(raw_hosts) != 1 or not host_allowed(raw_hosts[0], self.server.config.allowed_hosts):
            self._send_json(400, {"detail": "Invalid Host header"})
            return False
        return True

    def _read_request_body(self) -> bytes | None:
        has_te = self.headers.get("Transfer-Encoding") is not None
        raw_cls = self.headers.get_all("Content-Length") or []
        if has_te:
            # Refuse chunked / Transfer-Encoding smuggling on internal proxy.
            self._send_json(400, {"detail": "Unsupported Transfer-Encoding"})
            return None
        if len(raw_cls) > 1:
            self._send_json(400, {"detail": "Duplicate Content-Length"})
            return None
        if not raw_cls:
            return b""
        raw_cl = raw_cls[0].strip()
        if not raw_cl.isdigit():
            self._send_json(400, {"detail": "Invalid Content-Length"})
            return None
        length = int(raw_cl)
        if length > self.server.config.max_body_bytes:
            self._send_json(413, {"detail": "Request body too large"})
            return None
        if length == 0:
            return b""
        return self.rfile.read(length)

    def _build_upstream_headers(self, body_len: int) -> dict[str, str]:
        upstream_host, upstream_port = self.server.config.upstream_host_port
        extra_hop = {
            tok.strip().lower()
            for hdr in (self.headers.get_all("Connection") or [])
            for tok in hdr.split(",")
            if tok.strip()
        }
        blocked = STRIPPED_REQUEST_HEADERS | extra_hop
        out: dict[str, str] = {"Host": f"{upstream_host}:{upstream_port}"}
        for key, value in self.headers.items():
            low = key.lower()
            if low in blocked or low == "content-length":
                continue
            out[key] = value
        if body_len > 0 or self.command == "POST":
            out["Content-Length"] = str(body_len)
        return out

    def _handle_request(self) -> None:
        if not self._check_host():
            return

        parts = self.requestline.split(" ", 2)
        raw_target = parts[1] if len(parts) >= 2 else self.path
        if not validate_request_path(raw_target) or not validate_request_path(self.path):
            self._send_json(400, {"detail": "Invalid request path"})
            return

        if self.command not in ALLOWED_METHODS:
            self._send_json(405, {"detail": "Method not allowed"})
            return

        if self.path == "/healthz" and self.command in {"GET", "HEAD"}:
            self._send_json(200, {"ok": True})
            return

        body = self._read_request_body()
        if body is None:
            return

        upstream_host, upstream_port = self.server.config.upstream_host_port
        forward_headers = self._build_upstream_headers(len(body))
        conn = self.server.upstream_factory(
            upstream_host,
            upstream_port,
            self.server.config.timeout_s,
        )
        try:
            conn.request(self.command, self.path, body=body, headers=forward_headers)
            resp = conn.getresponse()

            upstream_conn_tokens = {
                tok.strip().lower()
                for hdr in (resp.headers.get_all("Connection") or [])
                for tok in hdr.split(",")
                if tok.strip()
            }
            blocked_resp = HOP_BY_HOP_HEADERS | upstream_conn_tokens

            self.send_response(resp.status, resp.reason)
            for key, value in resp.getheaders():
                if key.lower() in blocked_resp:
                    continue
                self.send_header(key, value)
            self.send_header("Connection", "close")
            self.end_headers()

            if self.command != "HEAD":
                while True:
                    chunk = resp.read(STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            self.close_connection = True
        except (OSError, http.client.HTTPException) as exc:
            logger.warning("ollama-guard upstream error: %s", type(exc).__name__)
            self._send_json(502, {"detail": "Upstream unavailable"})
        finally:
            conn.close()

    def do_GET(self) -> None:  # noqa: N802
        self._handle_request()

    def do_POST(self) -> None:  # noqa: N802
        self._handle_request()

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle_request()

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle_request()

    def do_PUT(self) -> None:  # noqa: N802
        self._handle_request()

    def do_PATCH(self) -> None:  # noqa: N802
        self._handle_request()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._handle_request()

    def do_TRACE(self) -> None:  # noqa: N802
        self._handle_request()

    def do_CONNECT(self) -> None:  # noqa: N802
        self._handle_request()


def make_server(
    config: OllamaGuardConfig,
    *,
    upstream_factory: Callable[[str, int, float], Any] = http.client.HTTPConnection,
) -> OllamaGuardServer:
    """Create a configured `OllamaGuardServer` ready to call `.serve_forever()`."""
    return OllamaGuardServer(config, upstream_factory=upstream_factory)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    config = OllamaGuardConfig.from_env()
    server = make_server(config)
    logger.info(
        "ollama-guard listening on %s:%d -> %s",
        config.bind_host,
        config.bind_port,
        config.upstream_url,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()


__all__ = [
    "ALLOWED_METHODS",
    "ALLOWED_UPSTREAM_HOSTS",
    "DEFAULT_ALLOWED_HOST",
    "DEFAULT_BIND_HOST",
    "DEFAULT_BIND_PORT",
    "DEFAULT_MAX_BODY_BYTES",
    "DEFAULT_UPSTREAM_URL",
    "OllamaGuardConfig",
    "OllamaGuardHandler",
    "OllamaGuardServer",
    "host_allowed",
    "main",
    "make_server",
    "parse_allowed_hosts",
    "validate_request_path",
    "validate_upstream_url",
]
