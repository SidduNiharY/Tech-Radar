"""Self-hearing / echo suppression filter for Jarvis voice sessions (Phase 12 Task 5, SEC-68)."""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass

_WORD_RE = re.compile(r"[a-z0-9]+")

PRE_MARGIN_S = 0.5
POST_MARGIN_S = 1.5
OVERLAP_THRESHOLD = 0.60
MAX_HISTORY = 64


def _normalize_words(text: str) -> list[str]:
    return _WORD_RE.findall(text.lower())


@dataclass(frozen=True)
class _SpokenSegment:
    start: float
    end: float
    words: frozenset[str]


class EchoFilter:
    """Drops microphone transcripts that overlap Jarvis's own recent spoken output (SEC-68)."""

    def __init__(
        self,
        *,
        pre_margin_s: float = PRE_MARGIN_S,
        post_margin_s: float = POST_MARGIN_S,
        overlap_threshold: float = OVERLAP_THRESHOLD,
        max_history: int = MAX_HISTORY,
    ) -> None:
        self._pre_margin_s = pre_margin_s
        self._post_margin_s = post_margin_s
        self._overlap_threshold = overlap_threshold
        self._history: deque[_SpokenSegment] = deque(maxlen=max_history)

    def speaking(self, text: str, start: float, end: float) -> None:
        """Record an utterance spoken by Jarvis over `[start, end]`."""
        words = frozenset(_normalize_words(text))
        if not words:
            return
        low = min(float(start), float(end))
        high = max(float(start), float(end))
        self._history.append(_SpokenSegment(start=low, end=high, words=words))

    def drop(self, transcript: str, at: float) -> bool:
        """Return True when `transcript` at timestamp `at` appears to be Jarvis's own voice."""
        words = _normalize_words(transcript)
        if not words:
            return True
        ts = float(at)
        for seg in self._history:
            if (seg.start - self._pre_margin_s) <= ts <= (seg.end + self._post_margin_s):
                matched = sum(1 for w in words if w in seg.words)
                if (matched / len(words)) >= self._overlap_threshold:
                    return True
        return False

    def clear(self) -> None:
        self._history.clear()


__all__ = [
    "OVERLAP_THRESHOLD",
    "POST_MARGIN_S",
    "PRE_MARGIN_S",
    "EchoFilter",
]
