"""After-session analysis of live voice sessions (Phase 9 Task 5).

SEC: SEC-15, SEC-18.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import VoiceSession
from techradar.voice.live_jobs import (
    analyse_live_session,
    cleanup_live_audio,
    read_live_session,
    scan_live_sessions,
    shadowing_pitch,
)

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def _session(root: Path, name: str, done: object | None, audio: bool = True) -> Path:
    d = root / name
    d.mkdir(parents=True)
    if audio:
        (d / "user.opus").write_bytes(b"u")
        (d / "coach.opus").write_bytes(b"c")
    if done is not None:
        (d / "done.json").write_text(json.dumps(done), encoding="utf-8")
    return d


def _sine(hz: float, seconds: float = 1.0) -> np.ndarray:
    t = np.arange(int(16_000 * seconds)) / 16_000
    return (0.3 * np.sin(2 * np.pi * hz * t)).astype("float32")


def test_reads_a_finished_session(tmp_path: Path) -> None:
    _session(tmp_path, "s1", {"partial": True, "mode": "shadowing"})
    files = read_live_session(tmp_path, "s1")
    assert files is not None and files.done.partial and files.done.mode == "shadowing"
    assert set(files.audio) == {"user.opus", "coach.opus"}


def test_unfinished_or_odd_sessions_are_skipped(tmp_path: Path) -> None:
    _session(tmp_path, "open", None)
    _session(tmp_path, "badjson", None)
    (tmp_path / "badjson" / "done.json").write_text("{not json", encoding="utf-8")
    _session(tmp_path, "badmode", {"partial": False, "mode": "rm -rf"})
    for name in ("open", "badjson", "badmode", "../etc", "a/b", "", "missing"):
        assert read_live_session(tmp_path, name) is None


def test_links_are_never_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _session(outside, "real", {"partial": False, "mode": "shadowing"})
    root = tmp_path / "root"
    root.mkdir()
    (root / "linked").symlink_to(outside / "real")
    assert read_live_session(root, "linked") is None
    _session(root, "s2", None)
    (root / "s2" / "done.json").symlink_to(outside / "real" / "done.json")
    assert read_live_session(root, "s2") is None
    _session(root, "s3", {"partial": False, "mode": "shadowing"}, audio=False)
    (root / "s3" / "user.opus").symlink_to(outside / "real" / "user.opus")
    files = read_live_session(root, "s3")
    assert files is not None and files.audio == {}


def test_shadowing_pitch_compares_both_lines() -> None:
    same = shadowing_pitch(_sine(220), _sine(220))
    assert same["score"] > 0.9 and same["user"] and same["coach"]
    assert len(same["user"]) <= 400
    assert abs(np.median([f for _, f in same["user"]]) - 220) < 5


def test_retention_deletes_only_old_audio(tmp_path: Path) -> None:
    old = _session(tmp_path, "old", {"partial": False, "mode": "conversation"})
    new = _session(tmp_path, "new", {"partial": False, "mode": "conversation"})
    target = tmp_path.parent / f"{tmp_path.name}-keep.txt"
    target.write_text("keep", encoding="utf-8")
    (old / "user.opus").unlink()
    (old / "user.opus").symlink_to(target)
    past = (NOW - timedelta(hours=25)).timestamp()
    os.utime(old / "done.json", (past, past))
    os.utime(new / "done.json", (NOW.timestamp(), NOW.timestamp()))
    assert cleanup_live_audio(tmp_path, now=NOW) == 2
    assert not (old / "user.opus").is_symlink() and not (old / "coach.opus").exists()
    assert (old / "done.json").exists() and target.read_text(encoding="utf-8") == "keep"
    assert (new / "user.opus").exists()


def test_a_missing_root_does_nothing(tmp_path: Path) -> None:
    assert cleanup_live_audio(tmp_path / "none", now=NOW) == 0


@pytest.mark.db
async def test_partial_session_analysed(session: AsyncSession, tmp_path: Path) -> None:
    _session(tmp_path, "partial-1", {"partial": True, "mode": "shadowing"})
    files = read_live_session(tmp_path, "partial-1")
    assert files is not None

    def decode(path: Path) -> np.ndarray:
        return _sine(220 if path.name == "user.opus" else 230)

    vid = await analyse_live_session(session, files, decode=decode, now=NOW)
    assert vid > 0
    row = await session.get(VoiceSession, vid)
    assert row is not None and row.source == "live" and row.status == "partial"
    assert row.delete_after == files.done_at + timedelta(hours=24)
    assert "shadowing" in (row.transcript or {})


@pytest.mark.db
async def test_scan_records_each_session_once(session: AsyncSession, tmp_path: Path) -> None:
    _session(tmp_path, "scan-1", {"partial": False, "mode": "conversation"})
    _session(tmp_path, "scan-open", None)

    def decode(path: Path) -> np.ndarray:
        return _sine(200)

    first = await scan_live_sessions(session, tmp_path, decode=decode, now=NOW)
    assert len(first) == 1
    assert await scan_live_sessions(session, tmp_path, decode=decode, now=NOW) == []
