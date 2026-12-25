"""Worker tests for Stage 3 jobs: fsrs_optimize_job, live_sessions_scan_job, exam polling."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from techradar.practice.optimizer import OptimizeResult
from techradar.settings import SecretError
from techradar.worker import tasks
from techradar.worker.app import app


def test_fsrs_optimize_job_declaration() -> None:
    job = tasks.fsrs_optimize_job
    assert job.name == "fsrs_optimize_job"
    assert job.queue == "night"
    assert job.queueing_lock
    assert app.tasks["fsrs_optimize_job"] is job
    periodic = [p for p in app.periodic_registry.periodic_tasks.values() if p.task is job]
    assert len(periodic) == 1


async def test_fsrs_optimize_job_runs_and_commits(monkeypatch: pytest.MonkeyPatch) -> None:
    import techradar.night.window as win_mod
    import techradar.practice.optimizer as opt_mod
    import techradar.settings as settings_mod

    events: list[str] = []

    class FakeSession:
        async def commit(self) -> None:
            events.append("commit")

    @asynccontextmanager
    async def factory():
        yield FakeSession()

    async def fake_optimize(_session: Any, _now: Any) -> OptimizeResult:
        events.append("optimize")
        return OptimizeResult(status="not_enough", review_count=12)

    async def _no_free() -> list[str]:
        return []

    settings = SimpleNamespace(
        tz="Asia/Kolkata",
        night_start="01:00",
        night_end="05:00",
        ollama_base_url="http://ollama:11434",
    )
    monkeypatch.setattr(settings_mod, "get_settings", lambda: settings)
    monkeypatch.setattr(win_mod, "in_night_window", lambda *_a, **_kw: True)
    monkeypatch.setattr(win_mod, "_default_free", _no_free)
    monkeypatch.setattr(tasks, "_get_settings", lambda: settings)
    monkeypatch.setattr(tasks, "make_session_factory", lambda *a, **k: factory)
    monkeypatch.setattr(opt_mod, "optimize", fake_optimize)

    await tasks.fsrs_optimize_job(timestamp=123456)
    assert events == ["optimize", "commit"]


def test_live_sessions_scan_job_declaration() -> None:
    job = tasks.live_sessions_scan_job
    assert job.name == "live_sessions_scan_job"
    assert job.queue == "voice"
    assert job.queueing_lock
    assert app.tasks["live_sessions_scan_job"] is job


async def test_live_sessions_scan_job_scans_and_cleans(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import techradar.voice.live_jobs as live_mod

    calls: list[str] = []

    class FakeSession:
        async def commit(self) -> None:
            calls.append("commit")

    @asynccontextmanager
    async def factory():
        yield FakeSession()

    async def fake_scan(_session: Any, root: Path, *, now: Any) -> list[int]:
        assert root == tmp_path / "voice-live"
        calls.append("scan")
        return [1]

    async def fake_cleanup(_session: Any, root: Path, *, now: Any) -> int:
        assert root == tmp_path / "voice-live"
        calls.append("cleanup")
        return 2

    monkeypatch.setattr(
        tasks,
        "_get_settings",
        lambda: SimpleNamespace(data_dir=tmp_path),
    )
    monkeypatch.setattr(tasks, "make_session_factory", lambda *a, **k: factory)
    monkeypatch.setattr(live_mod, "scan_live_sessions", fake_scan)
    monkeypatch.setattr(live_mod, "cleanup_live_audio", fake_cleanup)

    await tasks.live_sessions_scan_job(timestamp=123456)
    assert calls == ["scan", "commit", "cleanup"]


async def test_exam_change_events_returns_empty_without_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import techradar.settings as settings_mod

    def _missing(_name: str, _dir: Path) -> str:
        raise SecretError("missing")

    monkeypatch.setattr(
        tasks,
        "_get_settings",
        lambda: SimpleNamespace(secrets_dir=tmp_path),
    )
    monkeypatch.setattr(settings_mod, "read_secret", _missing)

    from datetime import UTC, datetime

    events = await tasks._exam_change_events(datetime.now(UTC))
    assert events == []
