from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from techradar.settings import SecretError
from techradar.voice_live.identity import (
    DEFAULT_ALLOWED_HOSTS,
    build_allowed_hosts,
    host_ok,
    load_voice_live_token,
    owner_ok,
    token_ok,
)


def test_build_allowed_hosts_defaults_and_tailscale() -> None:
    hosts = build_allowed_hosts(
        port=7860,
        tailscale_hosts=["mybox.tail123.ts.net", "*.evil.example", "bad host"],
        public_origin="https://brain.tail123.ts.net",
    )
    assert "127.0.0.1:7860" in hosts
    assert "localhost:7860" in hosts
    assert "mybox.tail123.ts.net" in hosts
    assert "brain.tail123.ts.net" in hosts
    assert "*.evil.example" not in hosts
    assert "bad host" not in hosts


def test_host_ok_strict_matching() -> None:
    allowed = (*DEFAULT_ALLOWED_HOSTS, "brain.tail123.ts.net")
    assert host_ok("127.0.0.1:7860", allowed)
    assert host_ok("LOCALHOST:7860", allowed)
    assert host_ok("brain.tail123.ts.net", allowed)
    assert not host_ok(None, allowed)
    assert not host_ok("", allowed)
    assert not host_ok("evil.example", allowed)
    assert not host_ok("127.0.0.1:7860,evil.example", allowed)
    assert not host_ok("brain.tail123.ts.net.evil.example", allowed)


def test_owner_ok() -> None:
    assert owner_ok({"Tailscale-User-Login": "me@example.com"}, "me@example.com")
    assert owner_ok({"tailscale-user-login": "me@example.com"}, "me@example.com")
    assert not owner_ok({}, "me@example.com")
    assert not owner_ok({"Tailscale-User-Login": "stranger@example.com"}, "me@example.com")
    assert not owner_ok({"Tailscale-User-Login": "me@example.com"}, "")


def test_token_ok() -> None:
    assert token_ok({}, None)
    assert token_ok({"X-Voice-Token": "secret-tok"}, "secret-tok")
    assert token_ok({"x-voice-token": "secret-tok"}, "secret-tok")
    assert not token_ok({}, "secret-tok")
    assert not token_ok({"X-Voice-Token": "wrong"}, "secret-tok")


def test_load_voice_live_token_permissions(tmp_path: Path) -> None:
    assert load_voice_live_token(tmp_path) is None

    tok = tmp_path / "voice_live_token"
    tok.write_text("my-secret-token\n", encoding="utf-8")
    tok.chmod(0o600)
    assert load_voice_live_token(tmp_path) == "my-secret-token"

    tok.chmod(0o644)
    with pytest.raises(SecretError):
        load_voice_live_token(tmp_path)


def test_voice_live_briefs_import_does_not_pull_httpx_or_runtime_modules() -> None:
    """Lean API images import `voice_live.briefs` without `httpx`, `jarvis_mode`, or `server`."""
    code = (
        "import sys; sys.modules['httpx'] = None; "
        "import techradar.voice_live.briefs; "
        "assert 'techradar.voice_live.jarvis_mode' not in sys.modules; "
        "assert 'techradar.voice_live.server' not in sys.modules; "
        "assert 'techradar.voice_live.pipeline' not in sys.modules"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
