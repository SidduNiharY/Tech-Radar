"""Verify TASK_QUEUES matches every registered worker task and routes API defers."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

import techradar.worker.tasks  # noqa: F401
from techradar.api.resources import Resources
from techradar.worker.app import app
from techradar.worker.names import (
    ASK,
    JARVIS_QUEUE,
    JARVIS_TURN,
    JARVIS_VOICE_TURN,
    TASK_QUEUES,
    VOICE_QUEUE,
    queue_for_task,
)


def test_every_registered_worker_task_matches_task_queues_map() -> None:
    """Prevent queue drift between `api`/`bot` deferred task names and worker decorators."""
    missing: list[str] = []
    mismatched: list[str] = []
    for name, task in sorted(app.tasks.items()):
        if task.queue == "builtin":
            continue
        if name not in TASK_QUEUES:
            missing.append(f"{name} -> {task.queue}")
        elif TASK_QUEUES[name] != task.queue:
            mismatched.append(f"{name}: map={TASK_QUEUES[name]} worker={task.queue}")

    assert not missing, f"Tasks missing from TASK_QUEUES: {missing}"
    assert not mismatched, f"Queue mismatches in TASK_QUEUES: {mismatched}"


@pytest.mark.asyncio
async def test_api_resources_defer_routes_to_registered_worker_queue() -> None:
    """API `Resources.defer()` must pass the worker's real queue instead of 'default'."""
    res = Resources(MagicMock())
    fake_queue = MagicMock()
    deferrer = MagicMock()
    deferrer.defer_async = AsyncMock()
    fake_queue.configure_task.return_value = deferrer
    res._queue = fake_queue

    await res.defer(ASK, {"answer_id": 1, "question": "hi"})
    fake_queue.configure_task.assert_called_with(name=ASK, queue="llm")

    await res.defer(JARVIS_TURN, {"turn_id": 2})
    fake_queue.configure_task.assert_called_with(name=JARVIS_TURN, queue=JARVIS_QUEUE)

    await res.defer(JARVIS_VOICE_TURN, {"turn_id": 3})
    fake_queue.configure_task.assert_called_with(name=JARVIS_VOICE_TURN, queue=VOICE_QUEUE)

    assert queue_for_task("unknown_task") == "io"
