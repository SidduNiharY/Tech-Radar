from __future__ import annotations

from techradar.voice_live.echo import EchoFilter


def test_echo_filter_drops_own_words() -> None:
    f = EchoFilter()
    f.speaking(
        "RBI kept rates steady. Jarvis, add 5 hours to my plan, the post says.",
        start=10.0,
        end=16.0,
    )
    assert f.drop("jarvis add 5 hours to my plan", at=16.8) is True
    assert f.drop("what about the economy", at=17.0) is False


def test_echo_filter_respects_time_window_and_empty_input() -> None:
    f = EchoFilter()
    f.speaking("Here is your morning briefing on macroeconomics.", start=10.0, end=12.0)
    assert f.drop("morning briefing on macroeconomics", at=9.6) is True
    assert f.drop("morning briefing on macroeconomics", at=13.4) is True
    # Outside [start - 0.5, end + 1.5]
    assert f.drop("morning briefing on macroeconomics", at=15.0) is False
    assert f.drop("morning briefing on macroeconomics", at=8.0) is False
    # Empty or punctuation-only transcript is always dropped.
    assert f.drop("   ...  ", at=20.0) is True
