"""Procrastinate task definitions for pipeline processing and retention."""

import asyncio
import logging
import time
from datetime import UTC, date, datetime, timedelta
from datetime import time as day_time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import yaml
from procrastinate import RetryStrategy
from procrastinate import exceptions as procrastinate_exceptions
from sqlalchemy import select

from techradar.alerts.watcher import ChangeEvent, run_exam_poll
from techradar.bot.intake import MAX_LINK_CHARS, NOT_AVAILABLE_REPLY
from techradar.briefing.capsule import month_start, run_capsule
from techradar.briefing.compose import is_briefing_due, run_briefing
from techradar.briefing.takes import save_take
from techradar.db.engine import make_session_factory
from techradar.db.models import Answer as AnswerModel
from techradar.db.models import LibraryChapter
from techradar.english.grammar_check import LanguageToolClient
from techradar.english.jobs import (
    run_essay_prompt,
    run_essay_reply,
    run_polish,
    run_reading_quiz,
    run_reflection_prompt,
)
from techradar.english.reflection import save_reflection
from techradar.exams.final30 import run_formula_sheets
from techradar.exams.inbox import csv_handler, exam_official_domains, run_csv_inbox
from techradar.exams.mock_intake import MOCK_FILE_REPLIES, collect_mock_results, take_mock_file
from techradar.exams.pyq_intake import PYQ_RECORDS_DIR, collect_pyq_results, queue_gate_papers
from techradar.exams.sources import enqueue_sources_digest, run_suggest_topic_sources
from techradar.exams.syllabus import sync_syllabus
from techradar.feedback.edits import record_vault_edits
from techradar.feedback.jobs import run_nightly_patterns
from techradar.feedback.pairs import run_pair
from techradar.feedback.report import run_weekly_report
from techradar.feedback.search_tuning import run_tune_books
from techradar.fetcher.owner import OWNER_FILE_REPLIES, intake_link, take_owner_file
from techradar.group.store import run_group_gd_topic, run_group_leaderboard, run_group_quiz
from techradar.intake.mock_files import MOCK_DIR
from techradar.jarvis.greeting import run_prepare_greeting
from techradar.jarvis.memory import cleanup_jarvis, run_remember
from techradar.jarvis.slow import DELIVER_AFTER_S, run_deliver, run_slow
from techradar.jarvis.turn import TurnDeps, run_turn
from techradar.library.inbox import load_limits, plan_library_intake
from techradar.library.index import index_library_chapter
from techradar.library.jobs import collect_bulk_results, plan_doc, resume_all
from techradar.library.quarantine import purge_deleted_held_docs
from techradar.library.summaries import summarize_doc
from techradar.llm.litellm import LiteLLMCompleter, LiteLLMEmbedder
from techradar.llm.roles import Role
from techradar.messaging.outbox import enqueue_message
from techradar.night.chains import run_chains
from techradar.night.deep_dive import run_deep_dive
from techradar.night.glossary import run_glossary
from techradar.night.know_yourself import run_know_yourself
from techradar.night.timelines import run_timelines
from techradar.night.window import in_night_window, next_window_start, night_only
from techradar.ops.alerts import alert_on_failure
from techradar.ops.gpu import free_gpu
from techradar.ops.health import read_backup_status, run_health_checks
from techradar.ops.status import check_disk_live, check_ollama_live
from techradar.pipeline.process import PipelineDeps, collect_results, process_new_items
from techradar.pipeline.retention import cleanup_retention
from techradar.pipeline.writer import slugify
from techradar.planner.checkin import after_briefing
from techradar.planner.plan import plan_for_today
from techradar.planner.progress import run_weekly_review
from techradar.planner.sessions import close_stale_sessions, local_date
from techradar.practice.chapter_cards import run_make_chapter_cards
from techradar.practice.flashcards import run_cards
from techradar.practice.grammar import run_grammar, run_grammar_set
from techradar.practice.mcq import run_make_mcqs
from techradar.practice.mistakes import run_mistakes_page
from techradar.practice.quiz import run_quiz
from techradar.practice.supersede import run_fact_changes
from techradar.practice.vocab import run_vocab
from techradar.profile.mastery import compute_mastery
from techradar.profile.style import mode_of_doc
from techradar.rag.answer import answer_question
from techradar.rag.indexer import (
    IndexDeps,
    collect_clipping_results,
    plan_clipping_jobs,
    scan_vault,
    sync_index,
)
from techradar.rag.rerank import CrossEncoderReranker, LexicalFallbackReranker, Reranker
from techradar.rag.retrieve import RagDeps, retrieve
from techradar.security.urls import load_allowlist
from techradar.settings import Settings, get_settings
from techradar.vault.frontmatter import SKILL_STATUSES, set_skill_status
from techradar.voice.engines import NOT_SET_UP_TEXT as VOICE_UNAVAILABLE_REPLY
from techradar.voice.engines import EnginesNotApproved, load_engines
from techradar.voice.practice_time import run_english_reminder
from techradar.voice.retention import cleanup_voice, mark_voice_unavailable
from techradar.worker.app import app
from techradar.worker.ask_flow import run_ask, run_night_ask, run_web_ask, valid_ask_args
from techradar.worker.live_roles import live_roles
from techradar.worker.names import (
    ANALYSE_VOICE,
    CARDS,
    CLEANUP_JARVIS,
    CLEANUP_VOICE,
    ESSAY_REPLY,
    FACT_CHECK,
    GRAMMAR_SET,
    JARVIS_DELIVER,
    JARVIS_QUEUE,
    JARVIS_REMEMBER,
    JARVIS_SLOW,
    JARVIS_TURN,
    JARVIS_VOICE_TURN,
    MAKE_CHAPTER_CARDS,
    MISTAKES_PAGE,
    NIGHT_QUEUE,
    OWNER_FILE,
    OWNER_LINK,
    OWNER_MOCK,
    POLISH,
    PREDICTIONS_SYNC,
    QUIZ,
    REFLECTION_SAVE,
    SAVE_CHECK,
    SAVE_TAKE,
    SET_SKILL_STATUS,
    VOICE_QUEUE,
)
from techradar.world.econ import collect_official, load_official_domains
from techradar.world.factcheck import run_check, save_check
from techradar.world.predictions import run_prediction_reminder, sync_predictions_vault

logger = logging.getLogger(__name__)


def _get_settings() -> Settings:
    try:
        return get_settings()
    except Exception:
        return Settings(telegram_owner_chat_id=1)


def get_pipeline_deps() -> PipelineDeps:
    """Build default pipeline dependencies from system settings and local models."""
    settings = _get_settings()
    roles = live_roles()
    completer = LiteLLMCompleter(roles, "http://ollama:11434")
    embedder = LiteLLMEmbedder(roles, "http://ollama:11434")
    session_factory = make_session_factory("app", settings)

    allowlist_path = Path("infra/squid/allowlist.txt")
    allowed = (
        frozenset(
            line.strip().lstrip(".")
            for line in allowlist_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        )
        if allowlist_path.exists()
        else frozenset()
    )

    official_path = Path("infra/sources/official_domains.txt")
    official = (
        frozenset(
            line.strip().lstrip(".")
            for line in official_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        )
        if official_path.exists()
        else frozenset()
    )

    return PipelineDeps(
        session_factory=session_factory,
        completer=completer,
        embedder=embedder,
        settings=settings,
        vault_root=settings.data_dir / "vault",
        clean_dir=settings.data_dir / "clean",
        jobs_dir=settings.data_dir / "parse-jobs",
        raw_dir=settings.data_dir / "raw",
        allowed=allowed,
        official=official,
    )


@app.task(queue="llm", lock="pipeline")
@alert_on_failure("collect_and_process")  # Phase 5
async def collect_and_process() -> None:
    """Collect parser outputs and process unindexed items."""
    deps = get_pipeline_deps()
    await collect_results(deps)
    await process_new_items(deps)


@app.task(queue="io")
@alert_on_failure("retention")  # Phase 5
async def retention() -> None:
    """Run periodic retention cleanup."""
    deps = get_pipeline_deps()
    await cleanup_retention(deps, datetime.now(UTC))


def get_index_deps() -> IndexDeps:
    """Build default RAG index dependencies from settings and embedder."""
    settings = _get_settings()
    roles = live_roles()
    embedder = LiteLLMEmbedder(roles, "http://ollama:11434")
    session_factory = make_session_factory("app", settings)

    return IndexDeps(
        session_factory=session_factory,
        embedder=embedder,
        vault_root=settings.data_dir / "vault",
        library_dir=settings.data_dir / "library",
        library_inbox=settings.data_dir / "library-inbox",
        raw_dir=settings.data_dir / "raw",
        jobs_dir=settings.data_dir / "parse-jobs",
        clean_dir=settings.data_dir / "clean",
        skip=settings.index_skip,
    )


LIMITS_PATHS = (Path("/infra/intake/limits.yaml"), Path("infra/intake/limits.yaml"))


async def _queue_doc(doc_id: int) -> None:
    """Hand a freshly stored library doc to the `bulk` queue."""
    await plan_doc_job.defer_async(doc_id=doc_id)


async def intake_library(settings: Settings, deps: IndexDeps) -> list[int]:
    """Take settled files from the library and pack inboxes into the library."""
    limits_path = next((p for p in LIMITS_PATHS if p.exists()), LIMITS_PATHS[0])
    session_factory = deps.session_factory
    async with session_factory() as session:

        async def send(text: str) -> None:
            await enqueue_message(
                session,
                chat_id=settings.telegram_owner_chat_id,
                text=text,
                purpose="library_intake",
            )

        ids = await plan_library_intake(
            session,
            [
                (deps.library_inbox, "library"),
                (settings.data_dir / "library-uploads", "library"),
                (settings.library_packs_dir, "pack"),
            ],
            deps.library_dir,
            time.time(),
            load_limits(limits_path),
            queue_doc=_queue_doc,
            send=send,
        )
        await session.commit()
    return ids


@app.periodic(cron="*/10 * * * *")
@app.task(queue="io")
@alert_on_failure("index_sync")  # Phase 5
async def index_sync(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """Run periodic vault and library indexing."""
    settings = _get_settings()
    deps = get_index_deps()
    try:
        await intake_library(settings, deps)
    except Exception:  # intake must never stop vault indexing
        logger.exception("library intake failed; vault indexing continues")
    scanned = scan_vault(deps.vault_root, skip=deps.skip)
    plan_clipping_jobs(deps.vault_root, scanned, deps.raw_dir, deps.jobs_dir)
    await collect_clipping_results(deps)
    await sync_index(deps)


def get_rag_deps() -> RagDeps:
    """Build default RAG dependencies for question answering."""
    settings = _get_settings()
    roles = live_roles()
    completer = LiteLLMCompleter(roles, "http://ollama:11434")
    embedder = LiteLLMEmbedder(roles, "http://ollama:11434")
    ro_session_factory = make_session_factory("ro", settings)
    reranker: Reranker
    if settings.reranker_path.exists():
        reranker = CrossEncoderReranker(settings.reranker_path, settings.reranker_device)
    else:
        logger.warning(
            "Reranker weights missing at %s; using LexicalFallbackReranker",
            settings.reranker_path,
        )
        reranker = LexicalFallbackReranker()

    return RagDeps(
        ro_session_factory=ro_session_factory,
        completer=completer,
        embedder=embedder,
        reranker=reranker,
        settings=settings,
    )


@app.task(queue="llm", lock="ask", name="ask")
async def ask_job(
    question: str,
    chat_id: int | None = None,
    answer_id: int | None = None,
    doc_id: int | None = None,
    verified_only: bool = False,
) -> None:
    """Answer a question (of one book when doc_id is set).

    From Telegram (`chat_id`): enqueue the reply to the outbox; a hard question is deferred to
    `ask_night` (owner chat only). From the web (`answer_id`, Phase 4): fill in the pending
    answers row the API created; the web polls it. See worker/ask_flow.py.
    """
    settings = _get_settings()
    if answer_id is not None:
        await run_web_ask(
            question,
            answer_id=answer_id,
            doc_id=doc_id,
            verified_only=verified_only,
            deps=get_rag_deps(),
            session_factory=make_session_factory("app", settings),
        )
        return
    if chat_id is None:
        logger.warning("ask job dropped: neither a chat nor an answer row")
        return
    await run_ask(
        question,
        chat_id=chat_id,
        doc_id=doc_id,
        deps=get_rag_deps(),
        session_factory=make_session_factory("app", settings),
        owner_chat_id=settings.telegram_owner_chat_id,
        defer_night=_defer_ask_night,
        after_answered=_defer_pair,
    )


async def _defer_ask_night(question: str, doc_id: int | None) -> None:
    """Queue `ask_night` for the next night window (at once when the window is open).

    The job carries only the question and the book: the owner chat comes from settings there.
    """
    settings = _get_settings()
    start, end = (
        day_time.fromisoformat(settings.night_start),
        day_time.fromisoformat(settings.night_end),
    )
    now = datetime.now(UTC).astimezone(ZoneInfo(settings.tz))
    options: dict[str, object] = {}
    if not in_night_window(now, start, end):
        options["schedule_at"] = next_window_start(now, start)
    await ask_night.configure(**options).defer_async(question=question, doc_id=doc_id)


@app.task(queue=NIGHT_QUEUE, lock="ask", name="ask_night")
@night_only(task_name="ask_night")
async def ask_night(question: str, doc_id: int | None = None) -> None:
    """Answer a deferred hard question with the night model and send it to the owner chat."""
    settings = _get_settings()
    await run_night_ask(
        question,
        doc_id=doc_id,
        deps=get_rag_deps(),
        session_factory=make_session_factory("app", settings),
        owner_chat_id=settings.telegram_owner_chat_id,
    )


@app.task(queue="llm", lock="ask", name="save_answer")
async def save_answer_job(answer_id: int) -> None:
    """Save answered Q&A to vault wiki/answers/YYYY/MM/<slug>.md and confirm via outbox."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        ans = await session.get(AnswerModel, answer_id)
        if not ans:
            return

        now = datetime.now(UTC)
        slug = slugify(ans.question[:60]) or f"answer-{answer_id}"
        rel_path = f"wiki/answers/{now.strftime('%Y/%m')}/{slug}.md"
        dest = settings.data_dir / "vault" / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)

        citation_paths = [
            c["doc_path"] for c in (ans.citations or []) if isinstance(c, dict) and "doc_path" in c
        ]
        fm = {
            "kind": "answer",
            "generated": True,
            "question": ans.question,
            "citations": citation_paths,
            "date": now.strftime("%Y-%m-%d"),
        }
        content = f"---\n{yaml.dump(fm, sort_keys=False)}---\n\n{ans.text}\n"
        dest.write_text(content, encoding="utf-8")

        ans.saved_path = rel_path
        await enqueue_message(
            session,
            chat_id=settings.telegram_owner_chat_id,
            text=f"Saved: {rel_path}",
            purpose="answer_saved",
            ref_id=answer_id,
        )
        await session.commit()


# --- bulk queue (Phase 2c Task 4) -------------------------------------------------
# Served by the `worker-bulk` container (`--queues=bulk`). That worker has no start hook:
# `resume_bulk_job` runs every 5 minutes and re-queues work lost to a restart, so a restarted
# worker-bulk heals itself within 5 minutes without any extra wiring. The two periodic jobs
# share one execution `lock` (they touch the same rows) and each has its own `queueing_lock`:
# while one is waiting in the queue, the next tick is skipped instead of piling up.
# worker-bulk has no network to ollama, so it never embeds: once a doc's chapters are
# committed it defers `index_library_chapters_job` on the `llm` queue (see `_queue_index`).


async def _queue_index(doc_id: int) -> None:
    """Hand a doc whose chapters were just built to the `llm` queue for indexing."""
    try:
        await index_library_chapters_job.configure(
            lock=f"index_library_{doc_id}", queueing_lock=f"index_library_{doc_id}"
        ).defer_async(doc_id=doc_id)
    except procrastinate_exceptions.AlreadyEnqueued:
        logger.info("indexing of library doc %d is already queued", doc_id)


@app.task(queue="bulk", name="plan_doc_job")
async def plan_doc_job(doc_id: int) -> None:
    """Turn one queued library doc into its first parse job (probe/full/media)."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        await plan_doc(
            session,
            doc_id,
            jobs_dir=settings.data_dir / "parse-jobs",
            library_dir=settings.data_dir / "library",
            owner_chat_id=settings.telegram_owner_chat_id,
        )  # commits the status before it writes the job file


@app.periodic(cron="* * * * *")
@app.task(
    queue="bulk",
    lock="bulk_collect",
    queueing_lock="collect_bulk_results_queued",
    name="collect_bulk_results_job",
)
@alert_on_failure("collect_bulk_results_job")  # Phase 5
async def collect_bulk_results_job(
    timestamp: int | None = None,
) -> None:  # periodic: gets timestamp=
    """Apply finished library parse results (probe, parts, whole docs)."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        counts = await collect_bulk_results(
            session,
            clean_dir=settings.data_dir / "clean",
            jobs_dir=settings.data_dir / "parse-jobs",
            library_dir=settings.data_dir / "library",
            part_pages=settings.library_part_pages,
            owner_chat_id=settings.telegram_owner_chat_id,
            on_chapters_ready=_queue_index,
        )
    if counts["handled"] or counts["errors"]:
        logger.info("bulk results handled: %s", counts)


@app.periodic(cron="*/5 * * * *")
@app.task(
    queue="bulk",
    lock="bulk_collect",
    queueing_lock="resume_bulk_queued",
    name="resume_bulk_job",
)
@alert_on_failure("resume_bulk_job")  # Phase 5
async def resume_bulk_job(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """Re-queue lost parse jobs of every stuck library doc (queued or processing).

    Also removes held docs the owner deleted with /quarantine or retention expired: their
    originals and rows (purge_deleted_held_docs). The bot has no library mount, so this
    worker (rw on /data/library) does it.
    """
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        resumed = await resume_all(
            session,
            jobs_dir=settings.data_dir / "parse-jobs",
            library_dir=settings.data_dir / "library",
            clean_dir=settings.data_dir / "clean",
            part_pages=settings.library_part_pages,
            owner_chat_id=settings.telegram_owner_chat_id,
            on_chapters_ready=_queue_index,
        )  # commits per doc
        purged = await purge_deleted_held_docs(session, library_dir=settings.data_dir / "library")
        await session.commit()
    if purged:
        logger.info("removed %d deleted or expired held library docs", len(purged))
    if any(resumed.values()):
        logger.info("bulk resume re-queued parts: %s", resumed)


# --- indexing (Phase 2c Task 6 wiring) ---------------------------------------------
# Queue `llm`: it needs the embedder on ollama. One run per doc (lock and queueing lock are
# set when `_queue_index` defers it). After the chapters are indexed it defers the summaries,
# which send the owner's "Ready" message; this job tells the owner nothing.


@app.task(
    queue="llm",
    name="index_library_chapters_job",
    retry=RetryStrategy(max_attempts=4, wait=300),  # an embedder outage is retried, not lost
)
async def index_library_chapters_job(doc_id: int) -> None:
    """Index every chapter of a doc into `chunks`, then queue its summaries."""
    deps = get_index_deps()
    async with deps.session_factory() as session:
        chapter_ids = (
            (
                await session.execute(
                    select(LibraryChapter.id)
                    .where(LibraryChapter.doc_id == doc_id)
                    .order_by(LibraryChapter.ordinal)
                )
            )
            .scalars()
            .all()
        )
    indexed = 0
    for chapter_id in chapter_ids:
        n = await index_library_chapter(deps, chapter_id)
        if n == 0:
            logger.warning("library doc %d chapter %d indexed 0 chunks", doc_id, chapter_id)
        indexed += n
    logger.info(
        "indexed library doc %d: %d chunks in %d chapters", doc_id, indexed, len(chapter_ids)
    )
    await _queue_summaries(doc_id)


# --- summaries (Phase 2c Task 7) ---------------------------------------------------
# One shared execution lock (`SUMMARIZE_LOCK`) keeps two books from ever overlapping on the
# local GPU even if worker concurrency > 1, while a per-doc `queueing_lock` (`summ:<doc id>`)
# still lets multiple books queue at once and prevents duplicate jobs for the same doc.
# The job works only inside the night window: it asks before each chapter, and when the window
# closes (or a chapter failed and is due another try) it queues itself for the next window.

SUMMARIZE_LOCK = "summarize_chapters"


async def _queue_summaries(doc_id: int, *, when: datetime | None = None) -> None:
    """Defer the summarize job for one doc: shared execution lock, per-doc queueing lock."""
    options: dict[str, object] = {
        "lock": SUMMARIZE_LOCK,
        "queueing_lock": f"summ:{doc_id}",
    }
    if when is not None:
        options["schedule_at"] = when
    try:
        await summarize_chapters_job.configure(**options).defer_async(doc_id=doc_id)
    except procrastinate_exceptions.AlreadyEnqueued:
        logger.info("summaries of library doc %d are already queued", doc_id)


async def _defer_summaries(when: datetime, kwargs: dict[str, Any]) -> None:
    """`night_only`'s deferral outside the window: same job, same arguments and locks."""
    await _queue_summaries(int(kwargs["doc_id"]), when=when)


@app.task(queue=NIGHT_QUEUE, lock=SUMMARIZE_LOCK, name="summarize_chapters_job")
@night_only(task_name="summarize_chapters_job", defer=_defer_summaries)
async def summarize_chapters_job(doc_id: int) -> None:
    """Summarise a doc's chapters into the vault, then make it ready (night window only)."""
    settings = _get_settings()
    start, end = (
        day_time.fromisoformat(settings.night_start),
        day_time.fromisoformat(settings.night_end),
    )
    zone = ZoneInfo(settings.tz)

    def in_window() -> bool:
        return in_night_window(datetime.now(UTC).astimezone(zone), start, end)

    roles = live_roles()
    completer = LiteLLMCompleter(roles, "http://ollama:11434")
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        counts = await summarize_doc(
            session,
            completer,
            doc_id,
            vault_root=settings.data_dir / "vault",
            library_dir=settings.data_dir / "library",
            owner_chat_id=settings.telegram_owner_chat_id,
            in_window=in_window,
        )
    logger.info("summaries for doc %d: %s", doc_id, counts)
    if counts.get("more"):
        # the window closed, or a chapter failed and gets another try: next window start
        await _queue_summaries(
            doc_id, when=next_window_start(datetime.now(UTC).astimezone(zone), start)
        )


# --- Phase 5 ---------------------------------------------------------------------
# Planner, progress and reliability. Jobs never fall back to the Mac (D19): when the server
# is off they wait, and the next tick catches up once. Every body below is idempotent.


@app.periodic(cron="0 * * * *")
@app.task(
    queue="io",
    lock="close_stale_sessions",
    queueing_lock="close_stale_sessions_queued",
    name="close_stale_sessions_job",
)
@alert_on_failure("close_stale_sessions_job")
async def close_stale_sessions_job(
    timestamp: int | None = None,
) -> None:  # periodic: gets timestamp=
    """Close study sessions left running for more than 4 hours (the owner forgot /stop)."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        closed = await close_stale_sessions(session, datetime.now(UTC))
        await session.commit()
    if closed:
        logger.info("auto-closed %d stale study sessions", closed)


# Sundays at 19:00 India time. Procrastinate reads cron in UTC: 13:30 UTC is 19:00 IST.
# A missed Sunday is not repeated later (one review per week, see `run_weekly_review`).
@app.periodic(cron="30 13 * * 0")
@app.task(
    queue="io",
    lock="weekly_review",
    queueing_lock="weekly_review_queued",
    name="weekly_review_job",
)
@alert_on_failure("weekly_review_job")
async def weekly_review_job(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """Write this week's review page into the vault and send the owner a summary."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        await run_weekly_review(
            session,
            local_date(datetime.now(UTC)),
            owner_chat_id=settings.telegram_owner_chat_id,
            vault_root=settings.data_dir / "vault",
        )
        await session.commit()


# Hourly. Reads the backup status file the backup script writes into `data/status/` (the
# worker needs `./data/status` mounted read-only: compose.yaml, left for the owner). A missing
# file counts as "backup has not succeeded", so the alert also tells the owner the mount is
# missing. Alerts are de-duplicated per problem for 6 hours, so downtime sends nothing twice.
@app.periodic(cron="5 * * * *")
@app.task(
    queue="io",
    lock="health",
    queueing_lock="health_queued",
    name="health_job",
)
@alert_on_failure("health_job")
async def health_job(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """Check disk, fetching, backup and Ollama; alert the owner about each problem."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    ollama_ok = await check_ollama_live() is not None
    async with session_factory() as session:
        await run_health_checks(
            session,
            now=datetime.now(UTC),
            owner_chat_id=settings.telegram_owner_chat_id,
            disk_free_pct=check_disk_live(settings.data_dir),
            ollama_ok=ollama_ok,
            backup_status=read_backup_status(settings.data_dir / "status" / "backup.json"),
        )
        await session.commit()


@app.task(queue="io", name=SET_SKILL_STATUS)
@alert_on_failure("set_skill_status_job")
async def set_skill_status_job(
    name: str,
    status: str,
    today_iso: str | None = None,
) -> str:
    """Update a skill page's YAML frontmatter in the vault and report via outbox.

    Deferred from the Telegram `/skill` command so the internet-adjacent `bot`
    container never needs `data/vault` mounted (SEC-26).
    """
    settings = _get_settings()
    cleaned_name = name.strip()[:80]
    norm_status = status.strip().lower()
    if not cleaned_name:
        reply = "Use /skill <name> <status>, with status not_started, learning or built."
    elif norm_status not in SKILL_STATUSES:
        reply = "Status must be not_started, learning or built."
    else:
        try:
            today = date.fromisoformat(today_iso) if today_iso else local_date(datetime.now(UTC))
        except ValueError:
            today = local_date(datetime.now(UTC))
        vault_root = settings.data_dir / "vault"
        skills_dir = vault_root / "skills"
        if vault_root.is_symlink() or skills_dir.is_symlink():
            reply = f"No skill page called {cleaned_name}."
        else:
            reply = await set_skill_status(vault_root, cleaned_name, norm_status, today)

    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        await enqueue_message(
            session,
            chat_id=settings.telegram_owner_chat_id,
            text=reply,
            purpose="skill_update",
        )
        await session.commit()
    return reply


# --- Phase 8: exams ---------------------------------------------------------------
# Jobs of the exam tools (plans/2026-11-07-techradar-phase8-exams.md). Each one opens its own
# session; the exams modules take the session and the time and never open one themselves.


@app.periodic(cron="30 3 * * *")
@app.task(queue="io", queueing_lock="syllabus_sync_queued", name="syllabus_sync_job")
async def syllabus_sync_job(timestamp: int | None = None) -> None:
    """Daily: read `syllabus/**/*.md` from the vault into `syllabus_topics` (Task 1).

    A periodic job is always called with `timestamp=` (procrastinate adds it), so every
    periodic job of this block takes it.
    """
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        topics = await sync_syllabus(session, settings.data_dir / "vault")
        await session.commit()
    logger.info("syllabus sync: %d topics", topics)


def _exam_models() -> tuple[LiteLLMCompleter, LiteLLMEmbedder]:
    """The local worker/checker models and the embedder (never a cloud model)."""
    roles = live_roles()
    return LiteLLMCompleter(roles, "http://ollama:11434"), LiteLLMEmbedder(
        roles, "http://ollama:11434"
    )


# Nightly at 20:00 UTC = 01:30 in Asia/Kolkata, inside the night window (01:00-05:00); outside
# it `night_only` queues the job for the next window start instead of running it.
@app.periodic(cron="0 20 * * *")
@app.task(
    queue=NIGHT_QUEUE, queueing_lock="suggest_sources_queued", name="suggest_topic_sources_job"
)
@night_only(task_name="suggest_topic_sources_job")
async def suggest_topic_sources_job(timestamp: int | None = None) -> None:
    """Nightly: pick syllabus topics for unlinked library chapters (Task 2b).

    A past-paper tag the owner already confirmed links at once; a model's chapter pick stays
    `suggested` until the owner presses Keep in the Sunday digest (`srcok:<id>`).
    """
    settings = _get_settings()
    completer, embedder = _exam_models()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        created = await run_suggest_topic_sources(
            session,
            embedder,
            completer,
            now=datetime.now(UTC),
            vault_root=settings.data_dir / "vault",
        )
        await session.commit()
    logger.info("topic sources: %d new", created)


# Sundays 12:45 UTC = 18:15 in Asia/Kolkata.
@app.periodic(cron="45 12 * * 0")
@app.task(queue="io", queueing_lock="sources_digest_queued", name="sources_digest_job")
async def sources_digest_job(timestamp: int | None = None) -> None:
    """Sundays 18:15: ask the owner to confirm up to 10 suggested sources (Task 2b)."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        sent = await enqueue_sources_digest(session, settings.telegram_owner_chat_id)
        await session.commit()
    logger.info("sources digest: %d suggestions queued", sent)


# Nightly at 20:30 UTC = 02:00 in Asia/Kolkata, inside the night window.
@app.periodic(cron="30 20 * * *")
@app.task(queue=NIGHT_QUEUE, queueing_lock="formula_sheets_queued", name="formula_sheets_job")
@night_only(task_name="formula_sheets_job")
async def formula_sheets_job(timestamp: int | None = None) -> None:
    """Night: in the final 30 days of an exam, write a cited formula sheet per syllabus
    subject from the owner's own notes (Task 7). Does nothing without an exam date set.
    """
    settings = _get_settings()
    today = datetime.now(UTC).astimezone(ZoneInfo(settings.tz)).date()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        counts = await run_formula_sheets(
            session, get_rag_deps(), settings.data_dir / "vault", today
        )
    logger.info("formula sheets: %s", counts)


# --- Phase 3: briefing, practice, exam alerts -------------------------------------
# Every job is a thin wrapper: open a session, call the `run_*` function with the local `now`,
# commit. `procrastinate` cron runs in UTC; Asia/Kolkata is UTC+05:30 all year, so a local
# time is written here as its UTC cron with the local time in the comment. Each periodic job
# has its own `queueing_lock`, so a slow run is never joined by a pile of duplicates.


def _local_now() -> datetime:
    """Now in the owner's timezone (Asia/Kolkata by default)."""
    return datetime.now(ZoneInfo(_get_settings().tz))


def _read_domains(path: Path) -> frozenset[str]:
    """One domain per line; `#` lines and blanks skipped; a leading dot dropped."""
    if not path.exists():
        return frozenset()
    return frozenset(
        line.strip().lstrip(".")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    )


@app.periodic(cron="*/15 * * * *")
@app.task(queue="io", queueing_lock="briefing_queued", name="briefing_job")
async def briefing_job(timestamp: int | None = None) -> None:
    """Send today's briefing once, only inside its grace window (D17)."""
    settings = _get_settings()
    now = _local_now()
    at_time = day_time.fromisoformat(settings.briefing_time)
    async with make_session_factory("app", settings)() as session:
        if not await is_briefing_due(
            session, now=now, at_time=at_time, grace_s=settings.misfire_grace_s
        ):
            return
        plan_lines = await plan_for_today(session, now)
        result = await run_briefing(
            session,
            now=now,
            owner_chat_id=settings.telegram_owner_chat_id,
            official_domains=_read_domains(Path("infra/sources/official_domains.txt")),
            at_time=at_time,
            grace_s=settings.misfire_grace_s,
            plan_lines=plan_lines,
        )
        if result.briefing_id is not None:
            await after_briefing(session, settings.telegram_owner_chat_id, now)
        await session.commit()


@app.task(queue="io", name=SAVE_TAKE)
async def save_take_job(briefing_id: int, text: str) -> None:
    """Store one "My take" (database and monthly vault file) and confirm through the outbox."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        outcome = await save_take(
            session, settings.data_dir / "vault", briefing_id, text, _local_now()
        )
        await enqueue_message(
            session,
            chat_id=settings.telegram_owner_chat_id,
            text="Saved your take." if outcome == "saved" else "Keep it under 500 characters.",
            purpose="take_saved",
            ref_id=briefing_id,
        )
        await session.commit()


def _completer() -> LiteLLMCompleter:
    """The local models: worker and checker families come from infra/models/roles.yaml."""
    roles = live_roles()
    return LiteLLMCompleter(roles, "http://ollama:11434")


@app.periodic(cron="0 0 * * *")  # 05:30 Asia/Kolkata
@app.task(queue="llm", queueing_lock="make_mcqs_queued", name="make_mcqs_job")
async def make_mcqs_job(timestamp: int | None = None) -> None:
    """Write tonight's MCQs from verified facts and from chapters marked as read."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_make_mcqs(session, _completer(), now=_local_now())
        await session.commit()


@app.task(queue="io", name=QUIZ)
async def quiz_job() -> None:
    """/quiz: today's 10 MCQs, each with its A-D buttons, into the outbox."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_quiz(
            session, now=_local_now(), owner_chat_id=settings.telegram_owner_chat_id, limit=10
        )
        await session.commit()


@app.task(queue="io", name=CARDS)
async def cards_job() -> None:
    """/cards: the flashcards due, within the daily new and review limits (D39)."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_cards(
            session,
            now=_local_now(),
            owner_chat_id=settings.telegram_owner_chat_id,
            new_limit=settings.daily_new_cards,
            review_limit=settings.daily_reviews,
        )
        await session.commit()


@app.periodic(cron="30 12 * * 0")  # Sunday 18:00 Asia/Kolkata
@app.task(queue="io", queueing_lock="mistakes_page_queued", name=MISTAKES_PAGE)
async def mistakes_page_job(timestamp: int | None = None) -> None:
    """Rewrite the mistakes notebook page practice/mistakes.md in the vault."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_mistakes_page(session, now=_local_now(), vault_dir=settings.data_dir / "vault")


@app.task(queue="llm", name=MAKE_CHAPTER_CARDS)
async def make_chapter_cards_job(chapter_id: int) -> None:
    """Mark a chapter as read, make its quote-checked cards, tell the owner."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_make_chapter_cards(
            session,
            _completer(),
            chapter_id,
            _local_now(),
            owner_chat_id=settings.telegram_owner_chat_id,
        )
        await session.commit()


@app.periodic(cron="15 0 * * *")  # 05:45 Asia/Kolkata
@app.task(queue="llm", queueing_lock="grammar_queued", name="grammar_job")
async def grammar_job(timestamp: int | None = None) -> None:
    """Make today's 10 grammar items; each is kept only when the checker model agrees."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_grammar(session, _completer(), now=_local_now(), limit=10)
        await session.commit()


@app.periodic(cron="15 0 * * *")  # 05:45 Asia/Kolkata
@app.task(queue="llm", queueing_lock="vocab_queued", name="vocab_job")
async def vocab_job(timestamp: int | None = None) -> None:
    """Pick 5 new words from the last day's English text and make their cards.

    The default analyzer is pure Python; spaCy and wordfreq are not approved yet.
    """
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_vocab(session, _completer(), now=_local_now(), limit=5)
        await session.commit()


@app.task(queue="io", name=GRAMMAR_SET)
async def grammar_set_job() -> None:
    """/grammar: today's grammar set with its answer buttons, into the outbox."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_grammar_set(
            session,
            now=_local_now(),
            owner_chat_id=settings.telegram_owner_chat_id,
            limit=10,
        )
        await session.commit()


async def _exam_change_events(since: datetime) -> list[ChangeEvent]:
    """Pages that changed after `since`, from the changedetection service.

    Returns an empty list cleanly when the changedetection API key secret is not yet installed.
    """
    from techradar.alerts.watcher import poll_changes
    from techradar.settings import SecretError, read_secret

    settings = _get_settings()
    secrets_dir = getattr(settings, "secrets_dir", Path("/run/secrets"))
    try:
        api_key = read_secret("changedetection_api_key", secrets_dir)
    except SecretError:
        return []
    try:
        async with httpx.AsyncClient(
            timeout=15.0, trust_env=False, follow_redirects=False
        ) as client:
            return await poll_changes(client, "http://changedetection:5000", api_key, since)
    except Exception:
        logger.exception("changedetection poll failed")
        return []


@app.periodic(cron="*/30 * * * *")
@app.task(queue="io", queueing_lock="exam_poll_queued", name="exam_poll_job")
async def exam_poll_job(timestamp: int | None = None) -> None:
    """Alert the owner when an official exam page changed (title and URL are the owner's own)."""
    settings = _get_settings()
    now = _local_now()
    events = await _exam_change_events(now - timedelta(hours=2))
    if not events:
        return
    async with make_session_factory("app", settings)() as session:
        await run_exam_poll(
            session, now=now, events=events, owner_chat_id=settings.telegram_owner_chat_id
        )
        await session.commit()


@app.periodic(cron="30 1 1 * *")  # 07:00 Asia/Kolkata on the 1st
@app.task(queue="io", queueing_lock="capsule_queued", name="capsule_job")
async def capsule_job(timestamp: int | None = None) -> None:
    """Write last month's capsule into the vault and tell the owner."""
    settings = _get_settings()
    now = _local_now()
    async with make_session_factory("app", settings)() as session:
        await run_capsule(
            session,
            settings.data_dir / "vault",
            month_start(now.date()),
            owner_chat_id=settings.telegram_owner_chat_id,
            now=now,
        )
        await session.commit()


@app.periodic(cron="*/15 * * * *")
@app.task(queue="io", queueing_lock="fact_changes_queued", name="fact_changes_job")
async def fact_changes_job(timestamp: int | None = None) -> None:
    """Retire the MCQs and cards of outdated facts, and say what changed (D40)."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_fact_changes(
            session,
            Path("infra/facts/subjects.yaml"),
            owner_chat_id=settings.telegram_owner_chat_id,
            now=_local_now(),
        )
        await session.commit()


# --- Phase 3 Task 3: links, PDFs and pasted text from the owner ----------------------
# The bot only defers these with the owner's URL or the hash name of a file it saved in
# data/telegram-in; it never writes raw/ or parse-jobs/ and never fetches (SEC-05, SEC-57).


@app.task(queue="io", name=OWNER_LINK)
async def owner_link_job(url: str) -> None:
    """Check the owner's link against the Squid allowlist and queue it for the fetcher."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        try:
            allowed = load_allowlist(settings.squid_allowlist)
        except OSError, UnicodeDecodeError:
            logger.error("Squid allowlist cannot be read: the owner's link is not queued")
            reply = NOT_AVAILABLE_REPLY
        else:
            reply = await intake_link(session, url[:MAX_LINK_CHARS], allowed)
        await enqueue_message(
            session, chat_id=settings.telegram_owner_chat_id, text=reply, purpose="owner_link"
        )
        await session.commit()


@app.task(queue="io", name=OWNER_FILE)
async def owner_file_job(name: str) -> None:
    """Move the owner's saved PDF or note into raw/ and queue it for the parser sandbox."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        outcome = await take_owner_file(
            session,
            name,
            settings.data_dir / "telegram-in",
            settings.data_dir / "raw",
            settings.data_dir / "parse-jobs",
            now=datetime.now(UTC),
        )
        if outcome != "queued":  # the bot already said "Queued."
            await enqueue_message(
                session,
                chat_id=settings.telegram_owner_chat_id,
                text=OWNER_FILE_REPLIES[outcome],
                purpose="owner_file",
            )
            await session.commit()


# --- Phase 8 Task 5: `mock` scorecards from the owner --------------------------------
# The bot saves the checked bytes in data/telegram-in/mock and defers this job with the hash
# name; it never writes raw/ or parse-jobs/. Here the file is read without following links,
# checked again, copied into raw/, recorded in mock_jobs (committed), then queued for the
# parser sandbox. mock_collect_job answers only results that match a recorded job.


@app.task(queue="io", name=OWNER_MOCK)
async def owner_mock_job(name: str) -> None:
    """Move the owner's saved scorecard into raw/, record it and queue it for the parser."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        outcome = await take_mock_file(
            session,
            name,
            settings.data_dir / "telegram-in" / MOCK_DIR,
            settings.data_dir / "raw",
            settings.data_dir / "parse-jobs",
            now=datetime.now(UTC),
        )
        if outcome != "queued":  # the bot already said it got the scorecard
            await enqueue_message(
                session,
                chat_id=settings.telegram_owner_chat_id,
                text=MOCK_FILE_REPLIES[outcome],
                purpose="mock",
            )
            await session.commit()


# --- Phase 7: understanding and world -----------------------------------------------
# Night jobs sit on the `night` queue and are `night_only`: outside 01:00 to 05:00 they put
# themselves back for the next window. Periodic jobs take the `timestamp` procrastinate passes.


@app.periodic(cron="30 21 * * 6")  # 21:30 UTC Saturday = 03:00 IST Sunday, inside the window
@app.task(queue=NIGHT_QUEUE, name="deep_dive_job")
@night_only(task_name="deep_dive_job")
async def deep_dive_job(timestamp: int | None = None) -> None:
    """Write this week's grounded deep dive (once per ISO week) and tell the owner."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        result = await run_deep_dive(
            session,
            now=datetime.now(UTC),
            deps=get_rag_deps(),
            vault_root=settings.data_dir / "vault",
            owner_chat_id=settings.telegram_owner_chat_id,
        )
        await session.commit()
    logger.info("deep dive: %s", result.model_dump())


@app.periodic(cron="0 20 * * *")  # 01:30 IST
@app.task(queue=NIGHT_QUEUE, name="glossary_job")
@night_only(task_name="glossary_job")
async def glossary_job(timestamp: int | None = None) -> None:
    """Write up to five missing glossary entries from the terms the news keeps naming."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        result = await run_glossary(
            session,
            now=datetime.now(UTC),
            deps=get_rag_deps(),
            vault_root=settings.data_dir / "vault",
        )
        await session.commit()
    logger.info("glossary: %s", result.model_dump())


@app.periodic(cron="30 20 * * *")  # 02:00 IST
@app.task(queue=NIGHT_QUEUE, name="timelines_job")
@night_only(task_name="timelines_job")
async def timelines_job(timestamp: int | None = None) -> None:
    """Regenerate the story timeline of every entity with enough stories (code only)."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        result = await run_timelines(
            session, tz=settings.tz, vault_root=settings.data_dir / "vault"
        )
        await session.commit()
    logger.info("timelines: %s", result.model_dump())


@app.periodic(cron="0 21 * * *")  # 02:30 IST
@app.task(queue=NIGHT_QUEUE, name="chains_job")
@night_only(task_name="chains_job")
async def chains_job(timestamp: int | None = None) -> None:
    """Add a cause-and-effect diagram to each recent deep dive that has none."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        result = await run_chains(
            session,
            now=datetime.now(UTC),
            deps=get_rag_deps(),
            vault_root=settings.data_dir / "vault",
        )
        await session.commit()
    logger.info("chains: %s", result.model_dump())


@app.periodic(cron="30 2 * * *")  # 02:30 UTC = 08:00 IST
@app.task(queue="io", name="prediction_reminder_job")
async def prediction_reminder_job(timestamp: int | None = None) -> None:
    """Ask the owner about each prediction that has come due (once each), then refresh the page."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        sent = await run_prediction_reminder(
            session,
            now=datetime.now(UTC),
            owner_chat_id=settings.telegram_owner_chat_id,
            tz=settings.tz,
        )
        await session.commit()
    logger.info("prediction reminders sent: %d", sent)
    try:
        await predictions_sync_job.defer_async()
    except procrastinate_exceptions.AlreadyEnqueued:
        pass  # a refresh is already waiting


@app.task(queue="io", name=PREDICTIONS_SYNC, queueing_lock=PREDICTIONS_SYNC)
async def predictions_sync_job() -> None:
    """Regenerate context/predictions.md from the database (the bot has no vault)."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        await sync_predictions_vault(session, settings.data_dir / "vault", settings.tz)


# --- Phase 7 Task 8: the forward fact-checker -------------------------------------------------


@app.task(queue="llm", name=FACT_CHECK)
async def fact_check_job(text: str, chat_id: int) -> None:
    """Check a /check or forward from the owner and send the verdict with a Save button.

    `run_check` refuses any chat but the owner's. Web search is not wired (WIRING(owner) in
    world/factcheck.py): the check uses only verified local notes and says so.
    """
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_check(
            session,
            text,
            chat_id=chat_id,
            deps=get_rag_deps(),
            now=datetime.now(UTC),
            searcher=None,
        )
        await session.commit()


@app.task(queue="io", name=SAVE_CHECK)
async def save_check_job(check_id: int) -> None:
    """Write an approved check to the vault once (the owner tapped Save; the bot has no vault)."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        rel = await save_check(session, check_id, settings.data_dir / "vault", now=_local_now())
        if rel is not None:
            await enqueue_message(
                session,
                chat_id=settings.telegram_owner_chat_id,
                text=f"Saved: {rel}",
                purpose="fact_check_saved",
                ref_id=check_id,
            )
        await session.commit()


@app.periodic(cron="0 3 * * *")  # daily, 08:30 IST
@app.task(queue="io", name="econ_collect_job")
async def econ_collect_job(timestamp: int | None = None) -> None:
    """Store the numbers of verified official facts (repo rate, CPI, GDP) in the economy series.

    Reads facts the pipeline already stored; it fetches nothing.
    """
    settings = _get_settings()
    official = load_official_domains(Path("infra/sources/official_domains.txt"))
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        stored = await collect_official(session, official)
        await session.commit()
    logger.info("economy series updated from official facts: %d", stored)


# --- Phase 10 ---------------------------------------------------------------------
# Models admin and tech extras (plans/2026-11-07-techradar-phase10-models-extras.md). The jobs
# here only read, score and record; nothing in this block pulls, switches or loads a model.


@app.task(queue=NIGHT_QUEUE, lock="bench", name="bench_job")
@night_only(task_name="bench_job")
async def bench_job(role: str, tag: str) -> None:
    """Night: score candidate `tag` for `role` on the local eval sets and store the result.

    One at a time (the `bench` lock) and night-window only, so it never fights the day jobs for
    the GPU. A missing set or an unsupported role is logged, not retried.
    """
    from dataclasses import replace

    from techradar.llm.roles import Role as BenchRole
    from techradar.models.bench_run import (
        BenchDeps,
        BenchSetError,
        UnsupportedRole,
        add_regression,
        run_role_test,
        store_result,
    )
    from techradar.models.registry import REGRESSION_ROLES
    from techradar.rag.answer import answer_question

    settings = _get_settings()
    base_roles = live_roles()
    bench_role = BenchRole(role)

    def completer_for(r: BenchRole, candidate: str) -> LiteLLMCompleter:
        roles = dict(base_roles)
        roles[r] = roles[r].model_copy(update={"ollama_tag": candidate})
        return LiteLLMCompleter(roles, "http://ollama:11434")

    try:
        result = await run_role_test(
            bench_role, tag, BenchDeps(completer_for=completer_for, sets_dir=Path("evals/sets"))
        )
    except (BenchSetError, UnsupportedRole) as err:
        logger.warning("bench %s %s skipped: %s", role, tag, err)
        return
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        if bench_role in REGRESSION_ROLES:
            # Phase 11 Task 8: the candidate answers the regression cases. Their `passing`
            # flags are rolled back, so the cases keep the serving model's status.
            rag = replace(get_rag_deps(), completer=completer_for(bench_role, tag))

            async def candidate(question: str, doc_id: int | None) -> Any:
                return await answer_question(question, rag, doc_id=doc_id, role=bench_role)

            result = await add_regression(session, result, candidate, now=datetime.now(UTC))
            await session.rollback()
        test_id = await store_result(session, bench_role, tag, result)
        await session.commit()
    logger.info("bench %s %s: passed=%s test_id=%d", role, tag, result.passed, test_id)


def _read_text_or_empty(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


@app.periodic(cron="30 3 * * 0")  # Sundays 03:30 UTC = 09:00 IST
@app.task(queue="io", queueing_lock="digest_queued", name="digest_job")
async def digest_job(timestamp: int | None = None) -> None:
    """Weekly: tell the owner which pinned packages have a newer stable release.

    WIRING(owner): the registry lookups need the internet through the fetcher and three new
    Squid domains, so until a real `LatestSource` is wired this uses `NullLatestSource` and
    sends nothing. Lock files missing from the container are read as empty.
    """
    from techradar.digest.releases import NullLatestSource, build_digest, load_tracked

    settings = _get_settings()
    text = await build_digest(
        _read_text_or_empty(Path("uv.lock")),
        _read_text_or_empty(Path("apps/web/pnpm-lock.yaml")),
        load_tracked(Path("infra/digest/tracked.yaml")),
        NullLatestSource(),
    )
    if not text:
        logger.info("release digest: nothing to send")
        return
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        await enqueue_message(
            session, settings.telegram_owner_chat_id, text, purpose="release_digest"
        )
        await session.commit()
    logger.info("release digest sent")


@app.periodic(cron="30 14 * * *")  # daily 14:30 UTC = 20:00 IST
@app.task(queue="io", queueing_lock="trends_queued", name="trends_job")
async def trends_job(timestamp: int | None = None) -> None:
    """Daily 20:00: count today's terms from processed items, then send "Rising fast" cards.

    Local only: it reads items the pipeline already stored and fetches nothing.
    """
    from techradar.digest.trends import count_day, run_trends

    settings = _get_settings()
    today = datetime.now(UTC).astimezone(ZoneInfo(settings.tz)).date()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        terms = await count_day(session, today, settings.tz)
        sent = await run_trends(session, today, settings.telegram_owner_chat_id)
        await session.commit()
    logger.info("trends: %d terms counted, %d rising sent", terms, sent)


# --- Phase 12 ---------------------------------------------------------------------
# Jarvis. The turn, slow-answer and delivery jobs run on the `jarvis` queue, which this worker
# serves (no separate jarvis container). The API stores my turn and defers `jarvis_turn`; the
# router sees my words only; writes become voice tickets (techradar.jarvis.tools).
# WIRING(claude): Task 5 (voice-live, GPU lease) and the `api-voice` Unix-socket service are not
# built; the Jarvis routes live in the main API behind its owner check.

JARVIS_FAST_ANSWER_S = 8.0
JARVIS_SLOW_ANSWER_S = 300.0


def _jarvis_answerer(role: Role, budget_s: float) -> Any:
    """A grounded answer within `budget_s`: its text when `answered`, otherwise None."""

    async def answer(question: str, doc_id: int | None) -> str | None:
        try:
            a = await asyncio.wait_for(
                answer_question(question, get_rag_deps(), doc_id=doc_id, role=role), budget_s
            )
        except TimeoutError:
            return None
        return a.text if a.status == "answered" else None

    return answer


@app.task(queue=JARVIS_QUEUE, name=JARVIS_TURN)
async def jarvis_turn(turn_id: int) -> None:
    """Answer one of my turns; a slow reply queues the slow answer and its delivery."""
    settings = _get_settings()
    deps = TurnDeps(
        completer=_completer(),
        answer=_jarvis_answerer(Role.WORKER, JARVIS_FAST_ANSWER_S),
        vault_root=settings.data_dir / "vault",
    )
    async with make_session_factory("app", settings)() as session:
        reply = await run_turn(session, turn_id, deps, datetime.now(UTC))
        await session.commit()
    if reply.slow:
        await jarvis_slow.defer_async(turn_id=turn_id, doc_id=reply.doc_id)
        await jarvis_deliver.configure(schedule_in={"seconds": DELIVER_AFTER_S}).defer_async(
            turn_id=turn_id
        )


@app.task(queue=VOICE_QUEUE, name=JARVIS_VOICE_TURN)
async def jarvis_voice_turn(turn_id: int, audio_b64: str, want_tts: bool = True) -> None:
    """100% local voice turn: FasterWhisper STT -> Jarvis turn -> optional Kokoro TTS."""
    from techradar.voice.jarvis_voice import process_voice_turn

    settings = _get_settings()
    deps = TurnDeps(
        completer=_completer(),
        answer=_jarvis_answerer(Role.WORKER, JARVIS_FAST_ANSWER_S),
        vault_root=settings.data_dir / "vault",
    )
    model_root = settings.data_dir / "voice" / "models"
    async with make_session_factory("app", settings)() as session:
        reply = await process_voice_turn(
            session,
            turn_id,
            audio_b64,
            deps,
            model_root,
            datetime.now(UTC),
            want_tts=want_tts,
        )
        await session.commit()
    if reply.slow:
        await jarvis_slow.defer_async(turn_id=turn_id, doc_id=reply.doc_id)
        await jarvis_deliver.configure(schedule_in={"seconds": DELIVER_AFTER_S}).defer_async(
            turn_id=turn_id
        )


@app.task(queue=JARVIS_QUEUE, name=JARVIS_SLOW)
async def jarvis_slow(turn_id: int, doc_id: int | None = None) -> None:
    """The night model's answer to a slow turn (stored; sent to Telegram if it is late)."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_slow(
            session,
            turn_id,
            _jarvis_answerer(Role.NIGHT, JARVIS_SLOW_ANSWER_S),
            datetime.now(UTC),
            doc_id=doc_id,
            owner_chat_id=settings.telegram_owner_chat_id,
            tz=settings.tz,
            vault_root=settings.data_dir / "vault",
        )
        await session.commit()


@app.task(queue=JARVIS_QUEUE, name=JARVIS_REMEMBER)
async def jarvis_remember(session_id: int) -> None:
    """After my yes to "remember this": write the kept turns to the vault (Task 10)."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_remember(
            session, session_id, settings.data_dir / "vault", datetime.now(UTC), settings.tz
        )


@app.periodic(cron="7 * * * *")
@app.task(queue="io", queueing_lock="cleanup_jarvis_queued", name=CLEANUP_JARVIS)
async def cleanup_jarvis_job(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """Hourly: turns older than 24 hours go unless kept; ended empty sessions go (SEC-50)."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        gone = await cleanup_jarvis(session, datetime.now(UTC))
        await session.commit()
    logger.info("jarvis cleanup: %d turns deleted", gone)


@app.task(queue=JARVIS_QUEUE, name=JARVIS_DELIVER)
async def jarvis_deliver(turn_id: int) -> None:
    """65 s after a slow reply: an answer the screen did not pick up goes to Telegram."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_deliver(
            session,
            turn_id,
            owner_chat_id=settings.telegram_owner_chat_id,
            tz=settings.tz,
            now=datetime.now(UTC),
        )
        await session.commit()


@app.periodic(cron="*/15 * * * *")
@app.task(queue="io", queueing_lock="greeting_queued", name="greeting_job")
async def greeting_job(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """Store today's Jarvis greeting once the briefing exists; never in quiet hours.

    The quiet-hours check and the "already stored" check are in `run_prepare_greeting`, so a
    tick at night or a repeated tick stores nothing.
    """
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        greeting = await run_prepare_greeting(session, _local_now())
        await session.commit()
    if greeting is not None:
        logger.info("jarvis greeting stored with %d suggestions", len(greeting.suggestions))


# --- Phase 6: Voice Coach and English practice -------------------------------------
# Thin wrappers over `english.jobs`. LanguageTool is the owner-only container behind
# `LanguageToolClient`; when it is down feedback goes on without grammar issues.


@app.task(queue="llm", name=POLISH)
async def polish_job(text: str) -> None:
    """`/polish`: improve a short text and send the feedback."""
    settings = _get_settings()
    async with (
        httpx.AsyncClient(timeout=10.0) as http,
        make_session_factory("app", settings)() as session,
    ):
        await run_polish(
            session,
            text,
            owner_chat_id=settings.telegram_owner_chat_id,
            lt=LanguageToolClient(http, settings.languagetool_url),
            completer=_completer(),
        )
        await session.commit()


@app.task(queue="llm", name=ESSAY_REPLY)
async def essay_reply_job(ref_id: int, text: str, timed: bool = False) -> None:
    """Feedback with a rubric for a reply to the weekly essay or letter prompt."""
    settings = _get_settings()
    async with (
        httpx.AsyncClient(timeout=10.0) as http,
        make_session_factory("app", settings)() as session,
    ):
        await run_essay_reply(
            session,
            text,
            ref_id=ref_id,
            timed=timed,
            owner_chat_id=settings.telegram_owner_chat_id,
            lt=LanguageToolClient(http, settings.languagetool_url),
            completer=_completer(),
        )
        await session.commit()


@app.periodic(cron="30 4 * * 6")  # Saturday 10:00 Asia/Kolkata
@app.task(queue="io", queueing_lock="essay_prompt_queued", name="essay_prompt_job")
async def essay_prompt_job(timestamp: int | None = None) -> None:
    """Send the week's essay or letter prompt."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_essay_prompt(
            session,
            _local_now().date(),
            owner_chat_id=settings.telegram_owner_chat_id,
            vault_root=settings.data_dir / "vault",
        )
        await session.commit()


@app.periodic(cron="30 12 * * 5")  # Friday 18:00 Asia/Kolkata
@app.task(queue="llm", queueing_lock="reading_quiz_queued", name="reading_quiz_job")
async def reading_quiz_job(timestamp: int | None = None) -> None:
    """Send a five-question reading quiz from one recent note."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_reading_quiz(
            session,
            _local_now().date(),
            owner_chat_id=settings.telegram_owner_chat_id,
            vault_root=settings.data_dir / "vault",
            completer=_completer(),
        )
        await session.commit()


@app.periodic(cron="30 14 * * 0")  # Sunday 20:00 Asia/Kolkata
@app.task(queue="io", queueing_lock="reflection_prompt_queued", name="reflection_prompt_job")
async def reflection_prompt_job(timestamp: int | None = None) -> None:
    """Ask the weekly reflection question."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_reflection_prompt(session, owner_chat_id=settings.telegram_owner_chat_id)
        await session.commit()


@app.task(queue="io", name=REFLECTION_SAVE)
async def reflection_save_job(text: str) -> None:
    """Save the owner's reply to the reflection prompt (database and reflections/<week>.md)."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await save_reflection(session, _local_now().date(), text, settings.data_dir / "vault")


@app.periodic(cron="*/15 * * * *")
@app.task(queue="io", queueing_lock="english_reminder_queued", name="english_reminder_job")
async def english_reminder_job(timestamp: int | None = None) -> None:
    """Remind the owner to practise English at the chosen time (off unless a time is set)."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        await run_english_reminder(
            session, _local_now(), owner_chat_id=settings.telegram_owner_chat_id
        )
        await session.commit()


# --- Phase 6: voice notes -----------------------------------------------------------
# The bot stores the owner's voice note (voice/intake.py) and defers analyse_voice on the
# `voice` queue. The engines (faster-whisper, wav2vec2, Kokoro) sit behind Protocols and load
# only in the voice-worker image once approved; until then the note fails, the owner is told,
# and the recording keeps its 24-hour limit.


@app.task(queue=VOICE_QUEUE, name=ANALYSE_VOICE)
async def analyse_voice_job(session_id: int) -> None:
    """Analyse one stored voice note (queue `voice`, concurrency 1: one note at a time on the
    GPU), or tell the owner analysis is not set up on this server yet."""
    settings = _get_settings()
    try:
        engines = load_engines(Path("/opt/models"))
    except EnginesNotApproved:
        async with make_session_factory("app", settings)() as session:
            if await mark_voice_unavailable(session, session_id):
                await enqueue_message(
                    session,
                    chat_id=settings.telegram_owner_chat_id,
                    text=VOICE_UNAVAILABLE_REPLY,
                    purpose="voice_unavailable",
                    ref_id=session_id,
                )
            await session.commit()
        return

    # Imported here: voice.jobs needs numpy, which only the voice-worker image is sure to have.
    from techradar.voice.jobs import EnqueueOutbox, analyse_voice

    async with (
        httpx.AsyncClient(timeout=10.0) as http,
        make_session_factory("app", settings)() as session,
    ):

        async def free() -> None:
            await free_gpu(http, settings.ollama_base_url)

        await analyse_voice(
            session,
            session_id,
            transcriber=engines.transcriber,
            phoneme_model=engines.phoneme_model,
            completer=_completer(),
            speaker=engines.speaker,
            outbox=EnqueueOutbox(session, settings.telegram_owner_chat_id),
            grammar=LanguageToolClient(http, settings.languagetool_url),
            voice_dir=settings.data_dir / "voice",
            free_gpu_fn=free,
        )
        await session.commit()


@app.periodic(cron="10 * * * *")  # hourly
@app.task(queue="io", queueing_lock="cleanup_voice_queued", name=CLEANUP_VOICE)
async def cleanup_voice_job(timestamp: int | None = None) -> None:
    """Hourly: delete voice recordings and spoken replies past their 24 hours, unless kept.

    Only hash-named notes in data/voice/in and our replies in data/voice/out are ever removed.
    """
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        removed = await cleanup_voice(
            session, now=datetime.now(UTC), voice_dir=settings.data_dir / "voice"
        )
    logger.info("voice recordings deleted: %d", removed)


# --- Phase 8: exam files from the library inbox (wire/intake) -----------------------
# cutoffs/*.csv and weightage/*.csv (Task 6) are read the safe way of library/inbox.py
# (exams/inbox.py); library intake skips these folders.

EXAM_INTAKE_PURPOSE = "exam_intake"


@app.periodic(cron="*/10 * * * *")
@app.task(queue="io", queueing_lock="exam_inbox_queued", name="exam_inbox_job")
async def exam_inbox_job(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """Import settled cutoffs and weightage CSVs and queue GATE paper-and-key pairs; each
    file then moves to done/ or rejected/. Parsed pairs are stored as past questions."""
    settings = _get_settings()
    official = exam_official_domains(Path("infra/sources/official_domains.txt"))
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:

        async def send(text: str) -> None:
            await enqueue_message(
                session,
                chat_id=settings.telegram_owner_chat_id,
                text=text,
                purpose=EXAM_INTAKE_PURPOSE,
            )

        files = await run_csv_inbox(
            session,
            settings.library_inbox,
            time.time(),
            handle=csv_handler(session, official),
            send=send,
        )
        # Task 2: gate/<year>/ paper-and-key pairs go to the parser sandbox as `pyq` jobs;
        # pairs whose two results are in are stored in pyq_questions.
        records = settings.library_dir / PYQ_RECORDS_DIR
        pairs = await queue_gate_papers(
            session,
            settings.library_inbox,
            settings.data_dir / "raw",
            settings.data_dir / "parse-jobs",
            records,
            time.time(),
            send=send,
        )
        stored = await collect_pyq_results(
            session, records, settings.data_dir / "clean", time.time(), send=send
        )
    logger.info("exam inbox: %d files, %d pairs queued, %d pairs settled", files, pairs, stored)


@app.periodic(cron="*/2 * * * *")
@app.task(queue="llm", queueing_lock="mock_collect_queued", name="mock_collect_job")
async def mock_collect_job(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """Task 5: answer mock scorecards the parser sandbox has read (regex first, then the
    local worker model, whose numbers must appear in the OCR text)."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:

        async def send(text: str) -> None:
            await enqueue_message(
                session, chat_id=settings.telegram_owner_chat_id, text=text, purpose="mock"
            )

        handled = await collect_mock_results(
            session,
            settings.data_dir / "clean",
            _exam_models()[0],
            today=_local_now().date(),
            now=datetime.now(UTC),
            category=settings.exam_category,
            send=send,
        )
    logger.info("mock scorecards answered: %d", handled)


# --- Phase 11 ---------------------------------------------------------------------
# Feedback and self-improvement. The bodies are in techradar/feedback/. Periodic jobs take the
# `timestamp` procrastinate passes.


@app.periodic(cron="0 19 * * *")  # 19:00 UTC = 00:30 IST
@app.task(queue=NIGHT_QUEUE, queueing_lock="find_patterns_queued", name="find_patterns_job")
@night_only(task_name="find_patterns_job")  # the night queue serves night jobs only
async def find_patterns_job(timestamp: int | None = None) -> None:
    """Nightly: infer skips, then find patterns in plain code (no model writes anything).

    Outside 01:00-05:00 `night_only` queues it for the next window start.
    """
    settings = _get_settings()
    _, embedder = _exam_models()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        result = await run_nightly_patterns(
            session,
            embedder,
            now=datetime.now(UTC),
            owner_chat_id=settings.telegram_owner_chat_id,
        )
        await session.commit()
    logger.info("patterns: %s", result.model_dump())


# Sundays 13:00 UTC = 18:30 in Asia/Kolkata. It runs on the `llm` queue (the worker model); the
# night model is used only when the night window is open, which a Sunday evening never is.
@app.periodic(cron="0 13 * * 0")
@app.task(
    queue="llm",
    lock="improvement_report",
    queueing_lock="weekly_report_queued",
    name="weekly_report_job",
)
@alert_on_failure("weekly_report_job")
async def weekly_report_job(timestamp: int | None = None) -> None:
    """Send the weekly improvement report: at most 3 suggestions, each waiting for my tap."""
    settings = _get_settings()
    completer, embedder = _exam_models()
    now = datetime.now(UTC)
    local = now.astimezone(ZoneInfo(settings.tz))
    window = in_night_window(
        local,
        day_time.fromisoformat(settings.night_start),
        day_time.fromisoformat(settings.night_end),
    )
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        result = await run_weekly_report(
            session,
            completer,
            embedder,
            now=now,
            today=local.date(),
            owner_chat_id=settings.telegram_owner_chat_id,
            role=Role.NIGHT if window else Role.WORKER,
        )
        await session.commit()
    logger.info("weekly report: %s", result.model_dump())


@app.periodic(cron="20 * * * *")  # hourly at :20
@app.task(queue="io", queueing_lock="vault_edits_queued", name="vault_edits_job")
@alert_on_failure("vault_edits_job")
async def vault_edits_job(timestamp: int | None = None) -> None:
    """Hourly: scan generated vault notes safely and record owner edits (Phase 11 Task 3)."""
    settings = _get_settings()
    snapshot_dir = settings.data_dir / "generated-snapshots"
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        recorded = await record_vault_edits(
            session,
            settings.vault_dir,
            snapshot_dir,
            datetime.now(UTC),
            skip=settings.index_skip,
        )
        await session.commit()
    logger.info("vault edits recorded: %d", recorded)


@app.periodic(cron="45 18 * * *")  # 18:45 UTC = 00:15 IST
@app.task(queue="io", queueing_lock="compute_mastery_queued", name="compute_mastery_job")
@alert_on_failure("compute_mastery_job")
async def compute_mastery_job(timestamp: int | None = None) -> None:
    """Nightly, plain code: recompute each chapter's level from quiz accuracy and FSRS stability."""
    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        written = await compute_mastery(session, datetime.now(UTC))
        await session.commit()
    logger.info("mastery: %d topics", written)


@app.periodic(cron="0 14 * * 0")  # Sundays 14:00 UTC = 19:30 IST
@app.task(queue="io", queueing_lock="tune_books_queued", name="tune_books_job")
@alert_on_failure("tune_books_job")
async def tune_books_job(timestamp: int | None = None) -> None:
    """Weekly: tune each book's search cut-off against its own retrieval checks (plain code)."""
    settings = _get_settings()
    deps = get_rag_deps()

    async def retrieve_hits(question: str, doc_id: int) -> list[tuple[int, float]]:
        hits = await retrieve(question, deps, doc_id=doc_id)
        return [(h.chunk_id, h.score) for h in hits]

    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        tuned = await run_tune_books(session, retrieve_hits, now=datetime.now(UTC))
        await session.commit()
    logger.info("book tuning: %s", tuned)


@app.task(queue="llm", lock="pair", queueing_lock="pair_queued", name="pair_job")
@alert_on_failure("pair_job")
async def pair_job(question: str, doc_id: int | None = None) -> None:
    """After an answered ask: maybe send one "Which is better?" pair (3 a week, 1 a day)."""
    settings = _get_settings()
    deps = get_rag_deps()
    if not valid_ask_args(question, doc_id, settings.max_question_chars):
        logger.warning("pair job dropped: invalid arguments")
        return
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        mode = await mode_of_doc(session, doc_id)
    hits = (await retrieve(question, deps, doc_id=doc_id))[:4]
    async with session_factory() as session:
        sent = await run_pair(
            session,
            deps.completer,
            hits,
            question,
            mode=mode.value,
            owner_chat_id=settings.telegram_owner_chat_id,
            now=datetime.now(UTC),
            tz=settings.tz,
        )
        await session.commit()
    logger.info("pair sent: %s", sent)


async def _defer_pair(question: str, doc_id: int | None) -> None:
    try:
        await pair_job.defer_async(question=question, doc_id=doc_id)
    except procrastinate_exceptions.AlreadyEnqueued:
        pass  # one is already waiting


@app.periodic(cron="0 22 1 * *")  # 1st of month 22:00 UTC = 03:30 IST on the 2nd
@app.task(
    queue=NIGHT_QUEUE,
    lock="fsrs_optimize",
    queueing_lock="fsrs_optimize_queued",
    name="fsrs_optimize_job",
)
@night_only(task_name="fsrs_optimize_job")
@alert_on_failure("fsrs_optimize_job")
async def fsrs_optimize_job(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """Monthly (night window): optimize FSRS-6 parameters if enough logs and loss improves."""
    from techradar.practice.optimizer import optimize as run_fsrs_optimize

    settings = _get_settings()
    session_factory = make_session_factory("app", settings)
    async with session_factory() as session:
        result = await run_fsrs_optimize(session, datetime.now(UTC))
        await session.commit()
    logger.info(
        "fsrs optimize: status=%s reviews=%d current_loss=%s candidate_loss=%s",
        result.status,
        result.review_count,
        result.current_loss,
        result.candidate_loss,
    )


# Phase 11 Task 8 hook: `set_role_model` refuses a worker, checker or night candidate unless its
# bench run (`bench_job`, above) measured 0 failures on regression cases older than 7 days.


# --- Phase 9: study groups (Task 2) ---------------------------------------------------
# The worker only queues group messages (group/store.py: approved groups and group message
# kinds only); the bot's outbox checks every row again before sending (outbox.may_send).


@app.periodic(cron="30 12 * * *")  # daily 18:00 Asia/Kolkata
@app.task(queue="io", queueing_lock="group_quiz_queued", name="group_quiz_job")
async def group_quiz_job(timestamp: int | None = None) -> None:  # periodic: gets timestamp=
    """One quiz poll (a verified-fact MCQ) for every approved study group."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        queued = await run_group_quiz(session)
        await session.commit()
    logger.info("group quiz polls queued: %d", queued)


@app.periodic(cron="30 14 * * 6")  # Saturday 20:00 Asia/Kolkata
@app.task(queue="io", queueing_lock="group_leaderboard_queued", name="group_leaderboard_job")
async def group_leaderboard_job(timestamp: int | None = None) -> None:
    """The week's leaderboard for every approved study group that answered a poll."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        sent = await run_group_leaderboard(session, now=datetime.now(UTC))
        await session.commit()
    logger.info("group leaderboards queued: %d", sent)


@app.periodic(cron="30 4 * * 0")  # Sunday 10:00 Asia/Kolkata, after the night's deep dive
@app.task(queue="io", queueing_lock="group_gd_topic_queued", name="group_gd_topic_job")
async def group_gd_topic_job(timestamp: int | None = None) -> None:
    """This week's deep-dive title as the discussion topic for every approved study group."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        sent = await run_group_gd_topic(session, now=datetime.now(UTC))
        await session.commit()
    logger.info("group discussion topics queued: %d", sent)


# --- Phase 9: "Know yourself" pack (Task 6) -------------------------------------------
# A night job: grounded pages from my own context/me pages, written to my vault; only I am
# told (purpose know_yourself, never a group kind, so the outbox sends it to my chat only).


@app.periodic(cron="45 20 * * 6")  # 20:45 UTC Saturday = 02:15 IST Sunday, inside the window
@app.task(queue=NIGHT_QUEUE, name="know_yourself_job")
@night_only(task_name="know_yourself_job")
async def know_yourself_job(timestamp: int | None = None) -> None:
    """Rewrite context/know-yourself/{district,state}.md from my own pages, once a week."""
    settings = _get_settings()
    async with make_session_factory("app", settings)() as session:
        results = await run_know_yourself(
            session,
            deps=get_rag_deps(),
            vault_root=settings.data_dir / "vault",
            owner_chat_id=settings.telegram_owner_chat_id,
        )
        await session.commit()
    logger.info("know yourself: %s", results)


# --- Phase 9: after-session analysis of live voice sessions (Task 5) ------------------
# On the `voice` queue (voice-worker: numpy and ffmpeg). Until the voice-live service writes
# data/voice-live and voice-worker mounts it, the folder is missing and this does nothing.


@app.periodic(cron="*/5 * * * *")
@app.task(
    queue=VOICE_QUEUE, queueing_lock="live_sessions_scan_queued", name="live_sessions_scan_job"
)
async def live_sessions_scan_job(timestamp: int | None = None) -> None:  # periodic: timestamp=
    """Record finished live sessions (shadowing pitch included) and apply 24-hour retention."""
    # Imported here: numpy is only sure to be in the voice-worker image.
    from techradar.voice.live_jobs import cleanup_live_audio, scan_live_sessions

    settings = _get_settings()
    root = settings.data_dir / "voice-live"
    now = datetime.now(UTC)
    factory = make_session_factory("app", settings)
    ids: list[int] = []
    try:
        async with factory() as session:
            ids = await scan_live_sessions(session, root, now=now)
            await session.commit()
    finally:  # retention runs even when the scan fails
        async with factory() as session:
            removed = await cleanup_live_audio(session, root, now=now)
        logger.info("live sessions recorded: %d, audio files deleted: %d", len(ids), removed)
