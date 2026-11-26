"""After-session analysis of live voice sessions (Phase 9 Task 5): attack tests.

A symlink, a swap after the check, an oversized decode, a malformed or huge done.json, a FIFO
as done.json, a future file time, and an unlink error.

SEC: SEC-15, SEC-18, SEC-57.
"""

from __future__ import annotations

import json
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import LiveSession, VoiceSession
from techradar.voice import audio as audio_mod
from techradar.voice import live_jobs
from techradar.voice.live_jobs import (
    UnsafeAudio,
    analyse_live_session,
    cleanup_live_audio,
    decode_live,
    inspect_session,
    load_audio,
    private_audio_copy,
    scan_live_sessions,
    shadowing_pitch,
)

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
SHADOW = {"partial": True, "mode": "shadowing"}


def _session(root: Path, name: str, done: object | None, audio: bool = True) -> Path:
    d = root / name
    d.mkdir(parents=True)
    if audio:
        (d / "user.opus").write_bytes(b"OggS-user")
        (d / "coach.opus").write_bytes(b"OggS-coach")
    if done is not None:
        (d / "done.json").write_text(json.dumps(done), encoding="utf-8")
    return d


def _sine(hz: float, seconds: float = 1.0) -> np.ndarray:
    t = np.arange(int(16_000 * seconds)) / 16_000
    return (0.3 * np.sin(2 * np.pi * hz * t)).astype("float32")


def _ok(_path: Path) -> None:
    return None


# --- done.json ------------------------------------------------------------------------------


def test_reads_a_finished_session(tmp_path: Path) -> None:
    _session(tmp_path, "s1", SHADOW)
    found = inspect_session(tmp_path, "s1")
    assert not isinstance(found, str)
    assert found.done.partial and found.done.mode == "shadowing"
    _session(tmp_path, "open", None)
    assert inspect_session(tmp_path, "open") == "open"


@pytest.mark.parametrize(
    "raw",
    [
        b"{not json",
        b'{"partial": false, "mode": "rm -rf"}',
        b"\xff\xfe\x00",
        b"[" * 10_000,  # a RecursionError in the parser
        b'{"partial": false, "mode": "conversation", "x": "' + b"a" * 20_000 + b'"}',  # too big
    ],
)
def test_malformed_or_huge_done_json_is_rejected(tmp_path: Path, raw: bytes) -> None:
    d = _session(tmp_path, "s1", None)
    (d / "done.json").write_bytes(raw)
    assert inspect_session(tmp_path, "s1") == "bad"


def test_a_fifo_as_done_json_never_hangs(tmp_path: Path) -> None:
    d = _session(tmp_path, "s1", None)
    os.mkfifo(d / "done.json")
    assert inspect_session(tmp_path, "s1") == "bad"


def test_links_are_never_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _session(outside, "real", SHADOW)
    root = tmp_path / "root"
    root.mkdir()
    (root / "linked").symlink_to(outside / "real")
    assert inspect_session(root, "linked") == "bad"
    _session(root, "s2", None)
    (root / "s2" / "done.json").symlink_to(outside / "real" / "done.json")
    assert inspect_session(root, "s2") == "bad"
    for name in ("../outside", "a/b", "", "."):
        assert inspect_session(root, name) == "bad"


# --- audio: one open, a private copy, the copy checked and decoded ----------------------------


def test_symlinked_or_hard_linked_audio_is_refused(tmp_path: Path) -> None:
    outside = tmp_path / "secret.ogg"
    outside.write_bytes(b"OggS-secret")
    d = _session(tmp_path / "root", "s1", SHADOW, audio=False)
    (d / "user.opus").symlink_to(outside)
    os.link(outside, d / "coach.opus")
    with pytest.raises(UnsafeAudio):
        private_audio_copy(tmp_path / "root", "s1", "user.opus")
    with pytest.raises(UnsafeAudio):
        private_audio_copy(tmp_path / "root", "s1", "coach.opus")
    with pytest.raises(UnsafeAudio):
        private_audio_copy(tmp_path / "root", "s1", "done.json")  # not an audio name


def test_a_fifo_or_oversized_audio_is_refused(tmp_path: Path, monkeypatch) -> None:
    d = _session(tmp_path, "s1", SHADOW, audio=False)
    os.mkfifo(d / "user.opus")
    with pytest.raises(UnsafeAudio):
        private_audio_copy(tmp_path, "s1", "user.opus")
    (d / "coach.opus").write_bytes(b"x" * 100)
    monkeypatch.setattr(live_jobs, "MAX_AUDIO_BYTES", 10)
    with pytest.raises(UnsafeAudio):
        private_audio_copy(tmp_path, "s1", "coach.opus")


def test_the_copy_is_private_and_removed(tmp_path: Path) -> None:
    _session(tmp_path, "s1", SHADOW)
    seen: list[Path] = []

    def decode(path: Path) -> np.ndarray:
        seen.append(path)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert path.read_bytes() == b"OggS-user"
        return _sine(220)

    files = inspect_session(tmp_path, "s1")
    assert not isinstance(files, str)
    load_audio(files, "user.opus", decode=decode, probe=_ok)
    assert seen and seen[0].parent != tmp_path / "s1"
    assert not seen[0].parent.exists()


def test_a_swap_after_the_check_is_not_decoded(tmp_path: Path) -> None:
    """The original is replaced by a link to a secret after it was read: the decoder still
    gets the bytes that were checked, from the private copy, never the new file."""
    d = _session(tmp_path, "s1", SHADOW)
    secret = tmp_path / "secret.ogg"
    secret.write_bytes(b"OggS-secret")

    def probe(copy: Path) -> None:
        (d / "user.opus").unlink()
        (d / "user.opus").symlink_to(secret)
        return None

    got: list[bytes] = []
    files = inspect_session(tmp_path, "s1")
    assert not isinstance(files, str)
    load_audio(files, "user.opus", decode=lambda p: got.append(p.read_bytes()) or _sine(220),
               probe=probe)  # fmt: skip
    assert got == [b"OggS-user"]


def test_a_probe_refusal_stops_the_decode(tmp_path: Path) -> None:
    _session(tmp_path, "s1", SHADOW)
    files = inspect_session(tmp_path, "s1")
    assert not isinstance(files, str)

    def decode(_p: Path) -> np.ndarray:
        raise AssertionError("must not decode")

    with pytest.raises(UnsafeAudio):
        load_audio(files, "user.opus", decode=decode, probe=lambda _p: "container 'mp4'")


def test_an_oversized_decode_is_refused(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(live_jobs, "MAX_LIVE_SECONDS", 1)
    _session(tmp_path, "s1", SHADOW)
    files = inspect_session(tmp_path, "s1")
    assert not isinstance(files, str)
    with pytest.raises(UnsafeAudio):
        load_audio(files, "user.opus", decode=lambda _p: _sine(220, 3.0), probe=_ok)


def test_decode_reads_only_a_local_ogg_and_at_most_the_session_maximum(monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_: Any) -> Any:
        calls.append(cmd)
        return SimpleNamespace(stdout=b"")

    monkeypatch.setattr(audio_mod.subprocess, "run", fake_run)
    decode_live(Path("voice-x/note.ogg"))
    cmd = calls[0]
    i = cmd.index("-i")
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert cmd.index("-protocol_whitelist") < i and cmd[cmd.index("-f") + 1] == "ogg"
    assert cmd.index("-f") < i
    assert cmd[cmd.index("-t") + 1] == str(live_jobs.MAX_LIVE_SECONDS)


def test_shadowing_pitch_compares_both_lines() -> None:
    same = shadowing_pitch(_sine(220), _sine(220))
    assert same["score"] > 0.9 and same["user"] and same["coach"]
    assert len(same["user"]) <= 400
    assert abs(np.median([f for _, f in same["user"]]) - 220) < 5


# --- retention: the worker's clock, never a file time ----------------------------------------


class _Rows:
    def __init__(self, names: list[str]) -> None:
        self.names = names

    async def scalars(self, _stmt: Any) -> list[str]:
        return self.names


async def test_retention_uses_the_worker_record_not_file_times(tmp_path: Path) -> None:
    """A future mtime can't keep audio past 24 hours; only rows the worker recorded as old
    (the query filters on created_at) are cleaned, and a link is removed, not its target."""
    old = _session(tmp_path, "old", SHADOW)
    new = _session(tmp_path, "new", SHADOW)
    future = (NOW + timedelta(days=365)).timestamp()
    for p in (old / "done.json", old / "user.opus", old / "coach.opus"):
        os.utime(p, (future, future))
    target = tmp_path.parent / f"{tmp_path.name}-keep.txt"
    target.write_text("keep", encoding="utf-8")
    (old / "user.opus").unlink()
    (old / "user.opus").symlink_to(target)
    removed = await cleanup_live_audio(_Rows(["old", "../x", "missing"]), tmp_path, now=NOW)  # type: ignore[arg-type]
    assert removed == 2
    assert not (old / "user.opus").is_symlink() and not (old / "coach.opus").exists()
    assert target.read_text(encoding="utf-8") == "keep"
    assert (new / "user.opus").exists() and (old / "done.json").exists()


async def test_an_unlink_error_does_not_stop_retention(tmp_path: Path, monkeypatch) -> None:
    a = _session(tmp_path, "a", SHADOW)
    b = _session(tmp_path, "b", SHADOW)
    real_unlink = os.unlink

    def flaky(name: str, *args: Any, **kw: Any) -> None:
        if name == "user.opus":
            raise PermissionError("busy")
        real_unlink(name, *args, **kw)

    monkeypatch.setattr(live_jobs.os, "unlink", flaky)
    removed = await cleanup_live_audio(_Rows(["a", "b"]), tmp_path, now=NOW)  # type: ignore[arg-type]
    assert removed == 2
    assert not (a / "coach.opus").exists() and not (b / "coach.opus").exists()


async def test_a_missing_root_does_nothing(tmp_path: Path) -> None:
    assert await scan_live_sessions(None, tmp_path / "none", now=NOW) == []  # type: ignore[arg-type]


# --- database ---------------------------------------------------------------------------------


def _decode(path: Path) -> np.ndarray:
    return _sine(220 if path.read_bytes() == b"OggS-user" else 230)


@pytest.mark.db
async def test_partial_session_analysed(session: AsyncSession, tmp_path: Path) -> None:
    _session(tmp_path, "partial-1", SHADOW)
    files = inspect_session(tmp_path, "partial-1")
    assert not isinstance(files, str)
    vid = await analyse_live_session(session, files, now=NOW, decode=_decode, probe=_ok)
    assert vid > 0
    row = await session.get(VoiceSession, vid)
    assert row is not None and row.source == "live" and row.status == "partial"
    assert row.delete_after == NOW + timedelta(hours=24)
    assert "shadowing" in (row.transcript or {})


@pytest.mark.db
async def test_scan_records_open_bad_and_finished_once(
    session: AsyncSession, tmp_path: Path
) -> None:
    _session(tmp_path, "scan-ok", {"partial": False, "mode": "conversation"})
    _session(tmp_path, "scan-open", None)
    bad = _session(tmp_path, "scan-bad", None)
    (bad / "done.json").write_bytes(b"[" * 5000)

    first = await scan_live_sessions(session, tmp_path, now=NOW, decode=_decode, probe=_ok)
    assert len(first) == 1
    statuses = dict(
        (await session.execute(
            select(LiveSession.dir, LiveSession.status).where(LiveSession.dir.like("scan-%"))
        )).all()
    )  # fmt: skip
    assert statuses == {"scan-ok": "analysed", "scan-open": "open", "scan-bad": "rejected"}
    assert await scan_live_sessions(session, tmp_path, now=NOW, decode=_decode, probe=_ok) == []


@pytest.mark.db
async def test_one_failing_session_stops_nothing(session: AsyncSession, tmp_path: Path) -> None:
    _session(tmp_path, "fail-a", SHADOW)
    _session(tmp_path, "fail-b", {"partial": False, "mode": "conversation"})

    def decode(path: Path) -> np.ndarray:
        raise RuntimeError("ffmpeg crashed")

    ids = await scan_live_sessions(session, tmp_path, now=NOW, decode=decode, probe=_ok)
    assert len(ids) == 2  # both recorded, their audio marked refused
    rows = (await session.scalars(select(VoiceSession).where(VoiceSession.id.in_(ids)))).all()
    assert all((r.transcript or {}).get("audio_refused") for r in rows)
