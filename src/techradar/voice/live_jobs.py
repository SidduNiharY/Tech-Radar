"""After-session analysis of live voice sessions (Phase 9 Task 5 & Phase 6 engine wiring).

`voice-live` writes `data/voice-live/<id>/` with `user.opus`, `coach.opus`, `transcript.json`,
`events.json` and, last, `done.json` (`{"partial": bool, "mode": ...}`). This module:

- reads `done.json` safely: the session folder and the file opened relative to their parents
  with O_NOFOLLOW (and O_NONBLOCK, so a FIFO can't hang the worker), a regular file under a
  size cap, any parse error (even a RecursionError) making the session `rejected`;
- opens each audio file once the same way (regular, one link, size-capped) and copies its bytes
  to a private worker-only temp file (O_EXCL, 0o600); the ffprobe check
  (`voice_file_problem`: Ogg container, audio, duration within the session maximum), the
  decode (`-protocol_whitelist file -f ogg -t <max>`), and any Phase 6 transcription all read
  that single private copy only, so the file checked is the file decoded and transcribed;
- runs optional Phase 6 post-session analysis (`analyse_live_audio`: peaks, transcript,
  metrics, grammar, phoneme scores, top-3 fixes, phrased feedback) cleanly behind Protocols;
- for `shadowing`, compares my pitch line with the coach's (`voice/pitch.py`, numpy only);
- records a `live_sessions` row (also for folders still open, so retention can start) and a
  `voice_sessions` row (`source="live"`, partial sessions included) plus `voice_metrics` and
  `pronunciation_scores` when engines are supplied;
- deletes the audio 24 hours after the worker first saw the folder (`live_sessions.created_at`,
  the worker's own clock, never a file time), each unlink on its own.

SEC: SEC-15, SEC-18, SEC-57. The caller commits.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import anyio
import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import LiveSession, PronunciationScore, VoiceMetrics, VoiceSession
from techradar.voice.audio import compute_peaks, decode_audio
from techradar.voice.feedback import Fix, VoiceFeedback, choose_fixes, phrase_feedback
from techradar.voice.intake import COPY_MODE, COPY_NAME, remove_voice_copy, voice_file_problem
from techradar.voice.metrics import SpeechMetrics, compute_metrics
from techradar.voice.pitch import compare_pitch_contours, pitch_contour
from techradar.voice.pronounce import WordScore, score_words
from techradar.voice.transcribe import Transcript, no_speech

if TYPE_CHECKING:
    from techradar.english.grammar_check import GrammarChecker, GrammarIssue
    from techradar.llm.client import Completer
    from techradar.voice.pronounce import PhonemeModel
    from techradar.voice.transcribe import Transcriber

logger = logging.getLogger(__name__)

RETENTION = timedelta(hours=24)
SESSION_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
AUDIO_NAMES = ("user.opus", "coach.opus")
MAX_DONE_BYTES = 16_384
MAX_AUDIO_BYTES = 60_000_000
MAX_LIVE_SECONDS = 1800  # the longest live session analysed (30 minutes)
MAX_CONTOUR_POINTS = 400  # DTW is O(n*m); keep it small
SR = 16_000

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_CHUNK = 1 << 20

Decode = Callable[[Path], np.ndarray]
Probe = Callable[[Path], str | None]

decode_live = partial(decode_audio, container="ogg", max_s=MAX_LIVE_SECONDS, timeout_s=300)


def probe_live(path: Path) -> str | None:
    return voice_file_problem(path, max_s=MAX_LIVE_SECONDS, max_bytes=MAX_AUDIO_BYTES)


class UnsafeAudio(Exception):
    """An audio file that is not read or decoded."""


class DoneFile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    partial: bool
    mode: Literal[
        "conversation",
        "interview_tech",
        "interview_hr",
        "interview_bank",
        "gd",
        "debate",
        "roleplay",
        "explain",
        "read_aloud",
        "shadowing",
    ]


class LiveFiles(BaseModel):
    model_config = ConfigDict(frozen=True)

    root: Path
    name: str
    done: DoneFile


@dataclass(frozen=True)
class LiveAnalysisEngines:
    """Protocol-backed Phase 6 engines injected into live post-session analysis."""

    transcriber: Transcriber
    phoneme_model: PhonemeModel | None = None
    grammar: GrammarChecker | None = None
    completer: Completer | None = None


class LiveAnalysisResult(BaseModel):
    """Structured Phase 6 analysis output for one live session's user audio."""

    model_config = ConfigDict(frozen=True)

    peaks: list[float] = Field(default_factory=list)
    transcript: Transcript
    no_speech: bool = False
    metrics: SpeechMetrics | None = None
    grammar_issue_count: int = 0
    grammar_rules: list[str] = Field(default_factory=list)
    word_scores: list[WordScore] = Field(default_factory=list)
    fixes: list[Fix] = Field(default_factory=list)
    feedback: VoiceFeedback | None = None


Inspected = LiveFiles | Literal["open", "bad"]


def _open_dir(path: Path) -> int | None:
    try:
        return os.open(path, _DIR_FLAGS)
    except OSError:
        return None


def _open_session(root: Path, name: str) -> int | None:
    """The session folder's descriptor: a plain name directly in `root`, never a link."""
    if not SESSION_NAME_RE.fullmatch(name):
        return None
    root_fd = _open_dir(root)
    if root_fd is None:
        return None
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=root_fd)
    except OSError:
        return None
    finally:
        os.close(root_fd)


def _read_capped(dfd: int, name: str, max_bytes: int) -> bytes:
    """Open `name` once (no links, no blocking), require a regular file with one link within
    `max_bytes`, and read it from that descriptor. Raises UnsafeAudio otherwise."""
    try:
        fd = os.open(name, _FILE_FLAGS, dir_fd=dfd)
    except FileNotFoundError:
        raise
    except OSError as exc:  # a symlink (ELOOP), a FIFO without a writer, ...
        raise UnsafeAudio(f"cannot open: {type(exc).__name__}") from exc
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise UnsafeAudio("not a regular file")
        if st.st_nlink != 1:
            raise UnsafeAudio("file has other links")
        if st.st_size > max_bytes:
            raise UnsafeAudio("too large")
        chunks: list[bytes] = []
        size = 0
        while chunk := fh.read(_CHUNK):
            size += len(chunk)
            if size > max_bytes:
                raise UnsafeAudio("grew past its limit")
            chunks.append(chunk)
    return b"".join(chunks)


def inspect_session(root: Path, name: str) -> Inspected:
    """A finished session, `open` (no done.json yet) or `bad` (anything odd or unsafe)."""
    dfd = _open_session(root, name)
    if dfd is None:
        return "bad"
    try:
        try:
            raw = _read_capped(dfd, "done.json", MAX_DONE_BYTES)
        except FileNotFoundError:
            return "open"
        except UnsafeAudio:
            return "bad"
        try:
            done = DoneFile.model_validate(json.loads(raw.decode("utf-8")))
        except Exception:  # bad UTF-8, bad JSON, a RecursionError, a bad shape
            return "bad"
        return LiveFiles(root=root, name=name, done=done)
    finally:
        os.close(dfd)


def private_audio_copy(root: Path, name: str, audio: str, *, work_root: Path | None = None) -> Path:
    """Open `root/name/audio` once and copy its bytes to a private temp file (O_EXCL, 0o600,
    in a fresh 0o700 folder); remove it with `remove_voice_copy`. Raises UnsafeAudio, or
    FileNotFoundError when the file isn't there."""
    if audio not in AUDIO_NAMES:
        raise UnsafeAudio("not a session audio name")
    dfd = _open_session(root, name)
    if dfd is None:
        raise UnsafeAudio("not a session folder")
    try:
        data = _read_capped(dfd, audio, MAX_AUDIO_BYTES)
    finally:
        os.close(dfd)
    work = Path(tempfile.mkdtemp(prefix="voice-", dir=work_root))
    try:
        fd = os.open(
            work / COPY_NAME, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, COPY_MODE
        )
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view) :]
            os.fchmod(fd, COPY_MODE)
        finally:
            os.close(fd)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return work / COPY_NAME


def load_audio(files: LiveFiles, audio: str, *, decode: Decode, probe: Probe) -> np.ndarray:
    """Copy, check and decode one audio file; the copy is the only thing ffmpeg reads."""
    copy = private_audio_copy(files.root, files.name, audio)
    try:
        problem = probe(copy)
        if problem is not None:
            raise UnsafeAudio(problem)
        wav = decode(copy)
    finally:
        remove_voice_copy(copy)
    if len(wav) > (MAX_LIVE_SECONDS + 1) * SR:
        raise UnsafeAudio("too long")
    return wav


def _downsample(points: Sequence[tuple[float, float]], n: int) -> list[tuple[float, float]]:
    if len(points) <= n:
        return [(round(t, 3), round(f, 1)) for t, f in points]
    idx = np.linspace(0, len(points) - 1, n).round().astype(int)
    return [(round(points[i][0], 3), round(points[i][1], 1)) for i in idx]


def shadowing_pitch(user_wav: np.ndarray, coach_wav: np.ndarray, sr: int = SR) -> dict[str, Any]:
    """Both pitch lines (downsampled) and how closely mine follows the coach's."""
    user = _downsample(pitch_contour(user_wav, sr), MAX_CONTOUR_POINTS)
    coach = _downsample(pitch_contour(coach_wav, sr), MAX_CONTOUR_POINTS)
    result = compare_pitch_contours([f for _, f in user], [f for _, f in coach])
    return {"score": result.score, "feedback": result.feedback, "user": user, "coach": coach}


async def _audio(files: LiveFiles, audio: str, decode: Decode, probe: Probe) -> np.ndarray | None:
    try:
        return await anyio.to_thread.run_sync(
            partial(load_audio, files, audio, decode=decode, probe=probe)
        )
    except FileNotFoundError:
        return None
    except Exception as exc:
        logger.warning("live session %s: %s refused: %s", files.name, audio, exc)
        raise UnsafeAudio(str(exc)[:120]) from exc


def _load_audio_and_transcribe(
    files: LiveFiles,
    audio: str,
    *,
    decode: Decode,
    probe: Probe,
    transcriber: Transcriber | None = None,
) -> tuple[np.ndarray, Transcript | None]:
    """Copy, check, decode, and optionally transcribe one audio file from the SAME private copy."""
    copy = private_audio_copy(files.root, files.name, audio)
    try:
        problem = probe(copy)
        if problem is not None:
            raise UnsafeAudio(problem)
        wav = decode(copy)
        if len(wav) > (MAX_LIVE_SECONDS + 1) * SR:
            raise UnsafeAudio("too long")
        transcript = transcriber.transcribe(copy) if transcriber is not None else None
    finally:
        remove_voice_copy(copy)
    return wav, transcript


async def analyse_live_audio(
    wav: np.ndarray,
    transcript: Transcript,
    engines: LiveAnalysisEngines,
) -> LiveAnalysisResult:
    """Run Phase 6 post-session speech analysis behind Protocols (100% offline testable)."""
    peaks = compute_peaks(wav, n=800)
    if no_speech(transcript):
        return LiveAnalysisResult(peaks=peaks, transcript=transcript, no_speech=True)

    metrics = compute_metrics(transcript)

    issues: list[GrammarIssue] = []
    if engines.grammar is not None:
        try:
            issues = await engines.grammar.check(transcript.text)
        except Exception:
            logger.warning(
                "LanguageTool unavailable during live analysis; continuing without grammar",
                exc_info=True,
            )

    word_scores: list[WordScore] = []
    if engines.phoneme_model is not None:
        word_scores = await anyio.to_thread.run_sync(
            score_words, wav, transcript.words, engines.phoneme_model
        )

    fixes = choose_fixes(metrics, issues, word_scores)
    feedback: VoiceFeedback | None = None
    if engines.completer is not None:
        feedback = await phrase_feedback(engines.completer, fixes, metrics)

    rules = list(dict.fromkeys(i.rule.value if i.rule else i.category for i in issues[:10]))
    return LiveAnalysisResult(
        peaks=peaks,
        transcript=transcript,
        no_speech=False,
        metrics=metrics,
        grammar_issue_count=len(issues),
        grammar_rules=rules,
        word_scores=word_scores,
        fixes=fixes,
        feedback=feedback,
    )


async def _audio_with_transcript(
    files: LiveFiles,
    audio: str,
    decode: Decode,
    probe: Probe,
    transcriber: Transcriber | None,
) -> tuple[np.ndarray, Transcript | None] | None:
    try:
        return await anyio.to_thread.run_sync(
            partial(
                _load_audio_and_transcribe,
                files,
                audio,
                decode=decode,
                probe=probe,
                transcriber=transcriber,
            )
        )
    except FileNotFoundError:
        return None
    except Exception as exc:
        logger.warning("live session %s: %s refused: %s", files.name, audio, exc)
        raise UnsafeAudio(str(exc)[:120]) from exc


async def analyse_live_session(
    session: AsyncSession,
    files: LiveFiles,
    *,
    now: datetime,
    decode: Decode = decode_live,
    probe: Probe = probe_live,
    row: LiveSession | None = None,
    engines: LiveAnalysisEngines | None = None,
) -> int:
    """Record one finished session (full or partial); returns its `voice_sessions` id."""
    status = "partial" if files.done.partial else "analysed"
    transcript: dict[str, Any] = {"mode": files.done.mode, "partial": files.done.partial}
    duration = 0.0
    peaks: list[float] | None = None
    analysis: LiveAnalysisResult | None = None
    try:
        loaded = await _audio_with_transcript(
            files,
            "user.opus",
            decode,
            probe,
            engines.transcriber if engines is not None else None,
        )
        if loaded is not None:
            user_wav, parsed_transcript = loaded
            duration = round(len(user_wav) / SR, 2)
            if engines is not None and parsed_transcript is not None:
                analysis = await analyse_live_audio(user_wav, parsed_transcript, engines)
                peaks = analysis.peaks
                transcript["text"] = analysis.transcript.text
                transcript["words"] = [w.model_dump() for w in analysis.transcript.words]
                transcript["lang"] = analysis.transcript.lang
                transcript["duration_s"] = analysis.transcript.duration_s
                transcript["grammar_issue_count"] = analysis.grammar_issue_count
                transcript["grammar_rules"] = analysis.grammar_rules
                transcript["fixes"] = [f.model_dump() for f in analysis.fixes]
                if analysis.feedback is not None:
                    transcript["feedback"] = analysis.feedback.model_dump()
                if analysis.no_speech and not files.done.partial:
                    status = "no_speech"
            if files.done.mode == "shadowing" and len(user_wav):
                coach_wav = await _audio(files, "coach.opus", decode, probe)
                if coach_wav is not None:
                    transcript["shadowing"] = shadowing_pitch(user_wav, coach_wav)
    except UnsafeAudio:
        transcript["audio_refused"] = True
    if row is None:
        row = LiveSession(dir=files.name, mode=files.done.mode, status=status, created_at=now)
        session.add(row)
    else:
        row.mode, row.status = files.done.mode, status
    voice = VoiceSession(
        source="live",
        duration_s=duration,
        status=status,
        audio_path=f"voice-live/{files.name}/user.opus",
        delete_after=row.created_at + RETENTION,
        peaks=peaks,
        transcript=transcript,
    )
    session.add(voice)
    await session.flush()

    if analysis is not None and analysis.metrics is not None:
        m = analysis.metrics
        session.add(
            VoiceMetrics(
                session_id=voice.id,
                words_per_min=m.words_per_min,
                filler_count=m.filler_count,
                fillers_per_min=m.fillers_per_min,
                filler_breakdown=m.filler_breakdown,
                long_pauses=m.long_pauses,
                avg_sentence_words=m.avg_sentence_words,
                type_token_ratio=m.type_token_ratio,
                overused=m.overused,
            )
        )
        for ws in analysis.word_scores:
            session.add(
                PronunciationScore(
                    session_id=voice.id,
                    word=ws.word,
                    start_s=ws.start_s,
                    end_s=ws.end_s,
                    score=ws.score,
                    flagged=ws.flagged,
                )
            )
        await session.flush()

    return voice.id


def _names(root: Path) -> list[str]:
    root_fd = _open_dir(root)
    if root_fd is None:
        return []
    try:
        return sorted(n for n in os.listdir(root_fd) if SESSION_NAME_RE.fullmatch(n))
    finally:
        os.close(root_fd)


async def scan_live_sessions(
    session: AsyncSession,
    root: Path,
    *,
    now: datetime,
    decode: Decode = decode_live,
    probe: Probe = probe_live,
    limit: int = 5,
    engines: LiveAnalysisEngines | None = None,
) -> list[int]:
    """Record folders the worker hasn't seen (open ones too, for retention) and analyse up to
    `limit` finished ones. Each folder is handled on its own; one bad folder stops nothing."""
    names = _names(root)
    if not names:
        return []
    rows = {
        r.dir: r
        for r in await session.scalars(select(LiveSession).where(LiveSession.dir.in_(names)))
    }
    ids: list[int] = []
    for name in names:
        row = rows.get(name)
        if row is not None and row.status != "open":
            continue
        try:
            async with session.begin_nested():
                found = inspect_session(root, name)
                if found == "open":
                    if row is None:
                        session.add(
                            LiveSession(dir=name, mode="unknown", status="open", created_at=now)
                        )
                elif found == "bad":
                    if row is None:
                        session.add(
                            LiveSession(dir=name, mode="unknown", status="rejected", created_at=now)
                        )
                    else:
                        row.status = "rejected"
                elif len(ids) < limit:
                    ids.append(
                        await analyse_live_session(
                            session,
                            found,
                            now=now,
                            decode=decode,
                            probe=probe,
                            row=row,
                            engines=engines,
                        )
                    )
        except Exception:
            logger.exception("live session %s could not be recorded", name)
    return ids


async def cleanup_live_audio(session: AsyncSession, root: Path, *, now: datetime) -> int:
    """Delete `user.opus` and `coach.opus` of sessions the worker first saw over 24 hours ago.

    The time is `live_sessions.created_at` (the worker's clock), never a file time. Only those
    two names, only in plain session folders directly inside `root`; a link is removed itself,
    never its target; an unlink that fails is logged and the rest go on.
    """
    old = await session.scalars(
        select(LiveSession.dir).where(LiveSession.created_at <= now - RETENTION)
    )
    removed = 0
    for name in old:
        dfd = _open_session(root, name)
        if dfd is None:
            continue
        try:
            for audio in AUDIO_NAMES:
                try:
                    os.unlink(audio, dir_fd=dfd)
                    removed += 1
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    logger.warning("could not delete %s of live session %s: %s", audio, name, exc)
        finally:
            os.close(dfd)
    return removed
