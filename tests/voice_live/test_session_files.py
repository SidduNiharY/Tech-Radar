from __future__ import annotations

import json
from pathlib import Path

import pytest

from techradar.voice.live_jobs import inspect_session
from techradar.voice_live.session_files import SessionWriter, validate_session_id


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        ".",
        "..",
        "../outside",
        "a/b",
        r"a\b",
        "s1\x00evil",
        "bad id",
        "s" * 65,
        "id.with.dot",
    ],
)
def test_validate_session_id_blocks_path_traversal(tmp_path: Path, bad_id: str) -> None:
    with pytest.raises(ValueError):
        validate_session_id(bad_id)
    with pytest.raises(ValueError):
        SessionWriter(tmp_path, bad_id)


def test_session_writer_writes_all_artifacts_and_done_last(tmp_path: Path) -> None:
    w = SessionWriter(tmp_path, "sess_01", mode="shadowing")
    assert inspect_session(tmp_path, "sess_01") == "open"

    w.write_user_audio(b"OggS-user-1")
    w.write_user_audio(b"-chunk2")
    w.write_coach_audio(b"OggS-coach-1")
    w.add_transcript("user", "Hello coach", ts=1.2)
    w.add_transcript("coach", "Hello! Ready to shadow?", ts=2.4)
    w.add_event("started", {"mode": "shadowing"}, ts=1.0)
    assert not (tmp_path / "sess_01" / "done.json").exists()

    done_path = w.close(partial=False)
    assert done_path == tmp_path / "sess_01" / "done.json"
    assert (tmp_path / "sess_01" / "user.opus").read_bytes() == b"OggS-user-1-chunk2"
    assert (tmp_path / "sess_01" / "coach.opus").read_bytes() == b"OggS-coach-1"

    transcript = json.loads((tmp_path / "sess_01" / "transcript.json").read_text(encoding="utf-8"))
    assert len(transcript) == 2 and transcript[0]["role"] == "user"
    events = json.loads((tmp_path / "sess_01" / "events.json").read_text(encoding="utf-8"))
    assert events[0]["kind"] == "started"

    done = json.loads(done_path.read_text(encoding="utf-8"))
    assert done == {"session_id": "sess_01", "mode": "shadowing", "partial": False}

    # Interoperates seamlessly with Phase 9 Task 5 live_jobs.inspect_session!
    found = inspect_session(tmp_path, "sess_01")
    assert not isinstance(found, str)
    assert found.done.mode == "shadowing" and found.done.partial is False

    # Closing again is idempotent and does not overwrite partial flag.
    w.close(partial=True)
    assert json.loads(done_path.read_text(encoding="utf-8"))["partial"] is False


def test_session_writer_marks_partial_on_disconnect_and_exception(tmp_path: Path) -> None:
    w = SessionWriter(tmp_path, "s-partial", mode="conversation")
    w.close(partial=True)
    done = json.loads((tmp_path / "s-partial" / "done.json").read_text(encoding="utf-8"))
    assert done["partial"] is True
    assert (tmp_path / "s-partial" / "user.opus").exists()
    assert (tmp_path / "s-partial" / "coach.opus").exists()

    with pytest.raises(RuntimeError), SessionWriter(tmp_path, "s-crash", mode="debate") as sw:
        sw.add_event("connected")
        raise RuntimeError("client disconnected")
    crashed_done = json.loads((tmp_path / "s-crash" / "done.json").read_text(encoding="utf-8"))
    assert crashed_done["partial"] is True
    assert crashed_done["mode"] == "debate"


def test_session_writer_refuses_symlinks_and_caps_audio(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "sessions"
    root.mkdir()
    (root / "linked").symlink_to(outside)
    with pytest.raises(ValueError):
        SessionWriter(root, "linked")

    w = SessionWriter(root, "capped", max_audio_bytes=10)
    w.write_user_audio(b"12345")
    with pytest.raises(ValueError, match="exceeded cap"):
        w.write_user_audio(b"123456")
