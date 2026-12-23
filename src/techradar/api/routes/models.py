"""`GET /v1/models/status` and `GET /v1/models/gpu`: roles, loaded models, memory, GPU stats.

Read-only. Sources: roles.yaml, Ollama's `/api/ps` (no proxy, 3 s timeout, nothing loaded
when it does not answer), `/proc/meminfo`, and the internal `gpu-stats` service (no proxy,
stdlib urllib — zero `httpx` import required).
"""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends

from techradar.api.deps import LoadedModels, Memory, Roles
from techradar.api.schemas import LoadedModel, ModelsStatus
from techradar.models.gpu_stats import DEFAULT_STATS_URL, GpuStats, fetch_gpu_stats

router = APIRouter(prefix="/models", tags=["models"])


async def get_gpu_stats() -> GpuStats | None:
    """Read live GPU stats from internal `gpu-stats`, returning None when unavailable."""
    url = os.environ.get("TR_GPU_STATS_URL", DEFAULT_STATS_URL)
    return await fetch_gpu_stats(url)


LiveGpuStats = Annotated[GpuStats | None, Depends(get_gpu_stats)]


@router.get("/status", response_model=ModelsStatus)
async def models_status(roles: Roles, loaded: LoadedModels, memory: Memory) -> ModelsStatus:
    total, available = memory
    return ModelsStatus(
        roles=roles,
        loaded=[LoadedModel.model_validate(m) for m in loaded],
        ram_total_bytes=total,
        ram_available_bytes=available,
    )


@router.get("/gpu", response_model=GpuStats | None)
async def models_gpu(gpu: LiveGpuStats) -> GpuStats | None:
    """Live primary GPU telemetry from internal `gpu-stats`, or null when unavailable."""
    return gpu
