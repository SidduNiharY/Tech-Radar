"""Unit tests for real-time WebRTC live voice VAD, streaming, and Tailscale browser auth."""

from __future__ import annotations

import struct
from pathlib import Path

from starlette.testclient import TestClient

from techradar.voice_live.identity import build_allowed_hosts, same_origin_tailscale_browser_ok
from techradar.voice_live.pipeline import (
    OfferRequest,
    PipecatVoicePipeline,
    _default_smallwebrtc_peer,
    validate_live_llm_model,
)
from techradar.voice_live.server import VoiceLiveConfig, VoiceLiveServer
from techradar.voice_live.session_files import SessionWriter
from techradar.voice_live.webrtc_peer import (
    AdaptiveEnergyVAD,
    SentenceStreamSplitter,
    _select_ice_addresses,
    clean_live_subtitle,
    encode_pcm16_chunks,
    strip_mermaid_blocks,
)


def _pcm_chunk(amplitude: int, samples: int = 1600) -> bytes:
    return struct.pack(f"<{samples}h", *([amplitude] * samples))


def test_adaptive_vad_detects_speech_end_and_barge_in() -> None:
    vad = AdaptiveEnergyVAD(silence_ms=300, min_speech_ms=100, barge_in_ms=100)
    # Ambient silence calibrates noise floor without triggering
    for _ in range(3):
        r = vad.push(_pcm_chunk(50))
        assert not r.speech_started and r.utterance_pcm is None

    # Sustained speech starts utterance
    r1 = vad.push(_pcm_chunk(4000))
    assert r1.speech_started is True
    assert r1.barge_in is False

    # More speech followed by 300ms silence emits finished PCM buffer
    vad.push(_pcm_chunk(3500))
    finished = None
    for _ in range(5):
        res = vad.push(_pcm_chunk(30))
        if res.utterance_pcm is not None:
            finished = res.utterance_pcm
            break
    assert finished is not None and len(finished) > 0

    # Speaking loudly while Jarvis talks triggers immediate barge-in
    barge = vad.push(_pcm_chunk(6000), bot_speaking=True)
    assert barge.barge_in is True and barge.speech_started is True


def test_sentence_stream_splitter_streams_prose_and_extracts_mermaid() -> None:
    splitter = SentenceStreamSplitter(min_sentence_chars=15)
    tokens = [
        "Hybrid search combines ",
        "BM25 and vector retrieval. ",
        "```mermaid\n",
        "flowchart LR\n  A[Query] --> B[Search]\n",
        "```\n",
        "Then the reranker picks the best excerpts!",
    ]
    all_sents: list[str] = []
    all_diags: list[str] = []
    for tok in tokens:
        s, d = splitter.feed(tok)
        all_sents.extend(s)
        all_diags.extend(d)
    s_end, d_end = splitter.flush()
    all_sents.extend(s_end)
    all_diags.extend(d_end)

    assert len(all_sents) == 2
    assert "Hybrid search combines BM25 and vector retrieval." in all_sents[0]
    assert "reranker" in all_sents[1]
    assert len(all_diags) == 1
    assert "A[Query] --> B[Search]" in all_diags[0]


def test_strip_mermaid_blocks_keeps_clean_spoken_prose() -> None:
    spoken, diagrams = strip_mermaid_blocks(
        "Here is the flow.\n```mermaid\ngraph TD\nA-->B\n```\nIt runs locally."
    )
    assert spoken == "Here is the flow. It runs locally."
    assert diagrams == ["graph TD\nA-->B"]


def test_same_origin_tailscale_browser_auth_allows_owner_without_browser_secret(
    tmp_path: Path,
) -> None:
    origin = "https://jarvis.tail3f5210.ts.net"
    assert same_origin_tailscale_browser_ok(
        {
            "Host": "jarvis.tail3f5210.ts.net",
            "Origin": origin,
            "X-TR-Request": "1",
        },
        origin,
    )
    # Wrong Origin or missing X-TR-Request or loopback Host must NOT bypass X-Voice-Token
    assert not same_origin_tailscale_browser_ok(
        {"Host": "jarvis.tail3f5210.ts.net", "Origin": "https://evil.example", "X-TR-Request": "1"},
        origin,
    )
    assert not same_origin_tailscale_browser_ok(
        {"Host": "127.0.0.1:7860", "Origin": origin, "X-TR-Request": "1"},
        origin,
    )

    class _FakePeer:
        async def initialize(self, *, sdp: str, type: str) -> None:
            self.sdp = sdp

        def get_answer(self) -> dict[str, str]:
            return {"sdp": "v=0\r\ns=answer\r\n", "type": "answer"}

        async def disconnect(self) -> None:
            return None

    cfg = VoiceLiveConfig(
        host="127.0.0.1",
        port=7860,
        allowed_hosts=build_allowed_hosts(port=7860, public_origin=origin),
        public_origin=origin,
        owner_login="owner@example.com",
        voice_live_token="secret-token-never-in-browser",  # noqa: S106
        data_dir=tmp_path / "voice-live",
        env="prod",
    )
    pipeline = PipecatVoicePipeline(peer_factory=lambda _o, _w, _p: _FakePeer())
    server = VoiceLiveServer(cfg, pipeline=pipeline)

    offer = OfferRequest(
        sdp="v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\n",
        type="offer",
        brief={"mode": "conversation"},  # type: ignore[arg-type]
        jarvis=True,
    ).model_dump()

    with TestClient(server.app) as client:
        # Verified Tailscale Serve browser owner succeeds without X-Voice-Token
        ok = client.post(
            "/api/offer",
            headers={
                "Host": "jarvis.tail3f5210.ts.net",
                "Origin": origin,
                "X-TR-Request": "1",
                "Tailscale-User-Login": "owner@example.com",
            },
            json=offer,
        )
        assert ok.status_code == 200
        assert ok.json()["type"] == "answer"

        # Stranger on Tailscale Serve STILL gets 403
        stranger = client.post(
            "/api/offer",
            headers={
                "Host": "jarvis.tail3f5210.ts.net",
                "Origin": origin,
                "X-TR-Request": "1",
                "Tailscale-User-Login": "stranger@example.com",
            },
            json=offer,
        )
        assert stranger.status_code == 403

        # Loopback caller without X-Voice-Token STILL gets 401
        loopback_no_tok = client.post(
            "/api/offer",
            headers={
                "Host": "127.0.0.1:7860",
                "Tailscale-User-Login": "owner@example.com",
            },
            json=offer,
        )
        assert loopback_no_tok.status_code == 401


async def test_default_peer_resolves_model_root_from_session_writer_root(tmp_path: Path) -> None:
    writer = SessionWriter(tmp_path / "voice-live", "sess-root-check")
    offer = OfferRequest(
        sdp="v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\n",
        type="offer",
        brief={"mode": "conversation"},  # type: ignore[arg-type]
        jarvis=True,
    )
    peer = await _default_smallwebrtc_peer(offer, writer, "You are Jarvis.")
    assert peer._model_root == tmp_path / "voice-live" / "models"  # type: ignore[attr-defined]
    await peer.disconnect()


def test_select_ice_addresses_prefers_tailscale_and_loopback() -> None:
    addrs = ["172.18.0.1", "192.168.29.42", "100.104.211.78", "127.0.0.1", "fe80::1"]
    assert _select_ice_addresses(addrs) == ["100.104.211.78", "127.0.0.1"]
    # Without a Tailscale IP, keep all local addresses intact
    local_only = ["192.168.1.5", "127.0.0.1"]
    assert _select_ice_addresses(local_only) == local_only


async def test_server_releases_gpu_lease_automatically_on_peer_disconnect(tmp_path: Path) -> None:
    origin = "https://jarvis.tail3f5210.ts.net"
    cfg = VoiceLiveConfig(
        host="127.0.0.1",
        port=7860,
        allowed_hosts=build_allowed_hosts(port=7860, public_origin=origin),
        public_origin=origin,
        owner_login="owner@example.com",
        voice_live_token="secret-token-never-in-browser",  # noqa: S106
        data_dir=tmp_path / "voice-live",
        env="prod",
    )
    server = VoiceLiveServer(cfg)
    writer = SessionWriter(cfg.data_dir, "sess-auto-drop")
    assert server.lease.acquire("sess-auto-drop") is True
    server._writers["sess-auto-drop"] = writer

    await server._on_session_disconnected("sess-auto-drop")
    assert server.lease.is_held() is False
    assert "sess-auto-drop" not in server._writers
    assert writer.closed is True


def test_clean_live_subtitle_hides_complete_and_partial_mermaid_fences() -> None:
    assert clean_live_subtitle("Hello **Siddu**! ```mermaid\ngraph TD\nA-->B") == "Hello Siddu!"
    assert (
        clean_live_subtitle("First part.\n```mermaid\nflowchart LR\nA-->B\n```\nSecond part.")
        == "First part. Second part."
    )


def test_encode_pcm16_chunks_splits_large_audio_safely() -> None:
    import base64

    import numpy as np

    samples = np.linspace(-0.5, 0.5, 24_000, dtype=np.float32)  # 48,000 raw PCM16 bytes
    chunks = encode_pcm16_chunks(samples, chunk_bytes=16_000)
    assert len(chunks) == 3
    decoded = b"".join(base64.b64decode(c) for c in chunks)
    assert len(decoded) == 48_000


def test_validate_live_llm_model_enforces_approved_allowlist() -> None:
    import pytest

    assert validate_live_llm_model(None, "gemma4:e2b-it-qat") == "gemma4:e2b-it-qat"
    assert validate_live_llm_model("qwen3.5:4b", "gemma4:e2b-it-qat") == "qwen3.5:4b"
    with pytest.raises(ValueError, match="SEC-23"):
        validate_live_llm_model("unapproved:latest", "gemma4:e2b-it-qat")
