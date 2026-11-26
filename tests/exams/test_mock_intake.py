"""Mock scorecards: from the bot's drop folder to the parser, and its results answered
(Phase 8 Task 5).

The worker's `owner_mock` job moves a scorecard from `data/telegram-in/mock` into raw/ without
following links (the bytes must still hash to the name), records the mock job, commits, then
writes the `purpose="mock"` parse job. The collector answers only a result that matches an open
recorded job (job id, purpose, kind) and settles it, so a forged or replayed result is refused.
A flagged or failed result is never read by a model; invented numbers are refused; a result
file that is a link, too large or of another purpose is left alone.

SEC: SEC-06, SEC-15, SEC-17, SEC-18, SEC-57.
"""

from __future__ import annotations

import hashlib
import io
import os
import struct
import uuid
import zlib
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

import techradar.exams.mock_intake as mod
from techradar.db.models import MockJob
from techradar.exams.mock_intake import (
    FAILED,
    MOCK_FILE_REPLIES,
    collect_mock_results,
    record_matches,
    take_mock_file,
    usable_text,
)
from techradar.exams.mocks import MockScore
from techradar.intake.mock_files import MAX_MOCK_BYTES
from techradar.intake.owner_files import read_private, write_private
from techradar.schemas.pipeline import CleanDoc, IntakeVerdict, ParseJob, ParseResult
from tests.fakes import FakeCompleter

SCORECARD = "Total Score: 123.5 / 200\nQuantitative Aptitude 32.5 / 50\nEnglish 41 / 50"
TODAY = date(2026, 11, 25)
NOW = datetime(2026, 11, 25, 6, 0, tzinfo=UTC)
JOB_A = "a" * 32


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buf, format="PNG")
    return buf.getvalue()


def _bomb_png() -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    ihdr = struct.pack(">IIBBBBB", 100_000, 100_000, 1, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")


# --- the owner_mock job: drop folder -> raw/ + record + parse job ------------------------------


def _fake_session() -> MagicMock:
    session = MagicMock()
    added: list[Any] = []
    session.add.side_effect = added.append
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.added = added
    return session


def _dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    return tmp_path / "telegram-in" / "mock", tmp_path / "raw", tmp_path / "parse-jobs"


def _jobs(jobs_dir: Path) -> list[ParseJob]:
    if not jobs_dir.exists():
        return []
    return [ParseJob.model_validate_json(p.read_text()) for p in jobs_dir.glob("*.job.json")]


async def _take(session: Any, name: str, tmp_path: Path) -> str:
    in_dir, raw_dir, jobs_dir = _dirs(tmp_path)
    return await take_mock_file(session, name, in_dir, raw_dir, jobs_dir, now=NOW)


async def test_png_moves_to_raw_is_recorded_then_queued_as_a_mock_job(tmp_path: Path) -> None:
    data = _png()
    in_dir, raw_dir, jobs_dir = _dirs(tmp_path)
    name = write_private(in_dir, data, "png")
    session = _fake_session()

    async def commit() -> None:  # the record is durable before the parse job exists
        assert _jobs(jobs_dir) == []
        assert [type(r) for r in session.added] == [MockJob]

    session.commit.side_effect = commit
    assert await _take(session, name, tmp_path) == "queued"
    [job] = _jobs(jobs_dir)
    assert (job.kind, job.purpose, job.origin, job.source_id) == ("image", "mock", "telegram", 0)
    assert job.url == "telegram:mock" and job.raw_item_id is None
    assert job.raw_name == name and (raw_dir / name).read_bytes() == data
    assert (raw_dir / name).stat().st_mode & 0o777 == 0o640
    assert list(in_dir.iterdir()) == []  # the drop copy is gone
    [rec] = session.added
    sha = hashlib.sha256(data).hexdigest()
    assert (rec.job_id, rec.sha256, rec.purpose, rec.kind) == (job.job_id, sha, "mock", "image")
    assert rec.raw_name == name and rec.queued_at == NOW and rec.settled_at is None
    session.commit.assert_awaited_once()


async def test_pdf_scorecard_is_a_pdf_job(tmp_path: Path) -> None:
    in_dir, _raw, jobs_dir = _dirs(tmp_path)
    name = write_private(in_dir, b"%PDF-1.4\n%%EOF\n", "pdf")
    session = _fake_session()
    assert await _take(session, name, tmp_path) == "queued"
    [job] = _jobs(jobs_dir)
    assert job.kind == "pdf" and job.purpose == "mock" and session.added[0].kind == "pdf"


@pytest.mark.parametrize(
    "name",
    [
        "../" + "a" * 64 + ".png",
        "/etc/passwd",
        "a" * 64 + ".html",  # an owner note is never a scorecard
        "a" * 64 + ".ogg",
        "a" * 64 + ".jpeg",
        "a" * 64 + ".exe",
        "../../raw/" + "a" * 64 + ".png",
        "x",
    ],
)
async def test_a_name_that_is_not_a_mock_hash_name_is_refused(tmp_path: Path, name: str) -> None:
    in_dir, raw_dir, jobs_dir = _dirs(tmp_path)
    in_dir.mkdir(parents=True)
    session = _fake_session()
    assert await _take(session, name, tmp_path) == "refused"
    assert not raw_dir.exists() and not jobs_dir.exists() and session.added == []


async def test_symlink_planted_in_the_drop_folder_is_refused(tmp_path: Path) -> None:
    data = _png()
    in_dir, raw_dir, jobs_dir = _dirs(tmp_path)
    in_dir.mkdir(parents=True)
    secret = tmp_path / "secret.png"
    secret.write_bytes(data)
    name = hashlib.sha256(data).hexdigest() + ".png"
    (in_dir / name).symlink_to(secret)
    session = _fake_session()
    assert await _take(session, name, tmp_path) == "refused"
    assert not raw_dir.exists() and not jobs_dir.exists() and session.added == []
    assert secret.exists() and (in_dir / name).is_symlink()  # nothing removed through it


async def test_hard_link_planted_in_the_drop_folder_is_refused(tmp_path: Path) -> None:
    data = _png()
    in_dir, raw_dir, jobs_dir = _dirs(tmp_path)
    in_dir.mkdir(parents=True)
    other = tmp_path / "other.png"
    other.write_bytes(data)
    name = hashlib.sha256(data).hexdigest() + ".png"
    os.link(other, in_dir / name)
    assert await _take(_fake_session(), name, tmp_path) == "refused"
    assert not jobs_dir.exists() and other.read_bytes() == data


async def test_mock_folder_that_is_a_symlink_is_refused(tmp_path: Path) -> None:
    data = _png()
    real = tmp_path / "elsewhere"
    name = write_private(real, data, "png")
    in_dir, _raw, jobs_dir = _dirs(tmp_path)
    in_dir.parent.mkdir(parents=True)
    in_dir.symlink_to(real)
    assert await _take(_fake_session(), name, tmp_path) == "refused"
    assert (real / name).exists() and not jobs_dir.exists()


async def test_file_swapped_before_the_worker_opens_it_is_refused(tmp_path: Path) -> None:
    # The bot saved a PNG under its hash; something replaced the bytes before the job ran.
    data = _png()
    in_dir, _raw, jobs_dir = _dirs(tmp_path)
    name = write_private(in_dir, data, "png")
    (in_dir / name).unlink()
    (in_dir / name).write_bytes(_png()[:-4] + b"evil")
    session = _fake_session()
    assert await _take(session, name, tmp_path) == "refused"
    assert not jobs_dir.exists() and session.added == []


async def test_file_swapped_after_the_read_is_neither_queued_nor_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Swapped between the read and the clean-up: the job uses the bytes that were read and
    # checked, and only that inode is ever removed.
    data = _png()
    in_dir, raw_dir, jobs_dir = _dirs(tmp_path)
    name = write_private(in_dir, data, "png")

    def read_then_swap(folder: Path, n: str, max_bytes: int):  # type: ignore[no-untyped-def]
        out = read_private(folder, n, max_bytes)
        (folder / n).unlink()
        (folder / n).write_bytes(b"swapped in")
        return out

    monkeypatch.setattr(mod, "read_private", read_then_swap)
    assert await _take(_fake_session(), name, tmp_path) == "queued"
    assert (raw_dir / name).read_bytes() == data
    assert (in_dir / name).read_bytes() == b"swapped in"  # not the inode read: left alone
    assert len(_jobs(jobs_dir)) == 1


async def test_oversized_drop_file_is_refused(tmp_path: Path) -> None:
    in_dir, _raw, jobs_dir = _dirs(tmp_path)
    name = write_private(in_dir, _png() + b"\x00" * MAX_MOCK_BYTES, "png")
    assert await _take(_fake_session(), name, tmp_path) == "refused"
    assert not jobs_dir.exists()


@pytest.mark.parametrize(
    ("data", "ext"),
    [
        (b"%PDF-1.4\n%%EOF\n", "png"),  # the bytes are not what the name says
        (b"PK\x03\x04" + b"\x00" * 64, "jpg"),
        (b"GIF89a" + b"\x00" * 20, "png"),
        (_bomb_png(), "png"),  # an image bomb never reaches the parser
    ],
)
async def test_bytes_are_checked_again_in_the_worker(tmp_path: Path, data: bytes, ext: str) -> None:
    in_dir, raw_dir, jobs_dir = _dirs(tmp_path)
    name = write_private(in_dir, data, ext)  # type: ignore[arg-type]
    session = _fake_session()
    assert await _take(session, name, tmp_path) == "refused"
    assert not raw_dir.exists() and not jobs_dir.exists() and session.added == []
    assert list(in_dir.iterdir()) == []  # a bad regular file is cleaned up


async def test_symlink_planted_in_raw_is_never_written_through(tmp_path: Path) -> None:
    data = _png()
    in_dir, raw_dir, jobs_dir = _dirs(tmp_path)
    name = write_private(in_dir, data, "png")
    raw_dir.mkdir()
    victim = tmp_path / "victim"
    victim.write_text("keep")
    (raw_dir / name).symlink_to(victim)
    session = _fake_session()
    assert await _take(session, name, tmp_path) == "refused"
    assert victim.read_text() == "keep" and not jobs_dir.exists() and session.added == []


def test_refusal_reply_is_plain():
    assert MOCK_FILE_REPLIES["refused"].startswith("Couldn't take that scorecard")


# --- the collector: only results that match a recorded, open mock job ------------------------


def _result(  # type: ignore[no-untyped-def]
    job_id: str, text: str = SCORECARD, *, verdict="pass", status="ok", purpose="mock", kind="image"
):
    return ParseResult(
        job_id=job_id,
        kind=kind,
        status=status,
        purpose=purpose,
        doc=CleanDoc(url="telegram:mock", title="image", text=text, lang="en")
        if status == "ok"
        else None,
        intake=IntakeVerdict(verdict=verdict, steps=[]),
    )


def _record(job_id: str = JOB_A, *, kind: str = "image", settled: bool = False) -> MockJob:
    return MockJob(
        job_id=job_id,
        sha256="b" * 64,
        purpose="mock",
        kind=kind,
        raw_name="b" * 64 + ".png",
        queued_at=NOW,
        settled_at=NOW if settled else None,
    )


def _write(clean: Path, r: ParseResult) -> Path:
    clean.mkdir(exist_ok=True)
    p = clean / f"{r.job_id}.result.json"
    p.write_text(r.model_dump_json())
    return p


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class Rec:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, text: str) -> None:
        self.sent.append(text)


@pytest.fixture
def stored(monkeypatch) -> list[MockScore]:  # type: ignore[no-untyped-def]
    saved: list[MockScore] = []

    async def fake_store(session, m, *, today, category):  # type: ignore[no-untyped-def]
        saved.append(m)
        return f"saved {m.total}"

    monkeypatch.setattr(mod, "store_mock", fake_store)
    return saved


@pytest.fixture
def records(monkeypatch) -> dict[str, MockJob]:  # type: ignore[no-untyped-def]
    """The mock_jobs table, by job id (the real lookup is covered by the db tests)."""
    table: dict[str, MockJob] = {JOB_A: _record()}

    async def find(session, job_id):  # type: ignore[no-untyped-def]
        return table.get(job_id)

    monkeypatch.setattr(mod, "_find_mock_job", find)
    return table


async def _collect(clean: Path, completer=None, session=None) -> tuple[int, Rec]:  # type: ignore[no-untyped-def]
    rec = Rec()
    n = await collect_mock_results(
        session or FakeSession(),
        clean,
        completer or FakeCompleter([]),
        today=TODAY,
        now=NOW,
        category="General",
        send=rec.send,
    )
    return n, rec


def test_only_unflagged_ok_results_are_usable():
    assert usable_text(_result(JOB_A)) == SCORECARD
    assert usable_text(_result(JOB_A, verdict="flag")) is None
    assert usable_text(_result(JOB_A, status="rejected")) is None
    assert usable_text(_result(JOB_A, status="empty")) is None


def test_record_matches_only_an_open_job_of_the_same_purpose_and_kind():
    assert record_matches(_record(), _result(JOB_A))
    assert not record_matches(_record(), _result(JOB_A, purpose="pyq"))
    assert not record_matches(_record(), _result(JOB_A, purpose="news"))
    assert not record_matches(_record(), _result(JOB_A, kind="pdf"))
    assert not record_matches(_record(settled=True), _result(JOB_A))
    assert not record_matches(_record("c" * 32), _result(JOB_A))
    odd = _record()
    odd.purpose = "library"  # never written (check constraint), refused all the same
    assert not record_matches(odd, _result(JOB_A))


async def test_regex_scorecard_is_stored_answered_and_settled(tmp_path: Path, stored, records):  # type: ignore[no-untyped-def]
    p = _write(tmp_path / "clean", _result(JOB_A))
    session = FakeSession()
    n, rec = await _collect(tmp_path / "clean", session=session)
    assert n == 1 and rec.sent == ["saved 123.5"] and stored[0].total == 123.5
    assert not p.exists() and session.commits == 1
    assert records[JOB_A].settled_at == NOW


async def test_forged_result_with_no_recorded_job_is_refused_and_dropped(
    tmp_path: Path, stored, records
) -> None:  # type: ignore[no-untyped-def]
    # A compromised parser writes a well-formed mock result for a job nobody queued.
    forged = _write(tmp_path / "clean", _result("f" * 32))
    completer = FakeCompleter(['{"exam":"SSC","total":200,"max_total":200,"sections":[]}'])
    n, rec = await _collect(tmp_path / "clean", completer)
    assert n == 0 and rec.sent == [] and stored == [] and completer.calls == []
    assert not forged.exists()  # dropped, so it never crowds out a real result


async def test_replayed_result_of_a_settled_job_is_refused(tmp_path: Path, stored, records):  # type: ignore[no-untyped-def]
    _write(tmp_path / "clean", _result(JOB_A))
    await _collect(tmp_path / "clean")
    replay = _write(tmp_path / "clean", _result(JOB_A, "Total Score: 199 / 200"))
    n, rec = await _collect(tmp_path / "clean")
    assert n == 0 and rec.sent == [] and len(stored) == 1 and not replay.exists()


async def test_result_whose_kind_does_not_match_the_record_is_refused(
    tmp_path: Path, stored, records
) -> None:  # type: ignore[no-untyped-def]
    _write(tmp_path / "clean", _result(JOB_A, kind="pdf"))
    n, rec = await _collect(tmp_path / "clean")
    assert n == 0 and rec.sent == [] and stored == [] and records[JOB_A].settled_at is None


async def test_result_whose_purpose_does_not_match_is_never_taken_as_a_mock(
    tmp_path: Path, stored, records
) -> None:  # type: ignore[no-untyped-def]
    # The recorded mock job's id, but another purpose: the mock collector leaves it to its
    # own collector and the record stays open for the real result.
    other = _write(tmp_path / "clean", _result(JOB_A, purpose="pyq"))
    n, rec = await _collect(tmp_path / "clean")
    assert n == 0 and rec.sent == [] and stored == []
    assert other.exists() and records[JOB_A].settled_at is None


async def test_flagged_scorecard_never_reaches_the_model(tmp_path: Path, stored, records):  # type: ignore[no-untyped-def]
    _write(tmp_path / "clean", _result(JOB_A, "garbled", verdict="flag"))
    completer = FakeCompleter(['{"exam":"SSC","total":150,"max_total":200,"sections":[]}'])
    n, rec = await _collect(tmp_path / "clean", completer)
    assert rec.sent == [FAILED] and stored == [] and completer.calls == []
    assert records[JOB_A].settled_at == NOW  # answered (with FAILED), so settled


async def test_invented_numbers_from_the_model_are_refused(tmp_path: Path, stored, records):  # type: ignore[no-untyped-def]
    _write(tmp_path / "clean", _result(JOB_A, "garbled 123.5 / 200"))
    completer = FakeCompleter(['{"exam":"SSC","total":150,"max_total":200,"sections":[]}'])
    _, rec = await _collect(tmp_path / "clean", completer)
    assert rec.sent == [FAILED] and stored == []


async def test_other_purposes_links_and_forged_names_are_left_alone(
    tmp_path: Path, stored, records
) -> None:  # type: ignore[no-untyped-def]
    clean = tmp_path / "clean"
    news = _write(clean, _result("b" * 32, purpose="news"))
    target = tmp_path / "elsewhere.json"
    target.write_text(_result("c" * 32).model_dump_json())
    link = clean / f"{'c' * 32}.result.json"
    link.symlink_to(target)
    forged = clean / f"{'d' * 32}.result.json"  # claims another job id
    forged.write_text(_result(JOB_A).model_dump_json())
    big = clean / f"{'e' * 32}.result.json"
    big.write_bytes(b" " * (mod.MAX_RESULT_BYTES + 1))
    n, rec = await _collect(clean)
    assert n == 0 and rec.sent == [] and stored == []
    assert news.exists() and link.is_symlink() and forged.exists() and big.exists()
    assert target.exists() and records[JOB_A].settled_at is None


async def test_a_failing_result_is_rolled_back_and_kept(tmp_path: Path, monkeypatch, records):  # type: ignore[no-untyped-def]
    p = _write(tmp_path / "clean", _result(JOB_A))

    async def boom(session, m, *, today, category):  # type: ignore[no-untyped-def]
        raise RuntimeError("db down")

    monkeypatch.setattr(mod, "store_mock", boom)
    session = FakeSession()
    n, _ = await _collect(tmp_path / "clean", session=session)
    assert n == 0 and p.exists() and session.rollbacks == 1


# --- database tests (run on the TUF) -------------------------------------------------------


@pytest.mark.db
async def test_mock_is_stored_and_compared_with_the_latest_cutoff(session):
    from sqlalchemy import select

    from techradar.db.models import Cutoff, MockResult

    session.add_all(
        [
            Cutoff(
                exam="Mock",
                year=2023,
                tier="1",
                category="General",
                score=120.0,
                source_url="https://ssc.gov.in/a",
            ),
            Cutoff(
                exam="Mock",
                year=2024,
                tier="1",
                category="General",
                score=136.0,
                source_url="https://ssc.gov.in/b",
            ),
        ]
    )
    await session.flush()
    from techradar.exams.mocks import extract_mock_regex

    m = extract_mock_regex(SCORECARD)
    assert m is not None
    reply = await mod.store_mock(session, m, today=TODAY, category="General")
    assert reply.splitlines()[1] == "You're 12.5 marks below last year's cutoff (136.0, General)."
    row = (
        (await session.execute(select(MockResult).where(MockResult.taken_on == TODAY)))
        .scalars()
        .first()
    )
    assert row is not None and row.total == 123.5 and row.source == "screenshot"


def _job_id(_tag: str) -> str:
    return uuid.uuid4().hex


@pytest.mark.db
async def test_take_mock_file_records_the_job_in_mock_jobs(session, tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    from sqlalchemy import select

    monkeypatch.setattr(session, "commit", session.flush)  # the fixture rolls everything back
    data = _png()
    in_dir, _raw, jobs_dir = _dirs(tmp_path)
    name = write_private(in_dir, data, "png")
    assert await take_mock_file(session, name, in_dir, tmp_path / "raw", jobs_dir, now=NOW) == (
        "queued"
    )
    [job] = _jobs(jobs_dir)
    row = (await session.execute(select(MockJob).where(MockJob.job_id == job.job_id))).scalar_one()
    assert (row.sha256, row.purpose, row.kind) == (
        hashlib.sha256(data).hexdigest(),
        "mock",
        "image",
    )
    assert row.settled_at is None


@pytest.mark.db
async def test_claim_finds_only_an_open_matching_record(session):  # type: ignore[no-untyped-def]
    open_id, settled_id, pdf_id = _job_id("open"), _job_id("settled"), _job_id("pdf")
    session.add_all(
        [_record(open_id), _record(settled_id, settled=True), _record(pdf_id, kind="pdf")]
    )
    await session.flush()
    row = await mod.claim_mock_job(session, _result(open_id))
    assert row is not None and row.job_id == open_id
    assert await mod.claim_mock_job(session, _result(_job_id("nobody"))) is None  # forged
    assert await mod.claim_mock_job(session, _result(settled_id)) is None  # replayed
    assert await mod.claim_mock_job(session, _result(pdf_id)) is None  # kind differs
    assert await mod.claim_mock_job(session, _result(open_id, purpose="pyq")) is None


@pytest.mark.db
async def test_mock_jobs_constraints(session):  # type: ignore[no-untyped-def]
    from sqlalchemy.exc import IntegrityError

    jid = _job_id("dup")
    session.add(_record(jid))
    await session.flush()
    for bad in (
        _record(jid),  # one record per job id
        MockJob(**{**_cols(_record(_job_id("p"))), "purpose": "library"}),
        MockJob(**{**_cols(_record(_job_id("k"))), "kind": "page"}),
        MockJob(**{**_cols(_record(_job_id("s"))), "sha256": "../x"}),
        MockJob(**{**_cols(_record(_job_id("j"))), "job_id": "../not-a-job-id"}),
    ):
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                session.add(bad)
                await session.flush()


@pytest.mark.db
async def test_forged_and_genuine_results_end_to_end(session, tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    from sqlalchemy import select

    from techradar.db.models import MockResult

    monkeypatch.setattr(session, "commit", session.flush)
    genuine = _job_id("genuine")
    session.add(_record(genuine))
    await session.flush()
    clean = tmp_path / "clean"
    _write(clean, _result(genuine, "Total Score: 111.5 / 200\nEnglish 41 / 50"))
    _write(clean, _result(_job_id("forged"), "Total Score: 199.5 / 200\nEnglish 49 / 50"))
    n, rec = await _collect(clean, session=session)
    assert n == 1 and len(rec.sent) == 1 and list(clean.iterdir()) == []
    totals = (
        (await session.execute(select(MockResult.total).where(MockResult.taken_on == TODAY)))
        .scalars()
        .all()
    )
    assert 111.5 in totals and 199.5 not in totals
    row = (await session.execute(select(MockJob).where(MockJob.job_id == genuine))).scalar_one()
    assert row.settled_at is not None


def _cols(r: MockJob) -> dict[str, Any]:
    return {
        c: getattr(r, c)
        for c in ("job_id", "sha256", "purpose", "kind", "raw_name", "queued_at", "settled_at")
    }


# --- the model matches migration 0015 ------------------------------------------------------


def test_migration_0015_creates_and_grants_mock_jobs() -> None:
    src = Path("src/techradar/db/migrations/versions/0015_mock_jobs.py").read_text()
    upgrade, downgrade = src.split("def downgrade", 1)
    assert 'down_revision: str | None = "0014_jarvis"' in src
    assert "GRANT SELECT, INSERT, UPDATE, DELETE" in upgrade and "TO tr_app" in upgrade
    assert "NEW_TABLES" in downgrade and "drop_table" in downgrade
    names = {c.name for c in MockJob.__table__.constraints if c.name}
    assert names == {
        "uq_mock_jobs_job_id",
        "ck_mock_jobs_job_id",
        "ck_mock_jobs_sha256",
        "ck_mock_jobs_purpose",
        "ck_mock_jobs_kind",
    }
    for name in names:
        assert name in upgrade, name
    cols = {c.name for c in MockJob.__table__.columns}
    for col in cols:
        assert f'"{col}"' in upgrade, col
