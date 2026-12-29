"""Unit tests for 100% local Jarvis voice-turn audio validation and routing."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from techradar.jarvis.turn import TurnDeps, TurnReply
from techradar.voice.jarvis_voice import (
    EMPTY_SPEECH_REPLY,
    MAX_VOICE_TURN_BYTES,
    NO_STT_MODELS_REPLY,
    decode_audio_b64,
    detect_audio_ext,
    process_voice_turn,
)


def test_detect_audio_ext_accepts_known_containers_and_rejects_junk() -> None:
    assert detect_audio_ext(b"OggS" + b"\x00" * 32) == ".ogg"
    assert detect_audio_ext(b"\x1a\x45\xdf\xa3" + b"\x00" * 32) == ".webm"
    assert detect_audio_ext(b"RIFF\x24\x00\x00\x00WAVE" + b"\x00" * 16) == ".wav"
    assert detect_audio_ext(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 16) == ".m4a"
    # Reject arbitrary binary / scripts / oversized blobs
    assert detect_audio_ext(b"#!/bin/sh\necho hi") is None
    assert detect_audio_ext(b"short") is None
    assert detect_audio_ext(b"OggS" + b"\x00" * MAX_VOICE_TURN_BYTES) is None


def test_decode_audio_b64_validates_encoding_and_magic() -> None:
    ogg_b64 = base64.b64encode(b"OggS" + b"\x01" * 24).decode("ascii")
    raw, ext = decode_audio_b64(ogg_b64)
    assert ext == ".ogg"
    assert raw.startswith(b"OggS")

    with pytest.raises(ValueError, match="Invalid base64"):
        decode_audio_b64("!!!not-base64!!!")

    bad_b64 = base64.b64encode(b"<html>not audio</html>").decode("ascii")
    with pytest.raises(ValueError, match="Unsupported"):
        decode_audio_b64(bad_b64)


class _FakeSession:
    def __init__(self, mine: SimpleNamespace) -> None:
        self.mine = mine
        self.added: list[object] = []
        self.stored: SimpleNamespace | None = None

    async def get(self, _model: object, pk: int) -> object | None:
        return self.mine if pk == self.mine.id else None

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None

    async def execute(self, *_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(scalar_one_or_none=lambda: self.stored)


@pytest.mark.asyncio
async def test_process_voice_turn_fails_closed_honestly_without_stt_weights(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = SimpleNamespace(id=7, session_id=1, role="me", text="[voice clip]")
    session = _FakeSession(mine)
    ogg_b64 = base64.b64encode(b"OggS" + b"\x01" * 24).decode("ascii")
    stored_replies: list[TurnReply] = []

    async def fake_store(_sess: object, _mine: object, reply: TurnReply, _now: datetime) -> None:
        stored_replies.append(reply)

    monkeypatch.setattr("techradar.voice.jarvis_voice.store_reply", fake_store)

    def fake_transcode(_raw: bytes, _ext: str, d: Path) -> Path:
        wav = d / "in.wav"
        wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
        return wav

    reply = await process_voice_turn(
        session,  # type: ignore[arg-type]
        7,
        ogg_b64,
        TurnDeps(completer=object()),  # type: ignore[arg-type]
        tmp_path / "missing-models",
        datetime.now(UTC),
        transcode_fn=fake_transcode,
    )
    assert reply.say == NO_STT_MODELS_REPLY
    assert len(stored_replies) == 1


@pytest.mark.asyncio
async def test_process_voice_turn_transcribes_runs_turn_and_attaches_local_tts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = SimpleNamespace(id=9, session_id=2, role="me", text="[voice clip]")
    stored_row = SimpleNamespace(reply={})
    session = _FakeSession(mine)
    session.stored = stored_row
    ogg_b64 = base64.b64encode(b"OggS" + b"\x02" * 24).decode("ascii")

    async def fake_run_turn(
        _sess: object, turn_id: int, _deps: object, _now: datetime
    ) -> TurnReply:
        assert mine.text == "what is my plan today"
        return TurnReply(turn_id=turn_id, say="You have two GATE revision blocks today.")

    monkeypatch.setattr("techradar.voice.jarvis_voice.run_turn", fake_run_turn)

    async def fake_existing(_sess: object, _turn_id: int) -> SimpleNamespace:
        return stored_row

    monkeypatch.setattr("techradar.jarvis.turn.existing_reply", fake_existing)

    def fake_transcode(_raw: bytes, _ext: str, d: Path) -> Path:
        wav = d / "in.wav"
        wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
        return wav

    reply = await process_voice_turn(
        session,  # type: ignore[arg-type]
        9,
        ogg_b64,
        TurnDeps(completer=object()),  # type: ignore[arg-type]
        tmp_path,
        datetime.now(UTC),
        transcode_fn=fake_transcode,
        transcribe_fn=lambda _w, _m: "  what is my plan today  ",
        synthesize_fn=lambda _t, _m, _d: ("T2dnUw==", "audio/ogg"),
    )
    assert reply.transcript == "what is my plan today"
    assert reply.say == "You have two GATE revision blocks today."
    assert reply.audio_b64 == "T2dnUw=="
    assert reply.audio_mime == "audio/ogg"
    assert stored_row.reply["transcript"] == "what is my plan today"
    assert stored_row.reply["audio_b64"] == "T2dnUw=="


@pytest.mark.asyncio
async def test_process_voice_turn_handles_empty_speech(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = SimpleNamespace(id=11, session_id=3, role="me", text="[voice clip]")
    session = _FakeSession(mine)
    ogg_b64 = base64.b64encode(b"OggS" + b"\x03" * 24).decode("ascii")

    async def fake_store(_sess: object, _mine: object, _reply: TurnReply, _now: datetime) -> None:
        return None

    monkeypatch.setattr("techradar.voice.jarvis_voice.store_reply", fake_store)

    def fake_transcode(_raw: bytes, _ext: str, d: Path) -> Path:
        wav = d / "in.wav"
        wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
        return wav

    reply = await process_voice_turn(
        session,  # type: ignore[arg-type]
        11,
        ogg_b64,
        TurnDeps(completer=object()),  # type: ignore[arg-type]
        tmp_path,
        datetime.now(UTC),
        transcode_fn=fake_transcode,
        transcribe_fn=lambda _w, _m: "   ",
    )
    assert reply.say == EMPTY_SPEECH_REPLY
