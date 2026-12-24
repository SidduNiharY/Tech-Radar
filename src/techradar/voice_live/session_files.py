"""Safe live-session artifact writer (`data/voice-live/<id>/`, Phase 9 Task 3).

Writes `user.opus`, `coach.opus`, `transcript.json`, `events.json`, and LAST `done.json`
(`{"partial": bool, "mode": ...}`) so `voice.live_jobs.scan_live_sessions` only picks up
finished or disconnected sessions.

Security invariants (SEC-15, SEC-57):
- Session IDs are strictly validated against `^[A-Za-z0-9_-]{1,64}$` to prevent path traversal.
- Refuses symlinks at the session directory or any artifact file (`O_NOFOLLOW`).
- Caps per-stream audio bytes (`MAX_AUDIO_BYTES`), transcript entries, and events.
- Writes JSON metadata atomically via temp file + `os.replace`, writing `done.json` last.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Literal

from techradar.voice_live.briefs import Mode

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_AUDIO_BYTES = 60_000_000
MAX_TRANSCRIPT_ENTRIES = 2_000
MAX_EVENTS = 5_000
MAX_ENTRY_CHARS = 2_000
FILE_MODE = 0o640


def validate_session_id(session_id: str) -> str:
    """Validate that `session_id` is a safe single path segment with no traversal chars."""
    if not isinstance(session_id, str) or not SESSION_ID_RE.fullmatch(session_id):
        raise ValueError(
            "Invalid session_id: must match ^[A-Za-z0-9_-]{1,64}$ with no path separators"
        )
    return session_id


def _write_atomic_json(directory: Path, filename: str, payload: Any) -> Path:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp_name = f".{filename}.tmp.{os.getpid()}"
    tmp_path = directory / tmp_name
    target = directory / filename
    if target.is_symlink():
        raise OSError(f"Refusing to overwrite symlink artifact: {target}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    fd = os.open(tmp_path, flags, FILE_MODE)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view) :]
        os.fchmod(fd, FILE_MODE)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp_path, target)
    return target


def _append_audio_capped(
    path: Path, chunk: bytes, current_bytes: int, max_bytes: int = MAX_AUDIO_BYTES
) -> int:
    if not chunk:
        return current_bytes
    if current_bytes + len(chunk) > max_bytes:
        raise ValueError(f"Audio stream exceeded cap of {max_bytes} bytes")
    if path.is_symlink():
        raise OSError(f"Refusing to write to symlink audio file: {path}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
    fd = os.open(path, flags, FILE_MODE)
    try:
        view = memoryview(chunk)
        while view:
            view = view[os.write(fd, view) :]
        os.fchmod(fd, FILE_MODE)
    finally:
        os.close(fd)
    return current_bytes + len(chunk)


def _touch_empty_if_missing(path: Path) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to touch symlink audio file: {path}")
    if path.exists():
        return
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    try:
        fd = os.open(path, flags, FILE_MODE)
    except FileExistsError:
        return
    try:
        os.fchmod(fd, FILE_MODE)
    finally:
        os.close(fd)


class SessionWriter:
    """Writes artifacts for one live voice session and marks `done.json` last."""

    def __init__(
        self,
        root: Path,
        session_id: str,
        *,
        mode: Mode = "conversation",
        max_audio_bytes: int = MAX_AUDIO_BYTES,
    ) -> None:
        self.session_id = validate_session_id(session_id)
        self.mode: Mode = mode
        self.max_audio_bytes = max_audio_bytes
        self.root = Path(root)
        if self.root.is_symlink():
            raise ValueError(f"Refusing symlink session root: {self.root}")
        self.root.mkdir(parents=True, exist_ok=True)

        candidate = self.root / self.session_id
        if candidate.is_symlink():
            raise ValueError(f"Refusing symlink session directory: {candidate}")
        resolved_root = self.root.resolve()
        candidate.mkdir(mode=0o750, exist_ok=True)
        if candidate.resolve().parent != resolved_root:
            raise ValueError("Session directory escaped root")

        self.dir = candidate
        self.user_audio_path = self.dir / "user.opus"
        self.coach_audio_path = self.dir / "coach.opus"
        self.transcript_path = self.dir / "transcript.json"
        self.events_path = self.dir / "events.json"
        self.done_path = self.dir / "done.json"

        self._user_bytes = 0
        self._coach_bytes = 0
        self._transcript: list[dict[str, Any]] = []
        self._events: list[dict[str, Any]] = []
        self._closed = False
        self._partial = False

    @property
    def closed(self) -> bool:
        return self._closed

    def write_user_audio(self, chunk: bytes) -> None:
        if self._closed:
            raise RuntimeError("Cannot write user audio after session is closed")
        self._user_bytes = _append_audio_capped(
            self.user_audio_path, chunk, self._user_bytes, self.max_audio_bytes
        )

    def write_coach_audio(self, chunk: bytes) -> None:
        if self._closed:
            raise RuntimeError("Cannot write coach audio after session is closed")
        self._coach_bytes = _append_audio_capped(
            self.coach_audio_path, chunk, self._coach_bytes, self.max_audio_bytes
        )

    def add_transcript(
        self,
        role: Literal["user", "coach"],
        text: str,
        *,
        ts: float | None = None,
    ) -> None:
        if self._closed or len(self._transcript) >= MAX_TRANSCRIPT_ENTRIES:
            return
        self._transcript.append(
            {
                "role": role,
                "text": str(text)[:MAX_ENTRY_CHARS],
                "ts": round(time.time() if ts is None else float(ts), 3),
            }
        )

    def add_event(
        self,
        kind: str,
        detail: dict[str, Any] | None = None,
        *,
        ts: float | None = None,
    ) -> None:
        if self._closed or len(self._events) >= MAX_EVENTS:
            return
        entry: dict[str, Any] = {
            "kind": str(kind)[:80],
            "ts": round(time.time() if ts is None else float(ts), 3),
        }
        if detail:
            entry["detail"] = detail
        self._events.append(entry)

    def close(self, *, partial: bool = False) -> Path:
        """Flush all session artifacts and write `done.json` last (idempotent)."""
        if self._closed:
            return self.done_path
        self._partial = bool(partial)
        _touch_empty_if_missing(self.user_audio_path)
        _touch_empty_if_missing(self.coach_audio_path)
        _write_atomic_json(self.dir, "transcript.json", self._transcript)
        _write_atomic_json(self.dir, "events.json", self._events)
        done_payload = {
            "session_id": self.session_id,
            "mode": self.mode,
            "partial": self._partial,
        }
        _write_atomic_json(self.dir, "done.json", done_payload)
        self._closed = True
        return self.done_path

    def __enter__(self) -> SessionWriter:
        return self

    def __exit__(self, exc_type: object, _exc: object, _tb: object) -> None:
        if not self._closed:
            self.close(partial=exc_type is not None)


__all__ = [
    "MAX_AUDIO_BYTES",
    "SESSION_ID_RE",
    "SessionWriter",
    "validate_session_id",
]
