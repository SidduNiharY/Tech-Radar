"""Phase 6 Task 9 voice GET routes against the real database (marker `db`, server only).

SEC: SEC-15, SEC-27, SEC-54. Run with `make test-db`.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from techradar.db.models import PronunciationScore, VoiceMetrics, VoiceSession
from techradar.settings import Settings
from tests.api.conftest import AUTH
from tests.api.dbread import read_client_for
from tests.api.dbutil import run_db

pytestmark = pytest.mark.db

TABLES = ("pronunciation_scores", "voice_metrics", "voice_sessions")


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    yield from read_client_for(settings, TABLES)


def _seed() -> list[int]:
    async def go(session: AsyncSession) -> list[int]:
        rows = [
            VoiceSession(
                source="telegram",
                duration_s=60.0,
                status="analysed",
                peaks=[0.1, 0.9],
                audio_path="/data/voice/in/" + "a" * 64 + ".ogg",
            ),
            VoiceSession(source="telegram", duration_s=5.0, status="no_speech"),
        ]
        session.add_all(rows)
        await session.flush()
        first = rows[0].id
        session.add(
            VoiceMetrics(
                session_id=first,
                words_per_min=132.0,
                filler_count=4,
                fillers_per_min=4.0,
                filler_breakdown={"um": 4},
                long_pauses=1,
                avg_sentence_words=10.0,
                type_token_ratio=0.5,
                overused=[["really", 4]],
            )
        )
        session.add_all(
            [
                PronunciationScore(
                    session_id=first, word="world", start_s=0.5, end_s=0.9, score=0.31, flagged=True
                ),
                PronunciationScore(
                    session_id=first,
                    word="hello",
                    start_s=0.0,
                    end_s=0.4,
                    score=0.91,
                    flagged=False,
                ),
            ]
        )
        return [r.id for r in rows]

    return run_db(go)


def test_report_has_metrics_words_in_time_order_and_no_audio_unless_kept(
    client: TestClient,
) -> None:
    first, _second = _seed()
    body = client.get(f"/v1/voice/sessions/{first}", headers=AUTH).json()
    assert body["metrics"]["words_per_min"] == 132.0
    assert [w["word"] for w in body["words"]] == ["hello", "world"]
    assert next(w for w in body["words"] if w["word"] == "world")["flagged"] is True
    assert body["fixes"][0]["kind"] == "pronunciation"
    assert (body["kept"], body["has_audio"]) == (False, False)


def test_audio_404_unless_kept(client: TestClient) -> None:
    first, _second = _seed()
    assert client.get(f"/v1/voice/sessions/{first}/audio", headers=AUTH).status_code == 404
    assert client.get("/v1/voice/sessions/999/audio", headers=AUTH).status_code == 404


def test_list_is_newest_first_with_trend_numbers(client: TestClient) -> None:
    first, second = _seed()
    body = client.get("/v1/voice/sessions", headers=AUTH).json()
    assert [s["id"] for s in body] == [second, first]  # same second: the higher id first
    done = next(s for s in body if s["id"] == first)
    assert done["words_per_min"] == 132.0 and done["avg_pronunciation"] == 0.61
    assert next(s for s in body if s["id"] == second)["words_per_min"] is None


def test_unknown_session_is_404(client: TestClient) -> None:
    assert client.get("/v1/voice/sessions/999", headers=AUTH).status_code == 404
