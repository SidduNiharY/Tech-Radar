"""Voice reports on the web (Phase 6 Task 9): the GET routes. SEC: SEC-15, SEC-27, SEC-54.

Reads only (`tr_ro`). A report has numbers, word scores and waveform peaks, never the
transcript and never a file path. Audio is served only for a recording the owner kept, and
only from the folder this code owns: the path stored in the database is checked against
the hash-name rule and the folder, and never used to open anything on its own.

Not here (they change data, so they need a ticket and Opus): `POST .../keep`.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, HTTPException, Response, status
from fastapi import Path as PathParam
from pydantic import ValidationError
from sqlalchemy import func, select

from techradar.api.deps import AppSettings, DbId, RoSession
from techradar.api.schemas import FixOut, VoiceMetricsOut, VoiceReport, VoiceSessionOut, WordScore
from techradar.db.models import PronunciationScore, VoiceMetrics, VoiceSession
from techradar.intake.owner_files import UnsafeFile, read_private
from techradar.voice.feedback import choose_fixes
from techradar.voice.metrics import SpeechMetrics
from techradar.voice.pronounce import WordScore as ScoredWord
from techradar.voice.retention import VOICE_NAME_RE

router = APIRouter(prefix="/voice", tags=["voice"])

MAX_SESSIONS = 100
MAX_WORDS = 2000
MAX_PEAKS = 2000
MAX_AUDIO_BYTES = 10_000_000
MAX_WORD_AUDIO_BYTES = 1_000_000

WordSlug = Annotated[str, PathParam(pattern=r"^[a-z0-9-]{1,40}$")]

_AUDIO_HEADERS = {
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Disposition": "inline",
}


def clean_peaks(raw: Any) -> list[float]:
    """The waveform as numbers from 0 to 1; anything else in the column is dropped."""
    if not isinstance(raw, list):
        return []
    out: list[float] = []
    for v in raw:
        if isinstance(v, bool) or not isinstance(v, int | float):
            continue
        out.append(round(min(max(float(v), 0.0), 1.0), 3))
        if len(out) >= MAX_PEAKS:
            break
    return out


def metrics_out(row: VoiceMetrics) -> VoiceMetricsOut:
    overused: list[tuple[str, int]] = []
    for item in row.overused if isinstance(row.overused, list) else []:
        if (
            isinstance(item, list | tuple)
            and len(item) == 2
            and isinstance(item[0], str)
            and isinstance(item[1], int)
            and not isinstance(item[1], bool)
        ):
            overused.append((item[0], item[1]))
    breakdown = row.filler_breakdown if isinstance(row.filler_breakdown, dict) else {}
    return VoiceMetricsOut(
        words_per_min=row.words_per_min,
        filler_count=row.filler_count,
        fillers_per_min=row.fillers_per_min,
        filler_breakdown={
            str(k): v
            for k, v in breakdown.items()
            if isinstance(v, int) and not isinstance(v, bool)
        },
        long_pauses=row.long_pauses,
        avg_sentence_words=row.avg_sentence_words,
        type_token_ratio=row.type_token_ratio,
        overused=overused,
    )


def stored_note_name(audio_path: str | None) -> str | None:
    """The hash name of a stored note, or None when the path is not one we wrote."""
    if not audio_path:
        return None
    name = Path(audio_path).name
    return name if VOICE_NAME_RE.fullmatch(name) else None


def report_from_rows(
    row: VoiceSession, metrics: VoiceMetrics | None, scores: list[PronunciationScore]
) -> VoiceReport:
    """One session's report from its rows.

    Fixes are chosen again from the stored numbers (they are not stored); grammar issues are
    not stored either, so a grammar fix never shows here.
    """
    out_metrics = metrics_out(metrics) if metrics is not None else None
    words = [
        WordScore(word=s.word, start_s=s.start_s, end_s=s.end_s, score=s.score, flagged=s.flagged)
        for s in scores[:MAX_WORDS]
    ]
    fixes: list[FixOut] = []
    if out_metrics is not None:
        try:
            speech = SpeechMetrics.model_validate(out_metrics.model_dump())
            scored = [
                ScoredWord(
                    word=w.word, start_s=w.start_s, end_s=w.end_s, score=w.score, flagged=w.flagged
                )
                for w in words
            ]
            fixes = [FixOut(**f.model_dump()) for f in choose_fixes(speech, [], scored)]
        except ValidationError:
            fixes = []
    return VoiceReport(
        id=row.id,
        status=row.status,
        metrics=out_metrics,
        fixes=fixes,
        words=words,
        peaks=clean_peaks(row.peaks),
        duration_s=row.duration_s,
        kept=bool(row.kept),
        has_audio=bool(row.kept) and stored_note_name(row.audio_path) is not None,
    )


@router.get("/sessions", response_model=list[VoiceSessionOut])
async def voice_sessions(session: RoSession) -> list[VoiceSessionOut]:
    rows = (
        await session.execute(
            select(VoiceSession, VoiceMetrics.words_per_min, VoiceMetrics.fillers_per_min)
            .outerjoin(VoiceMetrics, VoiceMetrics.session_id == VoiceSession.id)
            .order_by(VoiceSession.created_at.desc(), VoiceSession.id.desc())
            .limit(MAX_SESSIONS)
        )
    ).all()
    ids = [r[0].id for r in rows]
    avg: dict[int, float] = {}
    if ids:
        scored = await session.execute(
            select(PronunciationScore.session_id, func.avg(PronunciationScore.score))
            .where(PronunciationScore.session_id.in_(ids))
            .group_by(PronunciationScore.session_id)
        )
        avg = {sid: round(float(v), 3) for sid, v in scored.all() if v is not None}
    return [
        VoiceSessionOut(
            id=vs.id,
            source=vs.source,
            created_at=vs.created_at,
            duration_s=vs.duration_s,
            status=vs.status,
            kept=bool(vs.kept),
            words_per_min=wpm,
            fillers_per_min=fpm,
            avg_pronunciation=avg.get(vs.id),
        )
        for vs, wpm, fpm in rows
    ]


@router.get("/sessions/{session_id}", response_model=VoiceReport)
async def voice_report(session_id: DbId, session: RoSession) -> VoiceReport:
    row = await session.get(VoiceSession, session_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    metrics = await session.get(VoiceMetrics, session_id)
    scores = list(
        (
            await session.execute(
                select(PronunciationScore)
                .where(PronunciationScore.session_id == session_id)
                .order_by(PronunciationScore.start_s, PronunciationScore.id)
                .limit(MAX_WORDS)
            )
        )
        .scalars()
        .all()
    )
    return report_from_rows(row, metrics, scores)


def _audio(data: bytes) -> Response:
    return Response(data, media_type="audio/ogg", headers=_AUDIO_HEADERS)


@router.get("/sessions/{session_id}/audio")
async def voice_audio(session_id: DbId, session: RoSession, settings: AppSettings) -> Response:
    """The kept recording. 404 for anything else: not kept, not ours, missing or changed."""
    row = await session.get(VoiceSession, session_id)
    if row is None or not row.kept:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    name = stored_note_name(row.audio_path)
    in_dir = settings.data_dir / "voice" / "in"
    if name is None or Path(row.audio_path or "").parent != in_dir:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    try:
        data, _st = await anyio.to_thread.run_sync(read_private, in_dir, name, MAX_AUDIO_BYTES)
    except UnsafeFile:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found") from None
    return _audio(data)


def _read_regular(folder: Path, name: str, max_bytes: int) -> bytes | None:
    """`folder/name` if it is a real file (never through a link) of at most `max_bytes`."""
    try:
        dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
        except OSError:
            return None
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
                return None
            data = fh.read(max_bytes + 1)
            return data if len(data) <= max_bytes else None
    finally:
        os.close(dfd)


@router.get("/words/{slug}")
async def word_audio(slug: WordSlug, settings: AppSettings) -> Response:
    """The cached correct pronunciation of a flagged word (`voice/words/<slug>.ogg`)."""
    folder = settings.data_dir / "voice" / "words"
    data = await anyio.to_thread.run_sync(
        _read_regular, folder, f"{slug}.ogg", MAX_WORD_AUDIO_BYTES
    )
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return _audio(data)
