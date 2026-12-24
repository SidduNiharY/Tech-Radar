"""Read-only GPU stats service and internal client (Phase 10 Task 3, SEC-07).

Exposes `GET /stats` returning `{"name", "mem_total", "mem_used", "temp_c", "util_pct"}`
via lazy-imported `pynvml` (`nvidia-ml-py`). Returns HTTP 503 gracefully when no GPU or
NVML library is available. The client helper uses stdlib `urllib.request` with internal-only
host validation and no proxy so `techradar.api` stays independent of `httpx`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import urllib.parse
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9400
DEFAULT_STATS_URL = "http://gpu-stats:9400"
DEFAULT_TIMEOUT_S = 3.0
MAX_STATS_BYTES = 16_384
ALLOWED_GPU_STATS_HOSTS: frozenset[str] = frozenset({"gpu-stats", "127.0.0.1", "localhost"})


class GpuStats(BaseModel):
    """Snapshot of primary NVIDIA GPU telemetry."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    mem_total: int = Field(ge=0)
    mem_used: int = Field(ge=0)
    temp_c: int
    util_pct: int = Field(ge=0, le=100)


def read_gpu_stats(nvml_module: Any | None = None) -> GpuStats | None:
    """Query GPU 0 via NVML (`pynvml`), returning None when unavailable."""
    nvml = nvml_module
    if nvml is None:
        try:
            import pynvml as nvml  # type: ignore[import-untyped,no-redef]
        except Exception:
            return None

    initialized = False
    try:
        nvml.nvmlInit()
        initialized = True
        handle = nvml.nvmlDeviceGetHandleByIndex(0)
        raw_name = nvml.nvmlDeviceGetName(handle)
        if isinstance(raw_name, bytes):
            name = raw_name.decode("utf-8", errors="replace")
        else:
            name = str(raw_name)
        mem = nvml.nvmlDeviceGetMemoryInfo(handle)
        temp = nvml.nvmlDeviceGetTemperature(handle, nvml.NVML_TEMPERATURE_GPU)
        util = nvml.nvmlDeviceGetUtilizationRates(handle)
        return GpuStats(
            name=name.strip()[:200] or "unknown",
            mem_total=int(mem.total),
            mem_used=int(mem.used),
            temp_c=int(temp),
            util_pct=max(0, min(100, int(util.gpu))),
        )
    except Exception:
        logger.debug("NVML GPU stats unavailable", exc_info=True)
        return None
    finally:
        if initialized:
            with contextlib.suppress(Exception):
                nvml.nvmlShutdown()


def make_handler(
    stats_provider: Callable[[], GpuStats | None] = read_gpu_stats,
) -> type[BaseHTTPRequestHandler]:
    """Build a minimal stdlib HTTP request handler exposing read-only `GET /stats`."""

    class _GpuStatsHandler(BaseHTTPRequestHandler):
        def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urllib.parse.urlsplit(self.path).path
            if path != "/stats":
                self._send_json(404, {"error": "not_found"})
                return
            stats = stats_provider()
            if stats is None:
                self._send_json(503, {"error": "gpu_unavailable"})
                return
            self._send_json(200, stats.model_dump())

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    return _GpuStatsHandler


def create_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    stats_provider: Callable[[], GpuStats | None] = read_gpu_stats,
) -> ThreadingHTTPServer:
    """Create the `gpu-stats` ThreadingHTTPServer."""
    return ThreadingHTTPServer((host, port), make_handler(stats_provider))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _validate_stats_url(base_url: str) -> str:
    parsed = urllib.parse.urlsplit(base_url.strip())
    if parsed.scheme != "http":
        raise ValueError(f"gpu-stats URL must use http:// scheme, got '{parsed.scheme}'")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("gpu-stats URL must not contain userinfo")
    hostname = (parsed.hostname or "").lower()
    if hostname not in ALLOWED_GPU_STATS_HOSTS:
        raise ValueError(f"gpu-stats host '{hostname}' is not an allowed internal host")
    port = parsed.port
    netloc = f"{hostname}:{port}" if port is not None else hostname
    return f"http://{netloc}/stats"


def _fetch_stats_sync(url: str, timeout_s: float) -> GpuStats | None:
    # No proxy: gpu-stats lives on the internal `tools` network, never behind Squid.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(url, timeout=timeout_s) as resp:  # noqa: S310 (validated internal http URL)
        raw = resp.read(MAX_STATS_BYTES + 1)
    if len(raw) > MAX_STATS_BYTES:
        return None
    payload = json.loads(raw.decode("utf-8"))
    return GpuStats.model_validate(payload)


async def fetch_gpu_stats(
    base_url: str = DEFAULT_STATS_URL,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> GpuStats | None:
    """Fetch GPU stats from the internal `gpu-stats` service; returns None if unavailable."""
    try:
        url = _validate_stats_url(base_url)
    except ValueError:
        logger.warning("Refused invalid gpu-stats URL")
        return None
    try:
        return await asyncio.to_thread(_fetch_stats_sync, url, timeout_s)
    except Exception:
        logger.debug("gpu-stats unavailable at %s", url)
        return None


def main() -> None:
    """Run the read-only `gpu-stats` HTTP server (`python -m techradar.models.gpu_stats`)."""
    host = os.environ.get("TR_GPU_STATS_HOST", DEFAULT_HOST)
    port = int(os.environ.get("TR_GPU_STATS_PORT", str(DEFAULT_PORT)))
    server = create_server(host=host, port=port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
