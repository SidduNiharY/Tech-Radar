"""The library indexing job and the bulk jobs' declarations (Phase 2c wiring)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from procrastinate import exceptions as procrastinate_exceptions

from techradar.worker import tasks
from techradar.worker.app import app


def test_index_job_declaration():
    job = tasks.index_library_chapters_job
    assert job.name == "index_library_chapters_job"
    assert job.queue == "llm"  # it needs the embedder; worker-bulk has no network to ollama
    assert app.tasks["index_library_chapters_job"] is job


def test_periodic_bulk_jobs_do_not_pile_up():
    collect, resume = tasks.collect_bulk_results_job, tasks.resume_bulk_job
    assert collect.queueing_lock and resume.queueing_lock
    assert collect.queueing_lock != resume.queueing_lock
    assert collect.queue == resume.queue == "bulk"


class _Ids:
    def __init__(self, ids: list[int]) -> None:
        self._ids = ids

    def scalars(self) -> _Ids:
        return self

    def all(self) -> list[int]:
        return self._ids


def _deps(chapter_ids: list[int]) -> SimpleNamespace:
    session = MagicMock()
    session.execute = AsyncMock(return_value=_Ids(chapter_ids))
    factory = MagicMock()
    factory.return_value.__aenter__ = AsyncMock(return_value=session)
    factory.return_value.__aexit__ = AsyncMock(return_value=False)
    return SimpleNamespace(session_factory=factory)


async def test_index_job_indexes_each_chapter_then_defers_summaries(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    monkeypatch.setattr(tasks, "get_index_deps", lambda: _deps([11, 12, 13]))
    index = AsyncMock(side_effect=[4, 0, 2])
    monkeypatch.setattr(tasks, "index_library_chapter", index)
    defer = AsyncMock()
    monkeypatch.setattr(tasks, "_queue_summaries", defer)
    with caplog.at_level("WARNING"):
        await tasks.index_library_chapters_job(doc_id=7)
    assert [c.args[1] for c in index.await_args_list] == [11, 12, 13]
    defer.assert_awaited_once_with(7)
    assert any("chapter 12 indexed 0 chunks" in r.getMessage() for r in caplog.records)


async def test_index_job_with_no_chapters_still_defers_summaries(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(tasks, "get_index_deps", lambda: _deps([]))
    index = AsyncMock()
    monkeypatch.setattr(tasks, "index_library_chapter", index)
    defer = AsyncMock()
    monkeypatch.setattr(tasks, "_queue_summaries", defer)
    await tasks.index_library_chapters_job(doc_id=7)
    index.assert_not_awaited()
    defer.assert_awaited_once_with(7)


async def test_queue_index_defers_one_locked_job_per_doc(monkeypatch: pytest.MonkeyPatch):
    deferrer = SimpleNamespace(defer_async=AsyncMock())
    configure = MagicMock(return_value=deferrer)
    monkeypatch.setattr(tasks.index_library_chapters_job, "configure", configure)
    await tasks._queue_index(9)
    configure.assert_called_once_with(lock="index_library_9", queueing_lock="index_library_9")
    deferrer.defer_async.assert_awaited_once_with(doc_id=9)


async def test_queue_index_accepts_a_job_that_is_already_queued(monkeypatch: pytest.MonkeyPatch):
    deferrer = SimpleNamespace(
        defer_async=AsyncMock(side_effect=procrastinate_exceptions.AlreadyEnqueued("x"))
    )
    monkeypatch.setattr(
        tasks.index_library_chapters_job, "configure", MagicMock(return_value=deferrer)
    )
    await tasks._queue_index(9)  # no exception


async def test_resume_bulk_job_purges_deleted_held_docs(monkeypatch: pytest.MonkeyPatch, tmp_path):
    # The bot deletes held copies but has no library mount; worker-bulk (rw on /data/library)
    # removes the originals on its 5-minute tick.
    session = AsyncMock()
    factory = MagicMock()
    factory.return_value.__aenter__ = AsyncMock(return_value=session)
    factory.return_value.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(tasks, "make_session_factory", lambda *_a, **_k: factory)
    settings = SimpleNamespace(data_dir=tmp_path, library_part_pages=25, telegram_owner_chat_id=1)
    monkeypatch.setattr(tasks, "_get_settings", lambda: settings)
    monkeypatch.setattr(tasks, "resume_all", AsyncMock(return_value={}))
    purge = AsyncMock(return_value=[7])
    monkeypatch.setattr(tasks, "purge_deleted_held_docs", purge)
    await tasks.resume_bulk_job()
    purge.assert_awaited_once_with(session, library_dir=tmp_path / "library")
    # It deletes rows (the doc and what hangs off it) and flushes only: the job commits.
    session.commit.assert_awaited()


async def test_intake_library_scans_web_uploads_folder(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """Web uploads saved in data/library-uploads flow through intake_library (D48, SEC-57)."""
    session = AsyncMock()
    factory = MagicMock()
    factory.return_value.__aenter__ = AsyncMock(return_value=session)
    factory.return_value.__aexit__ = AsyncMock(return_value=False)

    deps = SimpleNamespace(
        session_factory=factory,
        library_inbox=tmp_path / "library-inbox",
        library_dir=tmp_path / "library",
    )
    settings = SimpleNamespace(
        data_dir=tmp_path,
        library_packs_dir=tmp_path / "library-packs",
        telegram_owner_chat_id=1,
    )
    plan_mock = AsyncMock(return_value=[42])
    monkeypatch.setattr(tasks, "plan_library_intake", plan_mock)
    monkeypatch.setattr(tasks, "load_limits", lambda _path: {"library": {"pdf": 100}})

    ids = await tasks.intake_library(settings, deps)  # type: ignore[arg-type]
    assert ids == [42]
    inboxes = plan_mock.await_args.args[1]
    assert inboxes == [
        (tmp_path / "library-inbox", "library"),
        (tmp_path / "library-uploads", "library"),
        (tmp_path / "library-packs", "pack"),
    ]
    session.commit.assert_awaited_once()
