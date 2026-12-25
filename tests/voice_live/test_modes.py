from __future__ import annotations

from techradar.voice_live.briefs import SessionBrief
from techradar.voice_live.modes import (
    CONVERSATION_RECAST_RULE,
    MODE_PROMPTS,
    NO_INTERRUPT_RULE,
    render_mode_system_prompt,
)


def test_every_mode_has_no_interrupt_rule() -> None:
    assert len(MODE_PROMPTS) == 10
    assert all(NO_INTERRUPT_RULE in prompt for prompt in MODE_PROMPTS.values())
    assert all("corrections come after the session" in p for p in MODE_PROMPTS.values())


def test_conversation_recasts() -> None:
    assert CONVERSATION_RECAST_RULE in MODE_PROMPTS["conversation"]
    assert "repeat the corrected sentence" in MODE_PROMPTS["conversation"]


def test_render_mode_system_prompt_includes_brief_sections() -> None:
    brief = SessionBrief(
        mode="interview_bank",
        questions=["Why banking?"],
        facts=["RBI kept the repo rate unchanged."],
        stories=["Led a campus automation project."],
        passage="Read this calmly.",
    )
    rendered = render_mode_system_prompt(brief)
    assert NO_INTERRUPT_RULE in rendered
    assert "Why banking?" in rendered
    assert "RBI kept the repo rate unchanged." in rendered
    assert "Led a campus automation project." in rendered
    assert "Read this calmly." in rendered
