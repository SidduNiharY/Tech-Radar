"""Worker tests for Phase 11 vault edit tracking job."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from techradar.worker import tasks
from techradar.worker.app import app


def test_vault_edits_job_declaration() -> None:
    job = tasks.vault_edits_job
    assert job.name == "vault_edits_job"
    assert job.queue == "io"
    assert app.tasks["vault_edits_job"] is job
    assert job.queueing_lock
    assert hasattr(job.func, "__wrapped__")  # wrapped with alert_on_failure
    periodic = [p for p in app.periodic_registry.periodic_tasks.values() if p.task is job]
    assert len(periodic) == 1


async def test_vault_edits_job_scans_and_commits(monkeypatch: Any, tmp_path: Path) -> None:
    calls: list[tuple[Any, ...]] = []

    class FakeSession:
        async def commit(self) -> None:
            calls.append(("commit",))

    @asynccontextmanager
    async def factory():
        yield FakeSession()

    async def fake_record(
        session: Any,
        vault_dir: Path,
        snapshot_dir: Path,
        now: Any,
        *,
        skip: Any = (),
    ) -> int:
        calls.append(("scan", vault_dir, snapshot_dir, tuple(skip)))
        return 2

    settings = SimpleNamespace(
        data_dir=tmp_path / "data",
        vault_dir=tmp_path / "data" / "vault",
        index_skip=["honey.md"],
    )
    monkeypatch.setattr(tasks, "_get_settings", lambda: settings)
    monkeypatch.setattr(tasks, "make_session_factory", lambda *a, **k: factory)
    monkeypatch.setattr(tasks, "record_vault_edits", fake_record)

    await tasks.vault_edits_job(timestamp=123456)
    assert calls == [
        (
            "scan",
            tmp_path / "data" / "vault",
            tmp_path / "data" / "generated-snapshots",
            ("honey.md",),
        ),
        ("commit",),
    ]
