"""Live voice coach, briefs, session writer, and signalling runtime package.

Only `briefs` (shared with the lean `api` image) is imported eagerly; runtime modules
(`jarvis_mode`, `pipeline`, `server`, `echo`, `identity`, `modes`, `session_files`) are
loaded lazily via PEP 562 `__getattr__` so importing `techradar.voice_live.briefs` never
pulls in optional extras such as `httpx` or `pipecat`.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

from techradar.voice_live.briefs import (
    BANK_PANEL_QUESTIONS,
    HR_QUESTIONS,
    Mode,
    SessionBrief,
    build_brief,
    build_live_brief,
)

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "ApiVoiceClient": ("techradar.voice_live.jarvis_mode", "ApiVoiceClient"),
    "EchoFilter": ("techradar.voice_live.echo", "EchoFilter"),
    "GpuLeaseCoordinator": ("techradar.voice_live.jarvis_mode", "GpuLeaseCoordinator"),
    "MODE_PROMPTS": ("techradar.voice_live.modes", "MODE_PROMPTS"),
    "SessionWriter": ("techradar.voice_live.session_files", "SessionWriter"),
    "TurnTaking": ("techradar.voice_live.jarvis_mode", "TurnTaking"),
    "build_allowed_hosts": ("techradar.voice_live.identity", "build_allowed_hosts"),
    "host_ok": ("techradar.voice_live.identity", "host_ok"),
    "owner_ok": ("techradar.voice_live.identity", "owner_ok"),
    "render_mode_system_prompt": ("techradar.voice_live.modes", "render_mode_system_prompt"),
    "token_ok": ("techradar.voice_live.identity", "token_ok"),
    "validate_session_id": ("techradar.voice_live.session_files", "validate_session_id"),
}

__all__ = [
    "BANK_PANEL_QUESTIONS",
    "HR_QUESTIONS",
    "MODE_PROMPTS",
    "ApiVoiceClient",
    "EchoFilter",
    "GpuLeaseCoordinator",
    "Mode",
    "SessionBrief",
    "SessionWriter",
    "TurnTaking",
    "build_allowed_hosts",
    "build_brief",
    "build_live_brief",
    "host_ok",
    "owner_ok",
    "render_mode_system_prompt",
    "token_ok",
    "validate_session_id",
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    value = getattr(import_module(mod_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
