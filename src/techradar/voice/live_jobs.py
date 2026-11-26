"""After-session analysis of live voice sessions (Phase 9 Task 5), the part needing no new package.

`voice-live` (Task 3, not built) will write `data/voice-live/<id>/` with `user.opus`,
`coach.opus`, `transcript.json`, `events.json` and, last, `done.json` (`{"partial": bool,
"mode": ...}`). This module:

- reads a finished session folder safely: a plain name directly inside the root, no links,
  `done.json` small and valid, audio files regular and size-capped;
- for `shadowing`, compares my pitch line with the coach's (`voice/pitch.py`, numpy only) and
  keeps both lines, downsampled;
- records a `live_sessions` row and a `voice_sessions` row (`source="live"`, 24-hour
  `delete_after`), partial sessions included;
- deletes the session's audio 24 hours after `done.json` (retention), never anything else.

WIRING(claude): the Phase 6 analysis (transcript metrics, grammar, phonemes, fixes) needs the
voice engines (faster-whisper, wav2vec2), not approved; reuse `voice.jobs.analyse_voice` steps
here once they are. WIRING(owner): mount `./data/voice-live` into `voice-worker` (rw, for the
retention) when the voice-live service and the voice-worker image are approved.

SEC: SEC-15, SEC-18. The caller commits.
"""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import LiveSession, VoiceSession
from techradar.voice.pitch import compare_pitch_contours, pitch_contour

RETENTION = timedelta(hours=24)
SESSION_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
AUDIO_NAMES = ("user.opus", "coach.opus")
MAX_DONE_BYTES = 16_384
MAX_AUDIO_BYTES = 60_000_000
MAX_CONTOUR_POINTS = 400  # DTW is O(n*m); keep it small
SR = 16_000

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

Decode = Callable[[Path], np.ndarray]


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

    name: str
    dir: Path
    done: DoneFile
    done_at: datetime
    audio: dict[str, Path]  # only the regular, size-capped files present


def _open_dir(path: Path) -> int | None:
    try:
        return os.open(path, _DIR_FLAGS)
    except OSError:
        return None


def _regular(dfd: int, name: str, max_bytes: int) -> os.stat_result | None:
    try:
        st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
        return None
    return st


def read_live_session(root: Path, name: str) -> LiveFiles | None:
    """A finished session folder `root/<name>`, or None (unfinished, odd, or unsafe)."""
    if not SESSION_NAME_RE.fullmatch(name):
        return None
    root_fd = _open_dir(root)
    if root_fd is None:
        return None
    try:
        try:
            dfd = os.open(name, _DIR_FLAGS, dir_fd=root_fd)  # a link is refused
        except OSError:
            return None
        try:
            st = _regular(dfd, "done.json", MAX_DONE_BYTES)
            if st is None:
                return None
            fd = os.open("done.json", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dfd)
            with os.fdopen(fd, "rb") as handle:
                raw = handle.read(MAX_DONE_BYTES + 1)
            try:
                done = DoneFile.model_validate(json.loads(raw))
            except ValueError, ValidationError:
                return None
            audio = {n: root / name / n for n in AUDIO_NAMES if _regular(dfd, n, MAX_AUDIO_BYTES)}
            return LiveFiles(
                name=name,
                dir=root / name,
                done=done,
                done_at=datetime.fromtimestamp(st.st_mtime, UTC),
                audio=audio,
            )
        finally:
            os.close(dfd)
    finally:
        os.close(root_fd)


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


async def analyse_live_session(
    session: AsyncSession, files: LiveFiles, *, decode: Decode, now: datetime
) -> int:
    """Record one finished session (full or partial); returns its `voice_sessions` id."""
    status = "partial" if files.done.partial else "analysed"
    transcript: dict[str, Any] = {"mode": files.done.mode, "partial": files.done.partial}
    duration = 0.0
    user_path = files.audio.get("user.opus")
    if user_path is not None:
        try:
            user_wav = decode(user_path)
        except Exception:
            user_wav = np.zeros(0, dtype=np.float32)
            transcript["audio_error"] = True
        duration = round(len(user_wav) / SR, 2)
        coach_path = files.audio.get("coach.opus")
        if files.done.mode == "shadowing" and coach_path is not None and len(user_wav):
            try:
                transcript["shadowing"] = shadowing_pitch(user_wav, decode(coach_path))
            except Exception:
                transcript["audio_error"] = True
    session.add(LiveSession(mode=files.done.mode, dir=files.name, status=status))
    row = VoiceSession(
        source="live",
        duration_s=duration,
        status=status,
        audio_path=str(user_path) if user_path is not None else None,
        delete_after=files.done_at + RETENTION,
        transcript=transcript,
    )
    session.add(row)
    await session.flush()
    return row.id


async def scan_live_sessions(
    session: AsyncSession, root: Path, *, decode: Decode, now: datetime, limit: int = 5
) -> list[int]:
    """Analyse up to `limit` finished folders not yet recorded. Returns the new ids."""
    root_fd = _open_dir(root)
    if root_fd is None:
        return []
    try:
        names = sorted(n for n in os.listdir(root_fd) if SESSION_NAME_RE.fullmatch(n))
    finally:
        os.close(root_fd)
    done = set((await session.scalars(select(LiveSession.dir))).all())
    ids: list[int] = []
    for name in names:
        if len(ids) >= limit:
            break
        if name in done:
            continue
        files = read_live_session(root, name)
        if files is None:
            continue
        ids.append(await analyse_live_session(session, files, decode=decode, now=now))
    return ids


def cleanup_live_audio(root: Path, *, now: datetime) -> int:
    """Delete `user.opus` and `coach.opus` of sessions finished over 24 hours ago.

    Only those two names, only in plain session folders directly inside `root`; a link is
    removed itself, never its target. Kept transcripts and `done.json` stay.
    """
    removed = 0
    root_fd = _open_dir(root)
    if root_fd is None:
        return 0
    try:
        for name in os.listdir(root_fd):
            if not SESSION_NAME_RE.fullmatch(name):
                continue
            try:
                dfd = os.open(name, _DIR_FLAGS, dir_fd=root_fd)
            except OSError:
                continue
            try:
                st = _regular(dfd, "done.json", MAX_DONE_BYTES)
                if st is None or datetime.fromtimestamp(st.st_mtime, UTC) + RETENTION > now:
                    continue
                for audio in AUDIO_NAMES:
                    try:
                        os.unlink(audio, dir_fd=dfd)
                        removed += 1
                    except FileNotFoundError:
                        pass
            finally:
                os.close(dfd)
    finally:
        os.close(root_fd)
    return removed
