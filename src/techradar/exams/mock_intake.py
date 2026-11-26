"""Mock scorecards: queued for the parser sandbox, then stored and answered (Phase 8 Task 5).

The bot saves a `mock` scorecard as `<sha256>.<ext>` in its drop folder `data/telegram-in/mock`
and defers the worker's `owner_mock` job (bot/mock_intake.py); it never writes raw/ or
parse-jobs/. `take_mock_file` (that job) moves it the way `owner_file` moves an owner PDF:
- the file is read without following links, must be a regular file with one link, at most
  5 MB, and must still hash to its name (`read_private`);
- the bytes are checked again (type from the magic bytes, matching the name; image header
  size), then copied into raw/ under the same hash name (`write_private`, never through a link);
- a `mock_jobs` row (job id, sha256, purpose, kind) is committed before the parse job file is
  written, and the drop copy is removed only if it is still the inode read.

`collect_mock_results` (the `mock_collect_job`) then takes each `mock` result:
- only a result whose job id, purpose and kind match an open `mock_jobs` row is used, and the
  row is settled in the same transaction as the reply, so a result the parser forged or
  replayed is refused and dropped (the parser can write the clean folder);
- only an `ok` result with the verdict `pass` is read; a flagged, rejected or empty one asks the
  owner to type the scores instead;
- `extract_mock` reads the OCR text by regex first; the worker model is a fallback whose
  numbers must all appear in the OCR text (no invented scores);
- the scores go to `mock_results` and the reply compares them with the latest cutoff of the
  owner's category.

Result files are read without following a link and with a size cap. The row and the reply are
committed before the result is removed.

SEC: SEC-06, SEC-15, SEC-17, SEC-18, SEC-57.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

import anyio
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import Cutoff, MockJob, MockResult
from techradar.exams.mocks import MockScore, extract_mock, render_mock_reply
from techradar.exams.pyq_intake import MAX_RESULT_BYTES, read_nofollow
from techradar.fetcher.store import write_job
from techradar.intake.mock_files import MAX_MOCK_BYTES, ScorecardRefused, check_scorecard
from techradar.intake.owner_files import UnsafeFile, read_private, remove_if_same, write_private
from techradar.llm.client import Completer
from techradar.schemas.pipeline import ParseJob, ParseResult

log = logging.getLogger(__name__)

MAX_MOCKS_PER_RUN = 5  # each may need one model call
FAILED = (
    "I couldn't read that scorecard reliably. Please type the scores: "
    "/mock <section>=<score>/<max> …"
)
_SUFFIX = ".result.json"
_MOCK_EXTS = frozenset({"png", "jpg", "pdf"})
MOCK_PURPOSE = "mock"

MockOutcome = Literal["queued", "refused"]
MOCK_FILE_REPLIES: dict[str, str] = {
    "refused": "Couldn't take that scorecard. Please send a normal screenshot.",
}

Send = Callable[[str], Awaitable[None]]


# --- the owner_mock job: drop folder -> raw/, record, parse job ------------------------------


async def take_mock_file(
    session: AsyncSession,
    name: str,
    in_dir: Path,
    raw_dir: Path,
    jobs_dir: Path,
    *,
    now: datetime,
) -> MockOutcome:
    """Move one drop-folder scorecard into raw/, record it and queue its parse job.

    `in_dir` is the mock drop folder (`data/telegram-in/mock`). The `mock_jobs` row is
    committed before the parse job file exists, so every genuine result has a record.
    """
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    if ext not in _MOCK_EXTS:
        log.warning("mock file refused: not a png, jpg or pdf hash name")
        return "refused"
    try:
        data, st = await anyio.to_thread.run_sync(read_private, in_dir, name, MAX_MOCK_BYTES)
    except UnsafeFile as exc:
        log.warning("mock file refused: %s", exc)
        return "refused"

    try:
        kind, found_ext = check_scorecard(data)
        if found_ext != ext:
            raise ScorecardRefused("type")
    except ScorecardRefused as exc:
        log.warning("mock file refused in the worker: %s", exc.reason)
        with contextlib.suppress(UnsafeFile, OSError):
            await anyio.to_thread.run_sync(remove_if_same, in_dir, name, st)
        return "refused"

    try:
        raw_name = await anyio.to_thread.run_sync(write_private, raw_dir, data, found_ext)
    except UnsafeFile as exc:
        log.warning("mock file not stored in raw/: %s", exc)
        return "refused"

    job_id = uuid.uuid4().hex
    session.add(
        MockJob(
            job_id=job_id,
            sha256=hashlib.sha256(data).hexdigest(),
            purpose=MOCK_PURPOSE,
            kind=kind,
            raw_name=raw_name,
            queued_at=now,
            settled_at=None,
        )
    )
    await session.flush()
    await session.commit()  # the record is durable before the parser can produce a result

    job = ParseJob(
        job_id=job_id,
        kind=kind,
        raw_name=raw_name,
        url="telegram:mock",
        source_id=0,
        origin="telegram",
        purpose="mock",
    )
    await anyio.to_thread.run_sync(write_job, job, jobs_dir)
    with contextlib.suppress(UnsafeFile, OSError):
        await anyio.to_thread.run_sync(remove_if_same, in_dir, name, st)
    return "queued"


# --- the collector: only results of a recorded, open mock job ---------------------------------


def _mock_results(clean_dir: Path, limit: int) -> list[ParseResult]:
    found: list[ParseResult] = []
    try:
        names = sorted(e.name for e in os.scandir(clean_dir) if e.name.endswith(_SUFFIX))
    except OSError:
        return found
    for name in names:
        data = read_nofollow(clean_dir, name, MAX_RESULT_BYTES)
        if data is None:
            continue
        try:
            result = ParseResult.model_validate_json(data)
        except ValidationError:
            continue
        if result.purpose != MOCK_PURPOSE or name != f"{result.job_id}{_SUFFIX}":
            continue
        found.append(result)
        if len(found) >= limit:
            break
    return found


def record_matches(record: Any, result: ParseResult) -> bool:
    """The recorded job is still open and has the result's job id, purpose and kind."""
    return (
        record.settled_at is None
        and record.job_id == result.job_id
        and record.purpose == MOCK_PURPOSE
        and result.purpose == MOCK_PURPOSE
        and record.kind == result.kind
    )


async def _find_mock_job(session: AsyncSession, job_id: str) -> MockJob | None:
    return (
        await session.execute(select(MockJob).where(MockJob.job_id == job_id).with_for_update())
    ).scalar_one_or_none()


async def claim_mock_job(session: AsyncSession, result: ParseResult) -> MockJob | None:
    """The open `mock_jobs` row this result answers, or None (forged, replayed, mismatched)."""
    record = await _find_mock_job(session, result.job_id)
    if record is None or not record_matches(record, result):
        return None
    return record


def usable_text(result: ParseResult) -> str | None:
    """The OCR text when the gateway passed it unflagged, else None."""
    if result.status != "ok" or result.doc is None:
        return None
    if result.intake is None or result.intake.verdict != "pass":
        return None
    return result.doc.text


async def latest_cutoff(session: AsyncSession, exam: str, category: str) -> float | None:
    row = (
        await session.execute(
            select(Cutoff.score)
            .where(Cutoff.exam == exam, Cutoff.category == category)
            .order_by(Cutoff.year.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return float(row) if row is not None else None


async def store_mock(session: AsyncSession, m: MockScore, *, today: date, category: str) -> str:
    """Save the scores and return the reply for the owner."""
    session.add(
        MockResult(
            exam=m.exam,
            taken_on=today,
            total=m.total,
            max_total=m.max_total,
            sections=[s.model_dump() for s in m.sections],
            source="screenshot",
        )
    )
    await session.flush()
    return render_mock_reply(m, await latest_cutoff(session, m.exam, category), category)


async def collect_mock_results(
    session: AsyncSession,
    clean_dir: Path,
    completer: Completer,
    *,
    today: date,
    now: datetime,
    category: str,
    send: Send,
    max_results: int = MAX_MOCKS_PER_RUN,
) -> int:
    """Answer every recorded `mock` result in the clean folder; returns how many were handled."""
    handled = 0
    for result in _mock_results(clean_dir, max_results):
        path = clean_dir / f"{result.job_id}{_SUFFIX}"
        try:
            record = await claim_mock_job(session, result)
            if record is None:
                log.warning("mock result %s matches no open mock job: dropped", result.job_id)
                with contextlib.suppress(OSError):
                    path.unlink()
                continue
            text = usable_text(result)
            m = await extract_mock(completer, text) if text is not None else None
            reply = await store_mock(session, m, today=today, category=category) if m else FAILED
            record.settled_at = now
            await send(reply)
            await session.commit()
        except Exception:
            log.exception("mock result %s failed", result.job_id)
            await session.rollback()
            continue
        with contextlib.suppress(OSError):
            path.unlink()
        handled += 1
    return handled
