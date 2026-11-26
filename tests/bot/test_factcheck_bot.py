"""Bot side of the fact-checker: /check, forwards and the save button (SEC-26, D18).

Attack tests: a non-owner /check, a forward that looks like a command, a forged save
callback (stranger, foreign chat, bad shape) and a replayed tap.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from techradar.bot import callbacks, factcheck_command
from techradar.bot.routing import Routed, route_update
from techradar.worker.names import FACT_CHECK, SAVE_CHECK

OWNER = 42


# --- routing ---------------------------------------------------------------------------------


def test_check_is_the_owners_alone() -> None:
    assert route_update(OWNER, "/check RBI cut rates", OWNER) == Routed("check", "RBI cut rates")
    assert route_update(OWNER, "/check@bot x", OWNER) == Routed("check", "x")
    assert route_update(OWNER, "/check", OWNER) == Routed("check", "")
    assert route_update(7, "/check RBI cut rates", OWNER) == Routed("ignore")
    assert route_update(-100, "/check x", OWNER, group_ids={-100}) == Routed("ignore")


def test_a_forward_from_the_owner_is_checked_never_run_as_a_command() -> None:
    assert route_update(OWNER, "RBI cut rates", OWNER, forwarded=True) == Routed(
        "check", "RBI cut rates"
    )
    # A forwarded "/quarantine" or link is text to check, not a command or an intake.
    assert route_update(OWNER, "/quarantine", OWNER, forwarded=True) == Routed(
        "check", "/quarantine"
    )
    assert route_update(OWNER, "https://a.example/x", OWNER, forwarded=True).action == "check"
    # A forward in a study group or a stranger's chat is ignored.
    assert route_update(-100, "/status", OWNER, group_ids={-100}, forwarded=True) == Routed(
        "ignore"
    )
    assert route_update(7, "RBI cut rates", OWNER, forwarded=True) == Routed("ignore")


def test_a_plain_message_is_not_a_check() -> None:
    assert route_update(OWNER, "RBI cut rates", OWNER).action != "check"


# --- /check ------------------------------------------------------------------------------------


def _proc() -> MagicMock:
    proc = MagicMock()
    task = MagicMock()
    task.defer_async = AsyncMock()
    proc.configure_task.return_value = task
    return proc


def _update() -> MagicMock:
    u = MagicMock()
    u.message.reply_text = AsyncMock()
    return u


async def test_check_queues_the_job_for_the_owner_chat() -> None:
    proc, update = _proc(), _update()
    await factcheck_command.handle_check(
        update, {"owner_id": OWNER, "procrastinate_app": proc}, "x"
    )
    proc.configure_task.assert_called_once_with(name=FACT_CHECK)
    proc.configure_task.return_value.defer_async.assert_awaited_once_with(text="x", chat_id=OWNER)
    assert update.message.reply_text.call_args.args[0] == factcheck_command.CHECKING


@pytest.mark.parametrize("text", ["", "   ", "x" * 4001])
async def test_empty_or_long_check_queues_nothing(text: str) -> None:
    proc, update = _proc(), _update()
    await factcheck_command.handle_check(
        update, {"owner_id": OWNER, "procrastinate_app": proc}, text
    )
    proc.configure_task.assert_not_called()
    update.message.reply_text.assert_awaited_once()


async def test_check_without_a_queue_says_not_available() -> None:
    update = _update()
    await factcheck_command.handle_check(update, {"owner_id": OWNER}, "x")
    assert update.message.reply_text.call_args.args[0] == "Not available yet."


# --- the save button -------------------------------------------------------------------------


def _ctx(proc: MagicMock) -> MagicMock:
    session = MagicMock()
    session.commit = AsyncMock()

    @asynccontextmanager
    async def factory():
        yield session

    ctx = MagicMock()
    ctx.application.bot_data = {
        "owner_id": OWNER,
        "session_factory": factory,
        "procrastinate_app": proc,
    }
    ctx.session = session
    return ctx


def _query(user_id: int, chat_id: int, data: str) -> MagicMock:
    q = MagicMock()
    q.data = data
    q.from_user.id = user_id
    q.message.chat.id = chat_id
    q.answer = AsyncMock()
    q.edit_message_reply_markup = AsyncMock()
    return q


async def _tap(ctx: MagicMock, q: MagicMock) -> None:
    await callbacks.handle_callback_query(SimpleNamespace(callback_query=q), ctx)


async def test_forged_save_callbacks_change_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    approve = AsyncMock(return_value="approved")
    monkeypatch.setattr(factcheck_command, "approve_save", approve)
    proc = _proc()
    ctx = _ctx(proc)
    await _tap(ctx, _query(7, 7, "save_check:5:123"))  # a stranger
    await _tap(ctx, _query(7, OWNER, "save_check:5:123"))  # a stranger in the owner's chat
    await _tap(ctx, _query(OWNER, -100, "save_check:5:123"))  # owner's id, a group chat
    for bad in (
        "save_check:5",
        "save_check:5:x",
        "save_check:0:1",
        "save_check:5:1:2",
        "save_check",
    ):
        await _tap(ctx, _query(OWNER, OWNER, bad))
    approve.assert_not_awaited()
    proc.configure_task.assert_not_called()


async def test_owner_tap_approves_then_queues_the_save(monkeypatch: pytest.MonkeyPatch) -> None:
    approve = AsyncMock(return_value="approved")
    monkeypatch.setattr(factcheck_command, "approve_save", approve)
    proc = _proc()
    ctx = _ctx(proc)
    q = _query(OWNER, OWNER, "save_check:5:123")
    await _tap(ctx, q)
    assert approve.await_args.args[1:] == (5, 123)
    assert approve.await_args.kwargs["chat_id"] == OWNER
    ctx.session.commit.assert_awaited_once()
    proc.configure_task.assert_called_once_with(name=SAVE_CHECK)
    proc.configure_task.return_value.defer_async.assert_awaited_once_with(check_id=5)
    assert q.answer.call_args.args[0] == factcheck_command.SAVING


@pytest.mark.parametrize(
    "result,queued,reply",
    [
        ("approved_unsaved", True, factcheck_command.SAVING),  # a lost queue: tap again
        ("already_saved", False, factcheck_command.ALREADY_SAVED),
        ("expired", False, factcheck_command.EXPIRED),
        ("unknown", False, "Not available."),
    ],
)
async def test_replayed_or_stale_taps(
    monkeypatch: pytest.MonkeyPatch, result: str, queued: bool, reply: str
) -> None:
    monkeypatch.setattr(factcheck_command, "approve_save", AsyncMock(return_value=result))
    proc = _proc()
    q = _query(OWNER, OWNER, "save_check:5:123")
    await _tap(_ctx(proc), q)
    assert proc.configure_task.called is queued
    assert q.answer.call_args.args[0] == reply
