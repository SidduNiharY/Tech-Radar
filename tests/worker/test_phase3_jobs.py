"""Phase 3 jobs: declared as planned, and each is a thin wrapper (session, run_*, commit)."""

from __future__ import annotations

from datetime import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from techradar.worker import tasks
from techradar.worker.app import app


def _session_factory() -> tuple[MagicMock, MagicMock]:
    session = MagicMock()
    session.commit = AsyncMock()
    factory = MagicMock()
    factory.return_value.__aenter__ = AsyncMock(return_value=session)
    factory.return_value.__aexit__ = AsyncMock(return_value=False)
    return MagicMock(return_value=factory), session


def _patch(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    make, session = _session_factory()
    monkeypatch.setattr(tasks, "make_session_factory", make)
    monkeypatch.setattr(
        tasks,
        "_get_settings",
        lambda: SimpleNamespace(
            tz="Asia/Kolkata",
            telegram_owner_chat_id=42,
            briefing_time="06:30",
            misfire_grace_s=21600,
            data_dir=tasks.Path("/data"),
        ),
    )
    return session


def test_briefing_job_declaration():
    job = tasks.briefing_job
    assert job.name == "briefing_job" and job.queue == "io"
    assert job.queueing_lock  # a slow run is not joined by duplicates
    assert app.tasks["briefing_job"] is job


async def test_briefing_job_runs_plan_briefing_checkin_in_order_and_commits(
    monkeypatch: pytest.MonkeyPatch,
):
    from techradar.briefing.compose import BriefingResult

    session = _patch(monkeypatch)
    order: list[str] = []

    async def fake_due(*_a, **_kw) -> bool:
        order.append("due")
        return True

    async def fake_plan(s, now):
        assert s is session
        order.append("plan")
        return ["📰 Radar (10–15 min)", "🎓 GATE: os (45 min)"]

    async def fake_run(s, **kw):
        assert s is session
        order.append("briefing")
        assert kw["owner_chat_id"] == 42 and kw["at_time"] == time(6, 30)
        assert kw["grace_s"] == 21600
        assert kw["now"].utcoffset().total_seconds() == 19800  # local time, not UTC
        assert kw["plan_lines"] == ["📰 Radar (10–15 min)", "🎓 GATE: os (45 min)"]
        return BriefingResult(briefing_id=7, messages_sent=1, items_count=2)

    async def fake_checkin(s, owner_chat_id, now):
        assert s is session and owner_chat_id == 42
        assert now.utcoffset().total_seconds() == 19800
        order.append("checkin")
        return True

    monkeypatch.setattr(tasks, "is_briefing_due", fake_due)
    monkeypatch.setattr(tasks, "plan_for_today", fake_plan)
    monkeypatch.setattr(tasks, "run_briefing", fake_run)
    monkeypatch.setattr(tasks, "after_briefing", fake_checkin)

    await tasks.briefing_job()
    assert order == ["due", "plan", "briefing", "checkin"]
    session.commit.assert_awaited_once()


async def test_briefing_job_skips_plan_and_checkin_when_not_due(
    monkeypatch: pytest.MonkeyPatch,
):
    session = _patch(monkeypatch)
    due = AsyncMock(return_value=False)
    plan = AsyncMock()
    run = AsyncMock()
    checkin = AsyncMock()
    monkeypatch.setattr(tasks, "is_briefing_due", due)
    monkeypatch.setattr(tasks, "plan_for_today", plan)
    monkeypatch.setattr(tasks, "run_briefing", run)
    monkeypatch.setattr(tasks, "after_briefing", checkin)

    await tasks.briefing_job()
    due.assert_awaited_once()
    plan.assert_not_awaited()
    run.assert_not_awaited()
    checkin.assert_not_awaited()
    session.commit.assert_not_awaited()


async def test_briefing_job_skips_checkin_when_run_briefing_skips(
    monkeypatch: pytest.MonkeyPatch,
):
    from techradar.briefing.compose import BriefingResult

    session = _patch(monkeypatch)
    monkeypatch.setattr(tasks, "is_briefing_due", AsyncMock(return_value=True))
    monkeypatch.setattr(tasks, "plan_for_today", AsyncMock(return_value=["line 1"]))
    monkeypatch.setattr(
        tasks, "run_briefing", AsyncMock(return_value=BriefingResult(skipped_reason="not_due"))
    )
    checkin = AsyncMock()
    monkeypatch.setattr(tasks, "after_briefing", checkin)

    await tasks.briefing_job()
    checkin.assert_not_awaited()
    session.commit.assert_awaited_once()


async def test_save_take_job_saves_and_confirms(monkeypatch: pytest.MonkeyPatch):
    session = _patch(monkeypatch)
    monkeypatch.setattr(tasks, "save_take", AsyncMock(return_value="saved"))
    send = AsyncMock()
    monkeypatch.setattr(tasks, "enqueue_message", send)
    await tasks.save_take_job(briefing_id=3, text="Rates will fall")
    assert send.await_args.kwargs["text"] == "Saved your take."
    assert send.await_args.kwargs["chat_id"] == 42
    session.commit.assert_awaited_once()
    assert app.tasks["save_take"] is tasks.save_take_job


def test_make_mcqs_job_is_nightly_on_the_llm_queue():
    job = tasks.make_mcqs_job
    assert job.name == "make_mcqs_job" and job.queue == "llm" and job.queueing_lock
    assert app.tasks["make_mcqs_job"] is job


async def test_make_mcqs_job_runs_and_commits(monkeypatch: pytest.MonkeyPatch):
    session = _patch(monkeypatch)
    run = AsyncMock()
    monkeypatch.setattr(tasks, "run_make_mcqs", run)
    monkeypatch.setattr(tasks, "_completer", lambda: "completer")
    await tasks.make_mcqs_job()
    assert run.await_args.args[1] == "completer"
    session.commit.assert_awaited_once()


def test_quiz_cards_and_mistakes_jobs_are_declared():
    assert tasks.quiz_job.name == "quiz" and tasks.quiz_job.queue == "io"
    assert tasks.cards_job.name == "cards" and tasks.cards_job.queue == "io"
    page = tasks.mistakes_page_job
    assert page.name == "mistakes_page" and page.queueing_lock
    for name in ("quiz", "cards", "mistakes_page"):
        assert name in app.tasks


async def test_quiz_and_cards_jobs_pass_the_daily_limits(monkeypatch: pytest.MonkeyPatch):
    session = _patch(monkeypatch)
    monkeypatch.setattr(
        tasks,
        "_get_settings",
        lambda: SimpleNamespace(
            tz="Asia/Kolkata",
            telegram_owner_chat_id=42,
            daily_new_cards=10,
            daily_reviews=40,
        ),
    )
    quiz, cards = AsyncMock(), AsyncMock()
    monkeypatch.setattr(tasks, "run_quiz", quiz)
    monkeypatch.setattr(tasks, "run_cards", cards)
    await tasks.quiz_job()
    await tasks.cards_job()
    assert quiz.await_args.kwargs["limit"] == 10 and quiz.await_args.kwargs["owner_chat_id"] == 42
    assert (
        cards.await_args.kwargs["new_limit"] == 10 and cards.await_args.kwargs["review_limit"] == 40
    )
    assert session.commit.await_count == 2


async def test_make_chapter_cards_job_runs_and_commits(monkeypatch: pytest.MonkeyPatch):
    session = _patch(monkeypatch)
    run = AsyncMock()
    monkeypatch.setattr(tasks, "run_make_chapter_cards", run)
    monkeypatch.setattr(tasks, "_completer", lambda: "completer")
    await tasks.make_chapter_cards_job(chapter_id=11)
    assert run.await_args.args[1:3] == ("completer", 11)
    assert run.await_args.kwargs["owner_chat_id"] == 42
    assert tasks.make_chapter_cards_job.queue == "llm"
    session.commit.assert_awaited_once()


def test_grammar_vocab_jobs_run_at_0545_ist_on_the_llm_queue():
    for job in (tasks.grammar_job, tasks.vocab_job):
        assert job.queue == "llm" and job.queueing_lock
    assert tasks.grammar_set_job.name == "grammar_set" and tasks.grammar_set_job.queue == "io"


async def test_grammar_and_vocab_jobs_run_and_commit(monkeypatch: pytest.MonkeyPatch):
    session = _patch(monkeypatch)
    grammar, vocab = AsyncMock(), AsyncMock()
    monkeypatch.setattr(tasks, "run_grammar", grammar)
    monkeypatch.setattr(tasks, "run_vocab", vocab)
    monkeypatch.setattr(tasks, "_completer", lambda: "completer")
    await tasks.grammar_job()
    await tasks.vocab_job()
    assert grammar.await_args.kwargs["limit"] == 10 and vocab.await_args.kwargs["limit"] == 5
    assert session.commit.await_count == 2


async def test_exam_poll_job_alerts_only_when_events_arrive(monkeypatch: pytest.MonkeyPatch):
    session = _patch(monkeypatch)
    run = AsyncMock()
    monkeypatch.setattr(tasks, "run_exam_poll", run)
    assert tasks.exam_poll_job.queue == "io" and tasks.exam_poll_job.queueing_lock
    await tasks.exam_poll_job()  # no changedetection client yet: nothing to poll
    run.assert_not_awaited()
    event = SimpleNamespace(watch_uuid="u")
    monkeypatch.setattr(tasks, "_exam_change_events", AsyncMock(return_value=[event]))
    await tasks.exam_poll_job()
    assert run.await_args.kwargs["events"] == [event]
    assert run.await_args.kwargs["owner_chat_id"] == 42
    session.commit.assert_awaited_once()


async def test_capsule_job_writes_last_months_capsule(monkeypatch: pytest.MonkeyPatch):
    from datetime import date

    session = _patch(monkeypatch)
    run = AsyncMock()
    monkeypatch.setattr(tasks, "run_capsule", run)
    monkeypatch.setattr(tasks, "month_start", lambda _d: date(2026, 11, 1))
    await tasks.capsule_job()
    assert run.await_args.args[2] == date(2026, 11, 1)
    assert run.await_args.kwargs["owner_chat_id"] == 42
    assert tasks.capsule_job.queueing_lock
    session.commit.assert_awaited_once()


async def test_fact_changes_job_passes_labels_and_owner(monkeypatch: pytest.MonkeyPatch):
    session = _patch(monkeypatch)
    run = AsyncMock()
    monkeypatch.setattr(tasks, "run_fact_changes", run)
    await tasks.fact_changes_job()
    assert str(run.await_args.args[1]) == "infra/facts/subjects.yaml"
    assert run.await_args.kwargs["owner_chat_id"] == 42
    assert tasks.fact_changes_job.queue == "io" and tasks.fact_changes_job.queueing_lock
    session.commit.assert_awaited_once()
