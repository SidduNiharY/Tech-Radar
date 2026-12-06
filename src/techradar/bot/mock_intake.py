"""Mock-test scorecards sent on Telegram (Phase 8 Task 5).

The owner sends a screenshot (photo, or a PNG/JPEG/PDF file) with the caption `mock`. Only the
owner's own chat, sent by the owner, is served; anyone else gets no reply at all (SEC-26).

The bot never decodes the image and never writes the raw or parse-job folders (compose gives it
neither). It checks the size Telegram reports before downloading, checks it again on the bytes,
decides the type from the bytes (never the declared type or name), refuses an image whose
header claims too many pixels, and saves the bytes as `<sha256>.<ext>` in
`data/telegram-in/mock` (`write_private`: no-follow, O_EXCL, mode 0o640). That folder is chosen
here, never from the message, so the kind of a drop file is not sender input. The worker's
`owner_mock` job then moves the file into raw/, records the mock job and writes the
`purpose="mock"` parse job (exams/mock_intake.py); the parser sandbox reads it (no network,
120 s, SEC-06) and the worker answers from the recorded job only.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import anyio
from telegram import Update
from telegram.ext import ContextTypes, MessageHandler, filters

from techradar.bot.intake import _deferrer, is_owner_message
from techradar.intake.mock_files import (
    MAX_MOCK_BYTES,
    MOCK_DIR,
    ScorecardRefused,
    check_scorecard,
)
from techradar.intake.owner_files import UnsafeFile, write_private
from techradar.worker.names import OWNER_MOCK

logger = logging.getLogger(__name__)

CAPTION = re.compile(r"\s*mock\s*", re.IGNORECASE)
_DOC_TYPES = ("image/png", "image/jpeg", "application/pdf")

QUEUED = "Got it. I'll read the scorecard and reply here."
ONLY_TYPES = "Only PNG or JPEG screenshots (or a PDF) up to 5 MB, please."
TOO_MANY_PIXELS = "That image is too large to read. Please send a normal screenshot."
NOT_AVAILABLE = "Not available yet."
NOT_SAVED = "Couldn't save that file."

# A photo, or a PNG/JPEG/PDF file, captioned `mock`. Registered before the general
# message handler, so these never reach it; everything else does.
MOCK_FILTER = (
    filters.PHOTO
    | filters.Document.MimeType("image/png")
    | filters.Document.MimeType("image/jpeg")
    | filters.Document.PDF
) & filters.CaptionRegex(r"(?i)^\s*mock\s*$")

Defer = Callable[[str], Awaitable[Any]]


async def intake_mock_file(data: bytes, in_dir: Path, defer: Defer) -> str:
    """Check the bytes, save them in the mock drop folder, defer `owner_mock`; return the reply."""
    try:
        _kind, ext = check_scorecard(data)
    except ScorecardRefused as exc:
        return TOO_MANY_PIXELS if exc.reason == "pixels" else ONLY_TYPES
    try:
        name = await anyio.to_thread.run_sync(write_private, in_dir / MOCK_DIR, data, ext)
    except UnsafeFile, OSError:
        logger.exception("could not save a mock scorecard")
        return NOT_SAVED
    await defer(name)
    return QUEUED


def _attachment(message: Any) -> tuple[str, int | None] | None:
    """(file id, reported size) of the largest photo or an allowed file."""
    if message.photo:
        best = message.photo[-1]
        return best.file_id, best.file_size
    doc = message.document
    if doc is not None and doc.mime_type in _DOC_TYPES:
        return doc.file_id, doc.file_size
    return None


async def handle_mock_upload(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The owner's captioned scorecard; strangers get no response."""
    message, chat = update.message, update.effective_chat
    if message is None or chat is None:
        return
    bot_data = context.application.bot_data
    owner = bot_data.get("owner_id")
    if owner is None or not is_owner_message(update, int(owner)):
        logger.warning("ignored mock upload from chat %s", chat.id)
        return
    if not CAPTION.fullmatch(message.caption or ""):
        return
    found = _attachment(message)
    if found is None:
        await message.reply_text(ONLY_TYPES)
        return
    file_id, size = found
    if size is None or size <= 0 or size > MAX_MOCK_BYTES:  # checked before any download
        await message.reply_text(ONLY_TYPES)
        return
    defer = _deferrer(bot_data, OWNER_MOCK, "name")
    in_dir = bot_data.get("owner_in_dir")
    if defer is None or in_dir is None:
        await message.reply_text(NOT_AVAILABLE)
        return
    try:
        tg_file = await context.bot.get_file(file_id)
        if tg_file.file_size is not None and tg_file.file_size > MAX_MOCK_BYTES:
            await message.reply_text(ONLY_TYPES)
            return
        data = bytes(await tg_file.download_as_bytearray())
        reply = await intake_mock_file(data, Path(in_dir), defer)
    except Exception:
        logger.exception("could not take the mock scorecard")
        reply = NOT_SAVED
    await message.reply_text(reply)


def mock_handler() -> MessageHandler:
    return MessageHandler(MOCK_FILTER, handle_mock_upload)
