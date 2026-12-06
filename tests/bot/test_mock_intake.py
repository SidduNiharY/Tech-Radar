"""`mock` scorecards on Telegram (Phase 8 Task 5), through the bot's drop folder.

The bot never writes `data/raw` or `data/parse-jobs` (compose gives it neither): it saves the
checked bytes as `<sha256>.<ext>` in `data/telegram-in/mock` and defers the worker's
`owner_mock` job with that name. The `mock/` folder is chosen by this code, never by anything
the sender controls (file name, MIME type, caption text beyond the exact `mock`).

SEC-26: strangers get no reply and nothing is downloaded. The size is checked before the
download and again on the bytes; the type comes from the bytes; an image bomb is refused
before it is stored; nothing is written through a planted link.
"""

from __future__ import annotations

import hashlib
import inspect
import io
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from techradar.bot import mock_intake as mod
from techradar.bot.mock_intake import (
    MAX_MOCK_BYTES,
    NOT_AVAILABLE,
    NOT_SAVED,
    ONLY_TYPES,
    QUEUED,
    TOO_MANY_PIXELS,
    handle_mock_upload,
    intake_mock_file,
)
from techradar.intake.mock_files import MOCK_DIR
from techradar.worker.names import OWNER_MOCK

OWNER = 123


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buf, format="PNG")
    return buf.getvalue()


def _bomb_png() -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    ihdr = struct.pack(">IIBBBBB", 100_000, 100_000, 1, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")


def _tree(folder: Path) -> list[str]:
    if not folder.exists():
        return []
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


class FakeDefer:
    def __init__(self) -> None:
        self.names: list[str] = []

    async def __call__(self, name: str) -> None:
        self.names.append(name)


# --- the checks and the save, without Telegram ---------------------------------------------


async def test_png_is_saved_by_hash_in_the_mock_drop_folder_and_deferred(tmp_path: Path):
    data, defer = _png(), FakeDefer()
    in_dir = tmp_path / "telegram-in"
    assert await intake_mock_file(data, in_dir, defer) == QUEUED
    name = hashlib.sha256(data).hexdigest() + ".png"
    assert defer.names == [name]
    assert (in_dir / MOCK_DIR / name).read_bytes() == data
    assert (in_dir / MOCK_DIR / name).stat().st_mode & 0o777 == 0o640
    # Only the drop folder is touched: no raw/, no parse-jobs/.
    assert _tree(tmp_path) == ["telegram-in", "telegram-in/mock", f"telegram-in/mock/{name}"]


async def test_jpeg_and_pdf_scorecards_get_the_extension_of_their_bytes(tmp_path: Path):
    defer = FakeDefer()
    jpeg = io.BytesIO()
    Image.new("RGB", (30, 10), "white").save(jpeg, format="JPEG")
    assert await intake_mock_file(jpeg.getvalue(), tmp_path, defer) == QUEUED
    assert await intake_mock_file(b"%PDF-1.4\n%%EOF\n", tmp_path, defer) == QUEUED
    assert [n.rsplit(".", 1)[1] for n in defer.names] == ["jpg", "pdf"]


async def test_wrong_types_bombs_and_big_files_are_refused_unstored(tmp_path: Path):
    defer = FakeDefer()
    for data in (
        b"PK\x03\x04" + b"\x00" * 30,
        b"MZ\x90\x00",
        b"<svg onload=alert(1)>",
        b"GIF89a" + b"\x00" * 20,
    ):
        assert await intake_mock_file(data, tmp_path, defer) == ONLY_TYPES
    assert await intake_mock_file(_bomb_png(), tmp_path, defer) == TOO_MANY_PIXELS
    oversized = _png() + b"\x00" * MAX_MOCK_BYTES  # an oversized image, valid header
    assert await intake_mock_file(oversized, tmp_path, defer) == ONLY_TYPES
    assert defer.names == [] and _tree(tmp_path) == []


async def test_symlink_planted_at_the_name_is_never_written_through(tmp_path: Path):
    data, defer = _png(), FakeDefer()
    drop = tmp_path / "telegram-in" / MOCK_DIR
    drop.mkdir(parents=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    (drop / (hashlib.sha256(data).hexdigest() + ".png")).symlink_to(victim)
    assert await intake_mock_file(data, tmp_path / "telegram-in", defer) == NOT_SAVED
    assert victim.read_text() == "keep" and defer.names == []


async def test_mock_folder_that_is_a_symlink_is_refused(tmp_path: Path):
    defer = FakeDefer()
    elsewhere = tmp_path / "raw"  # e.g. pointed at the worker's raw/ to skip the move
    elsewhere.mkdir()
    in_dir = tmp_path / "telegram-in"
    in_dir.mkdir()
    (in_dir / MOCK_DIR).symlink_to(elsewhere)
    assert await intake_mock_file(_png(), in_dir, defer) == NOT_SAVED
    assert list(elsewhere.iterdir()) == [] and defer.names == []


def test_the_bot_module_never_touches_raw_or_parse_jobs():
    src = inspect.getsource(mod)
    for needle in ("raw_dir", "jobs_dir", "write_job", "parse-jobs", "ParseJob"):
        assert needle not in src, needle


# --- the Telegram handler --------------------------------------------------------------------


def _update(  # type: ignore[no-untyped-def]
    chat_id: int,
    *,
    user_id: int | None = None,
    caption: str = "mock",
    size: int | None = 1000,
    photo: bool = True,
    file_name: str = "card.png",
):
    update = MagicMock()
    update.effective_chat.id = chat_id
    update.effective_user.id = chat_id if user_id is None else user_id
    message = update.message
    message.caption = caption
    message.reply_text = AsyncMock()
    if photo:
        message.photo = [
            SimpleNamespace(file_id="small", file_size=10),
            SimpleNamespace(file_id="big", file_size=size),
        ]
        message.document = None
    else:
        message.photo = []
        message.document = SimpleNamespace(
            file_id="doc", file_size=size, mime_type="image/png", file_name=file_name
        )
    return update


def _context(tmp_path: Path, data: bytes, *, reported: int | None = None):  # type: ignore[no-untyped-def]
    context = MagicMock()
    deferrer = MagicMock()
    deferrer.defer_async = AsyncMock()
    proc = MagicMock()
    proc.configure_task.return_value = deferrer
    context.application.bot_data = {
        "owner_id": OWNER,
        "owner_in_dir": tmp_path / "telegram-in",
        "procrastinate_app": proc,
    }
    tg_file = MagicMock()
    tg_file.file_size = reported
    tg_file.download_as_bytearray = AsyncMock(return_value=bytearray(data))
    context.bot.get_file = AsyncMock(return_value=tg_file)
    context.proc, context.deferrer = proc, deferrer
    return context


async def test_owner_photo_is_downloaded_saved_and_the_worker_job_deferred(tmp_path: Path):
    data = _png()
    update, context = _update(OWNER), _context(tmp_path, data)
    await handle_mock_upload(update, context)
    context.bot.get_file.assert_awaited_once_with("big")  # the largest size
    name = hashlib.sha256(data).hexdigest() + ".png"
    context.proc.configure_task.assert_called_once_with(name=OWNER_MOCK)
    context.deferrer.defer_async.assert_awaited_once_with(name=name)
    update.message.reply_text.assert_awaited_once_with(QUEUED)
    assert _tree(tmp_path) == ["telegram-in", "telegram-in/mock", f"telegram-in/mock/{name}"]


@pytest.mark.parametrize("file_name", ["../../raw/x.png", "/data/parse-jobs/j.png", "a\x00.png"])
async def test_the_telegram_file_name_is_never_used(tmp_path: Path, file_name: str):
    data = _png()
    update = _update(OWNER, photo=False, file_name=file_name)
    context = _context(tmp_path, data)
    await handle_mock_upload(update, context)
    name = hashlib.sha256(data).hexdigest() + ".png"
    assert _tree(tmp_path) == ["telegram-in", "telegram-in/mock", f"telegram-in/mock/{name}"]


async def test_stranger_gets_nothing_and_nothing_is_downloaded(tmp_path: Path):
    update, context = _update(999), _context(tmp_path, _png())
    await handle_mock_upload(update, context)
    context.bot.get_file.assert_not_awaited()
    update.message.reply_text.assert_not_awaited()
    context.proc.configure_task.assert_not_called()
    assert _tree(tmp_path) == []


async def test_another_sender_in_the_owner_chat_is_ignored(tmp_path: Path):
    update, context = _update(OWNER, user_id=999), _context(tmp_path, _png())
    await handle_mock_upload(update, context)
    context.bot.get_file.assert_not_awaited()
    update.message.reply_text.assert_not_awaited()
    assert _tree(tmp_path) == []


async def test_size_is_checked_before_download(tmp_path: Path):
    for size in (MAX_MOCK_BYTES + 1, None, 0):
        update, context = _update(OWNER, size=size), _context(tmp_path, _png())
        await handle_mock_upload(update, context)
        context.bot.get_file.assert_not_awaited()
        update.message.reply_text.assert_awaited_once_with(ONLY_TYPES)
    assert _tree(tmp_path) == []


async def test_size_telegram_reports_for_the_file_is_checked_before_download(tmp_path: Path):
    update = _update(OWNER)
    context = _context(tmp_path, _png(), reported=MAX_MOCK_BYTES + 1)
    await handle_mock_upload(update, context)
    context.bot.get_file.return_value.download_as_bytearray.assert_not_awaited()
    update.message.reply_text.assert_awaited_once_with(ONLY_TYPES)
    assert _tree(tmp_path) == []


async def test_downloaded_bytes_are_checked_again(tmp_path: Path):
    # Telegram said 1000 bytes; the download is an oversized image (or not an image at all).
    for data in (_png() + b"\x00" * MAX_MOCK_BYTES, b"PK\x03\x04" + b"\x00" * 64):
        update = _update(OWNER, photo=False)
        context = _context(tmp_path, data)
        await handle_mock_upload(update, context)
        update.message.reply_text.assert_awaited_once_with(ONLY_TYPES)
        context.deferrer.defer_async.assert_not_awaited()
    assert _tree(tmp_path) == []


async def test_other_captions_are_ignored(tmp_path: Path):
    update, context = _update(OWNER, caption="mock please"), _context(tmp_path, _png())
    await handle_mock_upload(update, context)
    context.bot.get_file.assert_not_awaited()
    update.message.reply_text.assert_not_awaited()


@pytest.mark.parametrize("missing", ["owner_in_dir", "procrastinate_app"])
async def test_missing_drop_folder_or_queue_says_not_available(tmp_path: Path, missing: str):
    update, context = _update(OWNER), _context(tmp_path, _png())
    del context.application.bot_data[missing]
    await handle_mock_upload(update, context)
    context.bot.get_file.assert_not_awaited()
    update.message.reply_text.assert_awaited_once_with(NOT_AVAILABLE)


async def test_a_failed_save_is_reported_not_raised(tmp_path: Path):
    update, context = _update(OWNER), _context(tmp_path, _png())
    context.bot.get_file = AsyncMock(side_effect=OSError("network"))
    await handle_mock_upload(update, context)
    update.message.reply_text.assert_awaited_once_with(NOT_SAVED)


def test_filter_matches_captioned_photos_only():
    from telegram import Chat, Message, PhotoSize, Update
    from telegram._utils.datetime import from_timestamp

    def upd(caption: str | None, photo: bool) -> Update:
        msg = Message(
            message_id=1,
            date=from_timestamp(0),
            chat=Chat(id=OWNER, type="private"),
            caption=caption,
            photo=[PhotoSize("f", "u", 10, 10)] if photo else None,
            text=None if photo else "mock",
        )
        return Update(update_id=1, message=msg)

    assert mod.MOCK_FILTER.check_update(upd("mock", True))
    assert mod.MOCK_FILTER.check_update(upd(" MOCK ", True))
    assert not mod.MOCK_FILTER.check_update(upd("not a mock", True))
    assert not mod.MOCK_FILTER.check_update(upd(None, False))  # plain text goes on
