"""Tests for gpu-stats HTTP service, internal client, and fit integration."""

from __future__ import annotations

import io
import json
import urllib.request
from types import SimpleNamespace

import pytest

from techradar.models.fit import fit_for_tag
from techradar.models.gpu_stats import (
    GpuStats,
    _validate_stats_url,
    fetch_gpu_stats,
    make_handler,
    read_gpu_stats,
)


class _FakeNvml:
    NVML_TEMPERATURE_GPU = 0

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.shutdown_called = False

    def nvmlInit(self) -> None:
        if self.fail:
            raise RuntimeError("no GPU")

    def nvmlDeviceGetHandleByIndex(self, index: int) -> object:
        assert index == 0
        return object()

    def nvmlDeviceGetName(self, handle: object) -> bytes:
        return b"NVIDIA RTX 4050"

    def nvmlDeviceGetMemoryInfo(self, handle: object) -> SimpleNamespace:
        return SimpleNamespace(total=6 * 2**30, used=2 * 2**30)

    def nvmlDeviceGetTemperature(self, handle: object, sensor: int) -> int:
        return 54

    def nvmlDeviceGetUtilizationRates(self, handle: object) -> SimpleNamespace:
        return SimpleNamespace(gpu=37)

    def nvmlShutdown(self) -> None:
        self.shutdown_called = True


class _FakeSocket:
    """In-memory socket for testing BaseHTTPRequestHandler without opening TCP ports."""

    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        return self._rfile if "r" in mode else self._wfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)

    def close(self) -> None:
        return None

    @property
    def raw_response(self) -> bytes:
        return self._wfile.getvalue()


def _call_handler(path: str, stats: GpuStats | None) -> tuple[int, dict[str, object]]:
    handler_cls = make_handler(lambda: stats)
    sock = _FakeSocket(f"GET {path} HTTP/1.1\r\nHost: gpu-stats:9400\r\n\r\n".encode())
    handler_cls(sock, ("127.0.0.1", 12345), None)
    head, _, body = sock.raw_response.partition(b"\r\n\r\n")
    status_line = head.splitlines()[0].decode("ascii")
    status_code = int(status_line.split()[1])
    return status_code, json.loads(body.decode("utf-8"))


def test_read_gpu_stats_shapes_snapshot_and_shuts_down() -> None:
    nvml = _FakeNvml()
    stats = read_gpu_stats(nvml)
    assert stats == GpuStats(
        name="NVIDIA RTX 4050",
        mem_total=6 * 2**30,
        mem_used=2 * 2**30,
        temp_c=54,
        util_pct=37,
    )
    assert nvml.shutdown_called is True


def test_read_gpu_stats_returns_none_when_unavailable() -> None:
    assert read_gpu_stats(_FakeNvml(fail=True)) is None


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://gpu-stats:9400",
        "http://evil.example:9400",
        "http://user:pass@gpu-stats:9400",
    ],
)
def test_validate_stats_url_rejects_non_internal_targets(bad_url: str) -> None:
    with pytest.raises(ValueError):
        _validate_stats_url(bad_url)


def test_stats_handler_shapes_json_and_handles_missing_gpu() -> None:
    sample = GpuStats(
        name="RTX 3060",
        mem_total=12 * 2**30,
        mem_used=4 * 2**30,
        temp_c=61,
        util_pct=25,
    )
    code, body = _call_handler("/stats", sample)
    assert code == 200
    assert body == sample.model_dump()
    assert all(isinstance(body[k], int) for k in ("mem_total", "mem_used", "temp_c", "util_pct"))

    code_503, body_503 = _call_handler("/stats", None)
    assert code_503 == 503
    assert body_503 == {"error": "gpu_unavailable"}

    code_404, body_404 = _call_handler("/other", sample)
    assert code_404 == 404
    assert body_404 == {"error": "not_found"}


async def test_fetch_gpu_stats_uses_no_proxy_opener_and_validates_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample = GpuStats(
        name="RTX 4050",
        mem_total=6 * 2**30,
        mem_used=2 * 2**30,
        temp_c=50,
        util_pct=20,
    )
    seen_urls: list[str] = []

    class _FakeResp:
        def __init__(self, raw: bytes) -> None:
            self._raw = raw

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n: int = -1) -> bytes:
            return self._raw[:n] if n >= 0 else self._raw

    class _FakeOpener:
        def __init__(self, raw: bytes) -> None:
            self._raw = raw

        def open(self, url: str, timeout: float = 3.0) -> _FakeResp:
            seen_urls.append(url)
            return _FakeResp(self._raw)

    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *handlers: _FakeOpener(json.dumps(sample.model_dump()).encode()),
    )
    fetched = await fetch_gpu_stats("http://gpu-stats:9400", timeout_s=2.0)
    assert fetched == sample
    assert seen_urls == ["http://gpu-stats:9400/stats"]

    # Refuses non-internal host without touching opener
    seen_urls.clear()
    assert await fetch_gpu_stats("http://evil.example:9400") is None
    assert seen_urls == []

    # Oversized payload rejected gracefully
    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *handlers: _FakeOpener(b"{" + b"x" * 20_000),
    )
    assert await fetch_gpu_stats("http://gpu-stats:9400") is None


async def test_fit_for_tag_uses_live_gpu_vram() -> None:
    class _EmptyScalars:
        def scalars(self):
            return []

    class _FakeSession:
        async def execute(self, stmt):
            return _EmptyScalars()

    gb = 2**30
    small_gpu = GpuStats(name="4GB", mem_total=4 * gb, mem_used=0, temp_c=40, util_pct=0)
    big_gpu = GpuStats(name="16GB", mem_total=16 * gb, mem_used=0, temp_c=40, util_pct=0)

    # 5 GB model splits on 4 GB VRAM, fits on 16 GB VRAM
    res_small = await fit_for_tag(_FakeSession(), "m:1", 5 * gb, gpu_stats=small_gpu)
    res_big = await fit_for_tag(_FakeSession(), "m:1", 5 * gb, gpu_stats=big_gpu)
    assert res_small.fit == "split" and res_small.source == "estimate"
    assert res_big.fit == "fits" and res_big.source == "estimate"
