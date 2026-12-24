from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from techradar.voice_live.identity import build_allowed_hosts
from techradar.voice_live.pipeline import (
    OfferRequest,
    PipecatVoicePipeline,
    PipelineUnavailableError,
)
from techradar.voice_live.server import VoiceLiveConfig, VoiceLiveServer

OWNER = "me@tailnet.ts.net"
TOKEN = "test-voice-live-token"  # noqa: S105
TAILSCALE_HOST = "brain.tail123.ts.net"

SAMPLE_OFFER: dict[str, Any] = {
    "sdp": "v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\n",
    "type": "offer",
    "brief": {"mode": "conversation", "questions": ["How was your day?"]},
}


class _FakePeer:
    def __init__(self, *, fail_init: bool = False) -> None:
        self.fail_init = fail_init
        self.initialized_sdp: str | None = None
        self.disconnected = False

    async def initialize(self, *, sdp: str, type: str) -> None:
        if self.fail_init:
            raise PipelineUnavailableError("fake transport offline")
        self.initialized_sdp = sdp

    def get_answer(self) -> dict[str, Any]:
        return {"sdp": "v=0\r\ns=answer\r\n", "type": "answer"}

    async def disconnect(self) -> None:
        self.disconnected = True


def _make_server(
    tmp_path: Path,
    *,
    token: str | None = TOKEN,
    owner: str | None = OWNER,
    env: str = "prod",
    fail_peer: bool = False,
) -> tuple[VoiceLiveServer, list[_FakePeer]]:
    peers: list[_FakePeer] = []

    def factory(_offer: OfferRequest, _writer: Any, _prompt: str) -> _FakePeer:
        peer = _FakePeer(fail_init=fail_peer)
        peers.append(peer)
        return peer

    cfg = VoiceLiveConfig(
        host="127.0.0.1",
        port=7860,
        allowed_hosts=build_allowed_hosts(port=7860, tailscale_hosts=[TAILSCALE_HOST]),
        owner_login=owner,
        voice_live_token=token,
        data_dir=tmp_path / "voice-live",
        ollama_base_url="http://127.0.0.1:11435",
        env="dev" if env == "dev" else "prod",
    )
    pipeline = PipecatVoicePipeline(
        ollama_base_url="http://127.0.0.1:11435",
        peer_factory=factory,
    )
    return VoiceLiveServer(cfg, pipeline=pipeline), peers


def test_config_rejects_non_loopback_bind_and_ollama() -> None:
    with pytest.raises(ValueError, match="loopback"):
        VoiceLiveConfig(host="0.0.0.0")  # noqa: S104
    with pytest.raises(ValueError, match="loopback"):
        VoiceLiveConfig(host="192.168.1.50")
    with pytest.raises(ValueError, match="loopback"):
        VoiceLiveConfig(ollama_base_url="http://evil.example:11434")


def test_healthz_enforces_host_allowlist(tmp_path: Path) -> None:
    server, _ = _make_server(tmp_path)
    with TestClient(server.app) as client:
        ok = client.get("/healthz", headers={"Host": "127.0.0.1:7860"})
        assert ok.status_code == 200 and ok.json()["ok"] is True

        ok_local = client.get("/healthz", headers={"Host": "localhost:7860"})
        assert ok_local.status_code == 200

        ok_ts = client.get("/healthz", headers={"Host": TAILSCALE_HOST})
        assert ok_ts.status_code == 200

        bad = client.get("/healthz", headers={"Host": "evil.example"})
        assert bad.status_code == 400


def test_offer_refuses_foreign_host_before_auth_sec51(tmp_path: Path) -> None:
    server, peers = _make_server(tmp_path)
    headers = {
        "Host": "evil.example",
        "X-Voice-Token": TOKEN,
        "Tailscale-User-Login": OWNER,
    }
    with TestClient(server.app) as client:
        resp = client.post("/api/offer", headers=headers, json=SAMPLE_OFFER)
    assert resp.status_code == 400
    assert peers == []


def test_offer_enforces_voice_live_token_and_owner_identity(tmp_path: Path) -> None:
    server, _ = _make_server(tmp_path)
    with TestClient(server.app) as client:
        # Missing token -> 401
        r1 = client.post(
            "/api/offer",
            headers={"Host": "127.0.0.1:7860", "Tailscale-User-Login": OWNER},
            json=SAMPLE_OFFER,
        )
        assert r1.status_code == 401

        # Wrong token -> 401
        r2 = client.post(
            "/api/offer",
            headers={
                "Host": "127.0.0.1:7860",
                "X-Voice-Token": "wrong",
                "Tailscale-User-Login": OWNER,
            },
            json=SAMPLE_OFFER,
        )
        assert r2.status_code == 401

        # Valid token, missing/wrong Tailscale owner -> 403
        r3 = client.post(
            "/api/offer",
            headers={"Host": "127.0.0.1:7860", "X-Voice-Token": TOKEN},
            json=SAMPLE_OFFER,
        )
        assert r3.status_code == 403

        r4 = client.post(
            "/api/offer",
            headers={
                "Host": "127.0.0.1:7860",
                "X-Voice-Token": TOKEN,
                "Tailscale-User-Login": "stranger@example.com",
            },
            json=SAMPLE_OFFER,
        )
        assert r4.status_code == 403


def test_offer_fails_closed_in_prod_without_owner_login(tmp_path: Path) -> None:
    server, _ = _make_server(tmp_path, owner=None, env="prod")
    with TestClient(server.app) as client:
        resp = client.post(
            "/api/offer",
            headers={"Host": "127.0.0.1:7860", "X-Voice-Token": TOKEN},
            json=SAMPLE_OFFER,
        )
    assert resp.status_code == 503


def test_offer_lifecycle_gpu_lease_and_session_writer(tmp_path: Path) -> None:
    server, peers = _make_server(tmp_path)
    auth = {
        "Host": TAILSCALE_HOST,
        "X-Voice-Token": TOKEN,
        "Tailscale-User-Login": OWNER,
    }
    with TestClient(server.app) as client:
        # Path traversal session_id refused.
        bad_sid = client.post(
            "/api/offer",
            headers=auth,
            json={**SAMPLE_OFFER, "session_id": "../escape"},
        )
        assert bad_sid.status_code == 400

        # Valid offer acquires GPU lease and starts session.
        r_ok = client.post(
            "/api/offer",
            headers=auth,
            json={**SAMPLE_OFFER, "session_id": "live-101"},
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["type"] == "answer" and body["session_id"] == "live-101"
        assert server.lease.holder() == "live-101"
        assert len(peers) == 1

        # Second concurrent offer gets 409 while lease is held.
        r_busy = client.post(
            "/api/offer",
            headers=auth,
            json={**SAMPLE_OFFER, "session_id": "live-102"},
        )
        assert r_busy.status_code == 409

        # Ending session writes done.json, disconnects peer, and releases GPU lease.
        r_end = client.post(
            "/api/sessions/live-101/end",
            headers=auth,
            json={"partial": False},
        )
        assert r_end.status_code == 204
        assert peers[0].disconnected is True
        assert not server.lease.is_held()

        done = json.loads(
            (tmp_path / "voice-live" / "live-101" / "done.json").read_text(encoding="utf-8")
        )
        assert done["partial"] is False and done["mode"] == "conversation"


def test_offer_pipeline_failure_marks_partial_and_releases_lease(tmp_path: Path) -> None:
    server, _ = _make_server(tmp_path, fail_peer=True)
    auth = {
        "Host": "127.0.0.1:7860",
        "X-Voice-Token": TOKEN,
        "Tailscale-User-Login": OWNER,
    }
    with TestClient(server.app) as client:
        resp = client.post(
            "/api/offer",
            headers=auth,
            json={**SAMPLE_OFFER, "session_id": "failed-1"},
        )
    assert resp.status_code == 503
    assert not server.lease.is_held()
    done = json.loads(
        (tmp_path / "voice-live" / "failed-1" / "done.json").read_text(encoding="utf-8")
    )
    assert done["partial"] is True


def test_offer_oversized_body_rejected_with_413(tmp_path: Path) -> None:
    server, _ = _make_server(tmp_path)
    auth = {
        "Host": "127.0.0.1:7860",
        "X-Voice-Token": TOKEN,
        "Tailscale-User-Login": OWNER,
    }
    with TestClient(server.app) as client:
        resp = client.post(
            "/api/offer",
            headers={**auth, "Content-Type": "application/json"},
            content=b"{" + b" " * 70_000 + b"}",
        )
    assert resp.status_code == 413


def test_config_from_env_reads_compose_vars_and_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    tok = secrets_dir / "voice_live_token"
    tok.write_text("env-live-token\n", encoding="utf-8")
    tok.chmod(0o600)

    monkeypatch.setenv("TR_ENV", "prod")
    monkeypatch.setenv("TR_VOICE_LIVE_HOST", "127.0.0.1")
    monkeypatch.setenv("TR_VOICE_LIVE_PORT", "7860")
    monkeypatch.setenv("TR_OWNER_LOGIN", OWNER)
    monkeypatch.setenv("TR_PUBLIC_ORIGIN", f"https://{TAILSCALE_HOST}")
    monkeypatch.setenv("TR_SECRETS_DIR", str(secrets_dir))
    monkeypatch.setenv("TR_OLLAMA_BASE_URL", "http://127.0.0.1:11435")
    monkeypatch.setenv("TR_VOICE_LIVE_DIR", str(tmp_path / "vl"))

    cfg = VoiceLiveConfig.from_env()
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 7860
    assert cfg.owner_login == OWNER
    assert cfg.voice_live_token == "env-live-token"  # noqa: S105
    assert TAILSCALE_HOST in cfg.allowed_hosts
    assert "127.0.0.1:7860" in cfg.allowed_hosts
    assert "localhost:7860" in cfg.allowed_hosts


def test_server_shutdown_marks_open_sessions_partial_and_releases_lease(tmp_path: Path) -> None:
    server, peers = _make_server(tmp_path)
    auth = {
        "Host": "127.0.0.1:7860",
        "X-Voice-Token": TOKEN,
        "Tailscale-User-Login": OWNER,
    }
    with TestClient(server.app) as client:
        r = client.post(
            "/api/offer",
            headers=auth,
            json={**SAMPLE_OFFER, "session_id": "drop-mid-call"},
        )
        assert r.status_code == 200
        assert server.lease.holder() == "drop-mid-call"
    # Exiting TestClient triggers lifespan shutdown.
    assert not server.lease.is_held()
    assert peers[0].disconnected is True
    done = json.loads(
        (tmp_path / "voice-live" / "drop-mid-call" / "done.json").read_text(encoding="utf-8")
    )
    assert done["partial"] is True
