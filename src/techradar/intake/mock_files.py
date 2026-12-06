"""Checks for `mock` scorecard files, shared by the bot and the worker (Phase 8 Task 5).

The bot saves a scorecard in `data/telegram-in/mock/` (`MOCK_DIR`), a folder of its own drop
folder that only the bot's mock handler writes: the kind of a drop file is never taken from
anything the sender controls. The worker's `owner_mock` job reads only that folder.

The type comes from the bytes (never the declared MIME type or file name), the size is capped,
and an image whose header claims too many pixels is refused before anything decodes it. The
bot checks before saving; the worker checks the same bytes again before queueing them.

SEC: SEC-06, SEC-15, SEC-17, SEC-57.
"""

from __future__ import annotations

from typing import Literal

from techradar.intake.imagecheck import image_problem

MOCK_DIR = "mock"
MAX_MOCK_BYTES = 5_000_000

ScorecardKind = Literal["image", "pdf"]
ScorecardExt = Literal["png", "jpg", "pdf"]
Refusal = Literal["type", "pixels"]


class ScorecardRefused(Exception):
    """The bytes are not a scorecard the parser may read."""

    def __init__(self, reason: Refusal) -> None:
        super().__init__(reason)
        self.reason: Refusal = reason


def scorecard_type(data: bytes) -> tuple[ScorecardKind, ScorecardExt] | None:
    """(job kind, extension) from the magic bytes, or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image", "jpg"
    if data.startswith(b"%PDF-"):
        return "pdf", "pdf"
    return None


def check_scorecard(data: bytes) -> tuple[ScorecardKind, ScorecardExt]:
    """The kind and extension of an acceptable scorecard; raises ScorecardRefused."""
    if len(data) > MAX_MOCK_BYTES:
        raise ScorecardRefused("type")
    found = scorecard_type(data)
    if found is None:
        raise ScorecardRefused("type")
    if found[0] == "image" and image_problem(data) is not None:
        raise ScorecardRefused("pixels")
    return found
