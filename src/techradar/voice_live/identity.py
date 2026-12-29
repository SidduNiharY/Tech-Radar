"""Host allowlist, Tailscale identity, and token checks for `voice-live` (SEC-27, SEC-51)."""

from __future__ import annotations

import secrets
from collections.abc import Mapping, Sequence
from pathlib import Path
from urllib.parse import urlsplit

from techradar.settings import SecretError, read_secret

DEFAULT_VOICE_LIVE_PORT = 7860
DEFAULT_ALLOWED_HOSTS: tuple[str, ...] = ("127.0.0.1:7860", "localhost:7860")
PLACEHOLDER_OWNER = "owner@local"


def _normalize_host_entry(raw: str) -> str | None:
    cleaned = raw.strip().lower()
    if not cleaned or "*" in cleaned or any(ch.isspace() for ch in cleaned):
        return None
    if "/" in cleaned or "\\" in cleaned or "@" in cleaned:
        return None
    return cleaned


def build_allowed_hosts(
    *,
    port: int = DEFAULT_VOICE_LIVE_PORT,
    tailscale_hosts: Sequence[str] = (),
    public_origin: str | None = None,
) -> tuple[str, ...]:
    """Build the strict SEC-51 Host allowlist for `voice-live`."""
    entries: list[str] = [f"127.0.0.1:{port}", f"localhost:{port}"]

    if public_origin:
        parsed = urlsplit(public_origin.strip())
        if parsed.scheme in {"http", "https"} and parsed.hostname:
            netloc = parsed.netloc.lower()
            host_only = parsed.hostname.lower()
            for candidate in (netloc, host_only):
                norm = _normalize_host_entry(candidate)
                if norm and norm not in entries:
                    entries.append(norm)

    for item in tailscale_hosts:
        norm = _normalize_host_entry(item)
        if norm and norm not in entries:
            entries.append(norm)

    return tuple(entries)


def host_ok(host: str | None, allowed: Sequence[str]) -> bool:
    """Return True iff `host` matches an exact entry in `allowed` (SEC-51)."""
    if not host:
        return False
    norm = _normalize_host_entry(host)
    if norm is None or "," in norm:
        return False
    allowed_set = {entry for raw in allowed if (entry := _normalize_host_entry(raw)) is not None}
    return norm in allowed_set


def _get_header_ci(headers: Mapping[str, str], target: str) -> str | None:
    target_lower = target.lower()
    for key, value in headers.items():
        if key.lower() == target_lower:
            return value
    return None


def _const_eq(given: str | None, expected: str) -> bool:
    if not given or not expected:
        return False
    return secrets.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def owner_ok(headers: Mapping[str, str], owner_login: str) -> bool:
    """Verify Tailscale Serve identity header matches the configured owner login (SEC-27)."""
    expected = owner_login.strip()
    if not expected:
        return False
    given = _get_header_ci(headers, "Tailscale-User-Login")
    if given is None:
        return False
    return _const_eq(given.strip(), expected)


def token_ok(headers: Mapping[str, str], expected_token: str | None) -> bool:
    """Verify `X-Voice-Token` in constant time when a token is configured."""
    if expected_token is None:
        return True
    given = _get_header_ci(headers, "X-Voice-Token")
    return _const_eq(given, expected_token)


def same_origin_tailscale_browser_ok(
    headers: Mapping[str, str],
    public_origin: str | None,
) -> bool:
    """Return True iff request is a verified same-origin Tailscale Serve browser POST (SEC-54)."""
    if not public_origin:
        return False
    parsed = urlsplit(public_origin.strip())
    if parsed.scheme != "https" or not parsed.netloc:
        return False
    expected_origin = f"https://{parsed.netloc}".lower()
    expected_host = parsed.netloc.lower()
    given_host = (_get_header_ci(headers, "Host") or "").strip().lower()
    given_origin = (_get_header_ci(headers, "Origin") or "").strip().rstrip("/").lower()
    tr_req = (_get_header_ci(headers, "X-TR-Request") or "").strip()
    return given_host == expected_host and given_origin == expected_origin and tr_req == "1"


def load_voice_live_token(secrets_dir: Path) -> str | None:
    """Load `voice_live_token` from `secrets_dir` if provisioned; fail closed on bad perms."""
    path = Path(secrets_dir) / "voice_live_token"
    if not path.exists() and not path.is_symlink():
        return None
    try:
        return read_secret("voice_live_token", secrets_dir)
    except SecretError:
        raise


__all__ = [
    "DEFAULT_ALLOWED_HOSTS",
    "DEFAULT_VOICE_LIVE_PORT",
    "PLACEHOLDER_OWNER",
    "build_allowed_hosts",
    "host_ok",
    "load_voice_live_token",
    "owner_ok",
    "same_origin_tailscale_browser_ok",
    "token_ok",
]
