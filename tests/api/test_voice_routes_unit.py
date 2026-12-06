"""Phase 6 Task 9 voice routes (GET only), without a database. SEC: SEC-15, SEC-27, SEC-54.

The SQL is checked in test_voice_routes.py (marker `db`).
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from techradar.api.main import create_app
from techradar.api.routes.voice import report_from_rows
from techradar.db.models import PronunciationScore, VoiceMetrics, VoiceSession
from tests.api.conftest import AUTH, FakeDefer, api_settings, use_fakes
from tests.api.readfakes import ScriptedSession

CREATED = datetime(2026, 11, 21, 18, 0, tzinfo=UTC)
OGG = b"OggS" + b"\x00" * 60
OGG_NAME = hashlib.sha256(OGG).hexdigest() + ".ogg"


def _session_row(sid: int = 1, **kw: Any) -> VoiceSession:
    row = VoiceSession(
        source="telegram",
        duration_s=62.5,
        status=kw.pop("status", "analysed"),
        audio_path=kw.pop("audio_path", None),
        kept=kw.pop("kept", False),
        peaks=kw.pop("peaks", [0.1, 0.5, 1.0]),
        transcript=None,
    )
    row.id = sid
    row.created_at = CREATED
    return row


def _metrics_row(sid: int = 1, **kw: Any) -> VoiceMetrics:
    base: dict[str, Any] = {
        "session_id": sid,
        "words_per_min": 132.0,
        "filler_count": 9,
        "fillers_per_min": 4.0,
        "filler_breakdown": {"um": 6, "like": 3},
        "long_pauses": 2,
        "avg_sentence_words": 11.5,
        "type_token_ratio": 0.6,
        "overused": [["really", 5]],
    }
    base.update(kw)
    return VoiceMetrics(**base)


def _score(word: str, score: float, flagged: bool, start: float = 0.0) -> PronunciationScore:
    return PronunciationScore(
        session_id=1, word=word, start_s=start, end_s=start + 0.4, score=score, flagged=flagged
    )


def _client(settings, session: ScriptedSession) -> TestClient:
    app = create_app(settings)
    use_fakes(app, session, FakeDefer())
    return TestClient(app)


# --- the report -------------------------------------------------------------------------


def test_report_has_metrics_fixes_words_and_peaks() -> None:
    words = [_score("world", 0.31, True), _score("hello", 0.9, False, 0.5)]
    r = report_from_rows(_session_row(), _metrics_row(), words)
    assert r.metrics is not None and r.metrics.words_per_min == 132.0
    assert [(w.word, w.score, w.flagged) for w in r.words] == [
        ("world", 0.31, True),
        ("hello", 0.9, False),
    ]
    assert r.fixes and r.fixes[0].kind == "pronunciation"  # a flagged word is the top fix
    assert len(r.fixes) <= 3
    assert (r.peaks, r.duration_s, r.kept, r.has_audio) == ([0.1, 0.5, 1.0], 62.5, False, False)


def test_report_without_metrics_is_empty_not_an_error() -> None:
    r = report_from_rows(_session_row(status="failed"), None, [])
    assert (r.metrics, r.fixes, r.words, r.status) == (None, [], [], "failed")


def test_has_audio_needs_kept_and_a_stored_note() -> None:
    kept = _session_row(kept=True, audio_path=f"/data/voice/in/{OGG_NAME}")
    assert report_from_rows(kept, None, []).has_audio is True
    assert report_from_rows(_session_row(kept=True), None, []).has_audio is False
    assert report_from_rows(_session_row(audio_path=f"/x/{OGG_NAME}"), None, []).has_audio is False
    odd = _session_row(kept=True, audio_path="/etc/passwd")
    assert report_from_rows(odd, None, []).has_audio is False


def test_bad_peaks_and_overused_are_dropped_not_fatal() -> None:
    row = _session_row(peaks=[0.2, "x", None, 7, -1, True, 0.4] + [0.1] * 5000)
    m = _metrics_row(overused=[["fine", 3], "junk", [1, 2], ["x"]])
    r = report_from_rows(row, m, [])
    assert r.peaks[:3] == [0.2, 1.0, 0.0] and len(r.peaks) <= 2000
    assert r.metrics is not None and r.metrics.overused == [("fine", 3)]


def test_report_route(settings) -> None:
    session = ScriptedSession(
        [_score("world", 0.31, True)],
        rows={(VoiceSession, 1): _session_row(), (VoiceMetrics, 1): _metrics_row()},
    )
    c = _client(settings, session)
    body = c.get("/v1/voice/sessions/1", headers=AUTH).json()
    assert body["metrics"]["words_per_min"] == 132.0
    assert body["words"] == [
        {"word": "world", "start_s": 0.0, "end_s": 0.4, "score": 0.31, "flagged": True}
    ]
    assert body["has_audio"] is False and body["kept"] is False
    assert "transcript" not in body and "audio_path" not in body
    assert session.wrote_nothing() and session.only_selects()


@pytest.mark.parametrize("bad", ["0", "-1", str(2**63), "x", "1.5"])
def test_report_ids_are_bounded_positive_numbers(settings, bad: str) -> None:
    c = _client(settings, ScriptedSession())
    for suffix in ("", "/audio"):
        assert c.get(f"/v1/voice/sessions/{bad}{suffix}", headers=AUTH).status_code == 422


def test_unknown_session_is_404(settings) -> None:
    c = _client(settings, ScriptedSession())
    assert c.get("/v1/voice/sessions/9", headers=AUTH).status_code == 404
    assert c.get("/v1/voice/sessions/9/audio", headers=AUTH).status_code == 404


# --- the list ---------------------------------------------------------------------------


def test_session_list(settings) -> None:
    session = ScriptedSession(
        [(_session_row(1), 130.0, 3.5), (_session_row(2, status="failed"), None, None)],
        [(1, 0.82)],
    )
    c = _client(settings, session)
    body = c.get("/v1/voice/sessions", headers=AUTH).json()
    assert [s["id"] for s in body] == [1, 2]
    assert body[0]["words_per_min"] == 130.0 and body[0]["avg_pronunciation"] == 0.82
    assert body[1]["status"] == "failed" and body[1]["words_per_min"] is None
    assert body[1]["avg_pronunciation"] is None
    assert session.only_selects()


def test_empty_list_is_an_empty_list(settings) -> None:
    c = _client(settings, ScriptedSession([]))
    assert c.get("/v1/voice/sessions", headers=AUTH).json() == []


# --- the audio --------------------------------------------------------------------------


def stored(tmp_path: Path) -> str:
    """Where the intake keeps a note, as the database stores it."""
    return str(tmp_path / "data" / "voice" / "in" / OGG_NAME)


def _audio_client(tmp_path: Path, secrets_dir: Path, row: VoiceSession, write: bool = True):
    data = tmp_path / "data"
    if write:
        (data / "voice" / "in").mkdir(parents=True, exist_ok=True)
        (data / "voice" / "in" / OGG_NAME).write_bytes(OGG)
    app = create_app(api_settings(secrets_dir, data_dir=data))
    use_fakes(app, ScriptedSession(rows={(VoiceSession, 1): row}), FakeDefer())
    return TestClient(app), data


def test_audio_404_unless_kept(tmp_path: Path, secrets_dir: Path) -> None:
    row = _session_row(kept=False, audio_path=stored(tmp_path))
    c, _ = _audio_client(tmp_path, secrets_dir, row)
    assert c.get("/v1/voice/sessions/1/audio", headers=AUTH).status_code == 404


def test_kept_audio_is_served_as_ogg_and_never_cached(tmp_path: Path, secrets_dir: Path) -> None:
    row = _session_row(kept=True, audio_path=stored(tmp_path))
    c, _ = _audio_client(tmp_path, secrets_dir, row)
    r = c.get("/v1/voice/sessions/1/audio", headers=AUTH)
    assert r.status_code == 200 and r.content == OGG
    assert r.headers["content-type"] == "audio/ogg"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in r.headers["cache-control"]


def test_audio_path_in_the_database_is_not_trusted(tmp_path: Path, secrets_dir: Path) -> None:
    """Only a hash-named note directly in voice/in is served, whatever the row says."""
    good = stored(tmp_path)
    for bad in (
        "/etc/passwd",
        "../../etc/passwd",
        good.replace("/in/", "/in/../"),
        good.replace("/voice/", "/other/"),
        good[:-4],
        good.replace(OGG_NAME, OGG_NAME.upper()),
    ):
        row = _session_row(kept=True, audio_path=bad)
        c, _ = _audio_client(tmp_path, secrets_dir, row)  # the real note exists
        assert c.get("/v1/voice/sessions/1/audio", headers=AUTH).status_code == 404, bad


def test_a_planted_link_or_changed_file_is_404(tmp_path: Path, secrets_dir: Path) -> None:
    row = _session_row(kept=True, audio_path=stored(tmp_path))
    c, data = _audio_client(tmp_path, secrets_dir, row)
    note = data / "voice" / "in" / OGG_NAME
    note.write_bytes(OGG + b"changed")  # no longer hashes to its name
    assert c.get("/v1/voice/sessions/1/audio", headers=AUTH).status_code == 404
    note.unlink()
    secret = tmp_path / "secret.ogg"
    secret.write_bytes(OGG)
    note.symlink_to(secret)
    assert c.get("/v1/voice/sessions/1/audio", headers=AUTH).status_code == 404


# --- cached word pronunciations -----------------------------------------------------------


def test_word_audio(tmp_path: Path, secrets_dir: Path) -> None:
    data = tmp_path / "data"
    (data / "voice" / "words").mkdir(parents=True)
    (data / "voice" / "words" / "world.ogg").write_bytes(OGG)
    app = create_app(api_settings(secrets_dir, data_dir=data))
    use_fakes(app, ScriptedSession(), FakeDefer())
    c = TestClient(app)
    r = c.get("/v1/voice/words/world", headers=AUTH)
    assert r.status_code == 200 and r.content == OGG and r.headers["content-type"] == "audio/ogg"
    assert c.get("/v1/voice/words/unknown", headers=AUTH).status_code == 404


@pytest.mark.parametrize("bad", ["..", "a.b", "A", "a_b", "x" * 41, "%2e%2e", "a%2Fb", "-"])
def test_word_slug_is_a_plain_word(tmp_path: Path, secrets_dir: Path, bad: str) -> None:
    app = create_app(api_settings(secrets_dir, data_dir=tmp_path))
    use_fakes(app, ScriptedSession(), FakeDefer())
    assert TestClient(app).get(f"/v1/voice/words/{bad}", headers=AUTH).status_code in (404, 422)


def test_word_link_is_not_followed(tmp_path: Path, secrets_dir: Path) -> None:
    data = tmp_path / "data"
    (data / "voice" / "words").mkdir(parents=True)
    outside = tmp_path / "outside.ogg"
    outside.write_bytes(OGG)
    (data / "voice" / "words" / "world.ogg").symlink_to(outside)
    app = create_app(api_settings(secrets_dir, data_dir=data))
    use_fakes(app, ScriptedSession(), FakeDefer())
    assert TestClient(app).get("/v1/voice/words/world", headers=AUTH).status_code == 404
