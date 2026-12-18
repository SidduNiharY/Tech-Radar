"""Phase 5 jobs are declared the way the worker needs, and call the plain logic."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

from techradar.worker import tasks
from techradar.worker.app import app
from techradar.worker.names import SET_SKILL_STATUS


def test_close_stale_sessions_job_declaration():
    job = tasks.close_stale_sessions_job
    assert job.name == "close_stale_sessions_job"
    assert job.queue == "io"
    assert app.tasks["close_stale_sessions_job"] is job
    assert job.queueing_lock  # a tick is skipped while one waits: no pile-up after downtime


def test_health_job_declaration():
    job = tasks.health_job
    assert job.name == "health_job"
    assert job.queueing_lock
    periodic = [p for p in app.periodic_registry.periodic_tasks.values() if p.task is job]
    assert [p.cron for p in periodic] == ["5 * * * *"]


def test_existing_jobs_are_wrapped_with_failure_alerts():
    # functools.wraps keeps the name; the wrapper is the one alert_on_failure made
    for job in (
        tasks.collect_and_process,
        tasks.retention,
        tasks.index_sync,
        tasks.collect_bulk_results_job,
        tasks.resume_bulk_job,
        tasks.close_stale_sessions_job,
        tasks.weekly_review_job,
        tasks.health_job,
    ):
        assert hasattr(job.func, "__wrapped__"), job.name


def test_weekly_review_job_declaration():
    job = tasks.weekly_review_job
    assert job.name == "weekly_review_job"
    assert job.queue == "io"
    assert job.queueing_lock
    # Sundays 19:00 India time is 13:30 UTC (procrastinate reads cron in UTC)
    periodic = [p for p in app.periodic_registry.periodic_tasks.values() if p.task is job]
    assert [p.cron for p in periodic] == ["30 13 * * 0"]


async def test_close_stale_sessions_job_commits(monkeypatch):
    calls: list[str] = []

    class FakeSession:
        async def commit(self) -> None:
            calls.append("commit")

    @asynccontextmanager
    async def factory():
        yield FakeSession()

    async def fake_close(session, now):
        calls.append("close")
        return 2

    monkeypatch.setattr(tasks, "make_session_factory", lambda *a, **k: factory)
    monkeypatch.setattr(tasks, "close_stale_sessions", fake_close)
    monkeypatch.setattr(tasks, "_get_settings", lambda: SimpleNamespace())
    await tasks.close_stale_sessions_job()
    assert calls == ["close", "commit"]


# --- Phase 5 `/skill` vault deferral (worker `io` job) -----------------------------------------


def _wire_skill_job(monkeypatch, tmp_path: Path):
    sent: list[dict[str, object]] = []
    commits: list[bool] = []

    class FakeSession:
        async def commit(self) -> None:
            commits.append(True)

    @asynccontextmanager
    async def factory():
        yield FakeSession()

    async def fake_enqueue(session, *, chat_id: int, text: str, purpose: str, **_kw):
        sent.append({"chat_id": chat_id, "text": text, "purpose": purpose})
        return len(sent)

    monkeypatch.setattr(tasks, "make_session_factory", lambda *a, **k: factory)
    monkeypatch.setattr(tasks, "enqueue_message", fake_enqueue)
    monkeypatch.setattr(
        tasks,
        "_get_settings",
        lambda: SimpleNamespace(data_dir=tmp_path, telegram_owner_chat_id=4242),
    )
    return sent, commits


def test_set_skill_status_job_declaration():
    job = tasks.set_skill_status_job
    assert job.name == SET_SKILL_STATUS == "set_skill_status_job"
    assert job.queue == "io"
    assert app.tasks[SET_SKILL_STATUS] is job
    assert hasattr(job.func, "__wrapped__")


async def test_set_skill_status_job_updates_page_and_enqueues_reply(monkeypatch, tmp_path: Path):
    sent, commits = _wire_skill_job(monkeypatch, tmp_path)
    skills = tmp_path / "vault" / "skills"
    skills.mkdir(parents=True)
    page = skills / "fastapi.md"
    page.write_text("---\nkind: skill\nstatus: not_started\n---\n# FastAPI\nmy notes\n")

    reply = await tasks.set_skill_status_job("FastAPI", "learning", "2026-11-08")

    assert reply == "Updated FastAPI: learning."
    text = page.read_text()
    assert "status: learning" in text
    assert "updated: '2026-11-08'" in text or "updated: 2026-11-08" in text
    assert text.endswith("# FastAPI\nmy notes\n")
    assert sent == [
        {"chat_id": 4242, "text": "Updated FastAPI: learning.", "purpose": "skill_update"}
    ]
    assert commits == [True]


async def test_set_skill_status_job_unknown_skill_writes_nothing(monkeypatch, tmp_path: Path):
    sent, commits = _wire_skill_job(monkeypatch, tmp_path)
    skills = tmp_path / "vault" / "skills"
    skills.mkdir(parents=True)

    reply = await tasks.set_skill_status_job("Cobol", "learning", "2026-11-08")

    assert reply == "No skill page called Cobol."
    assert list(skills.iterdir()) == []
    assert sent == [
        {"chat_id": 4242, "text": "No skill page called Cobol.", "purpose": "skill_update"}
    ]
    assert commits == [True]


async def test_set_skill_status_job_invalid_status_and_empty_name(monkeypatch, tmp_path: Path):
    sent, _commits = _wire_skill_job(monkeypatch, tmp_path)

    bad_status = await tasks.set_skill_status_job("FastAPI", "expert", "2026-11-08")
    assert bad_status == "Status must be not_started, learning or built."

    empty_name = await tasks.set_skill_status_job("   ", "learning", "2026-11-08")
    assert "not_started, learning or built" in empty_name
    assert len(sent) == 2


async def test_set_skill_status_job_refuses_symlinked_page(monkeypatch, tmp_path: Path):
    sent, _commits = _wire_skill_job(monkeypatch, tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text("---\nstatus: not_started\n---\nsecret\n")
    skills = tmp_path / "vault" / "skills"
    skills.mkdir(parents=True)
    (skills / "fastapi.md").symlink_to(outside)

    reply = await tasks.set_skill_status_job("FastAPI", "built", "2026-11-08")

    assert reply == "No skill page called FastAPI."
    assert "not_started" in outside.read_text()
    assert sent[-1]["text"] == "No skill page called FastAPI."


async def test_set_skill_status_job_refuses_symlinked_skills_dir(monkeypatch, tmp_path: Path):
    sent, _commits = _wire_skill_job(monkeypatch, tmp_path)
    outside_dir = tmp_path / "outside_skills"
    outside_dir.mkdir()
    outside_page = outside_dir / "fastapi.md"
    outside_page.write_text("---\nstatus: not_started\n---\nsecret\n")
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "skills").symlink_to(outside_dir)

    reply = await tasks.set_skill_status_job("FastAPI", "built", "2026-11-08")

    assert reply == "No skill page called FastAPI."
    assert "not_started" in outside_page.read_text()
    assert sent[-1]["text"] == "No skill page called FastAPI."


async def test_set_skill_status_job_refuses_symlinked_vault_dir(monkeypatch, tmp_path: Path):
    sent, _commits = _wire_skill_job(monkeypatch, tmp_path)
    outside_vault = tmp_path / "outside_vault"
    (outside_vault / "skills").mkdir(parents=True)
    outside_page = outside_vault / "skills" / "fastapi.md"
    outside_page.write_text("---\nstatus: not_started\n---\nsecret\n")
    (tmp_path / "vault").symlink_to(outside_vault)

    reply = await tasks.set_skill_status_job("FastAPI", "built", "2026-11-08")

    assert reply == "No skill page called FastAPI."
    assert "not_started" in outside_page.read_text()
    assert sent[-1]["text"] == "No skill page called FastAPI."


async def test_set_skill_status_job_path_traversal_is_slugged(monkeypatch, tmp_path: Path):
    sent, _commits = _wire_skill_job(monkeypatch, tmp_path)
    (tmp_path / "vault" / "skills").mkdir(parents=True)

    reply = await tasks.set_skill_status_job("../../etc/passwd", "learning", "2026-11-08")

    assert reply == "No skill page called ../../etc/passwd."
    assert sent[-1]["text"] == "No skill page called ../../etc/passwd."
