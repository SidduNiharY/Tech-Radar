"""Study group mode: attack tests without a database (Phase 9 Task 2).

A stranger's group, a group trying the owner's commands, a member trying to approve their own
group, data leaking into a group, and a forged callback from a group chat.

SEC: SEC-26.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args
from unittest.mock import AsyncMock, MagicMock

import pytest

from techradar.bot import callbacks
from techradar.bot import group_handlers as gh
from techradar.bot import main as bot_main
from techradar.bot.callbacks import handle_callback_query
from techradar.bot.routing import GROUP_COMMANDS, Action, Routed, route_update
from techradar.db.models import Outbox
from techradar.group.group import (
    GROUP_MESSAGE_KINDS,
    clean_display_name,
    leaderboard,
    load_group_salt,
    privacy_mode_ok,
)
from techradar.messaging.outbox import may_send

OWNER = 4242
GROUP = -100123
STRANGER_GROUP = -100999
MEMBER = 777
SALT = "a-test-salt-that-is-long-enough"


# --- the salt: read only through the secret helper; tests use a temp file -------------------


def _secret(tmp_path: Path, value: str, mode: int = 0o600) -> Path:
    path = tmp_path / "group_salt"
    path.write_text(value, encoding="utf-8")
    os.chmod(path, mode)
    return tmp_path


def test_salt_read_from_a_0600_secret_file(tmp_path: Path) -> None:
    assert load_group_salt(_secret(tmp_path, SALT + "\n")) == SALT


def test_group_mode_off_without_a_usable_salt(tmp_path: Path) -> None:
    assert load_group_salt(tmp_path) is None  # missing
    assert load_group_salt(_secret(tmp_path, SALT, 0o644)) is None  # readable by others
    other = tmp_path / "other"
    other.mkdir()
    assert load_group_salt(_secret(other, "short")) is None  # too short
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "group_salt").symlink_to(tmp_path / "group_salt")
    assert load_group_salt(linked) is None  # a symlink


async def test_group_features_off_without_privacy_mode() -> None:
    reads_all = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(can_read_all_group_messages=True))
    )
    private = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(can_read_all_group_messages=False))
    )
    broken = SimpleNamespace(get_me=AsyncMock(side_effect=RuntimeError("down")))
    assert not await privacy_mode_ok(reads_all)
    assert await privacy_mode_ok(private)
    assert not await privacy_mode_ok(broken)


async def test_setup_groups_needs_both_privacy_and_salt(tmp_path: Path) -> None:
    private = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(can_read_all_group_messages=False))
    )
    reads_all = SimpleNamespace(
        get_me=AsyncMock(return_value=SimpleNamespace(can_read_all_group_messages=True))
    )
    data: dict[str, Any] = {}
    assert not await gh.setup_groups(private, data, tmp_path)  # no salt file
    secrets = _secret(tmp_path, SALT)
    assert not await gh.setup_groups(reads_all, data, secrets)
    assert data["groups_on"] is False
    assert await gh.setup_groups(private, data, secrets)
    assert data["group_salt"] == SALT


# --- routing: walk every Action -------------------------------------------------------------

# For each owner action: (text, extra route_update kwargs) that gives it in the owner's chat.
OWNER_CASES: dict[str, tuple[str, dict[str, Any]]] = {
    "start": ("/start", {}),
    "check": ("/check RBI cut the repo rate", {}),  # Phase 7 fact-checker
    "status": ("/status", {}),
    "ask": ("/ask what is repo rate", {}),
    "ask_book": ("what does chapter 2 say", {"reply_to_message_id": 5, "ready_message_ids": {5}}),
    "quiz": ("/quiz", {}),
    "cards": ("/cards", {}),
    "grammar": ("/grammar", {}),
    "inbox": ("/inbox", {}),
    "plan": ("/plan", {}),
    "take": ("rates will fall", {"reply_to_purpose": "briefing", "reply_to_ref": 3}),
    "quarantine": ("/quarantine", {}),
    "packs": ("/packs", {}),
    "predict": ("/predict rbi cuts", {}),
    "prediction_reply": (
        "it happened",
        {"reply_to_message_id": 9, "prediction_message_ids": {9}},
    ),
    "econ": ("/econ", {}),
    "study": ("/study gate os", {}),
    "stop": ("/stop", {}),
    "skill": ("/skill FastAPI learning", {}),
    "drill": ("/drill", {}),
    "polish": ("/polish my text", {}),
    "story": ("/story", {}),
    "story_reply": ("once upon a time", {"story_open": True}),
    "essay_reply": ("my essay text", {"reply_to_purpose": "essay", "reply_to_ref": 4}),
    "reflection_reply": ("this week I learned", {"reply_to_purpose": "reflection"}),
    "link": ("https://example.org/a", {}),
    "paste": ("word " * 60, {}),
    "improvements": ("/improvements", {}),
    "setup": ("/setup", {}),
    "fix": ("/fix 5 better", {}),
    "groups": ("/groups", {}),
}
GROUP_ONLY = {"leaderboard": "/leaderboard"}


def test_the_table_covers_every_action() -> None:
    actions = set(get_args(Action)) - {"ignore"}
    assert actions == set(OWNER_CASES) | set(GROUP_ONLY)
    assert set(GROUP_COMMANDS.values()) == set(GROUP_ONLY)


@pytest.mark.parametrize("action", sorted(OWNER_CASES))
def test_every_owner_action_stays_owner_only_in_a_group(action: str) -> None:
    text, kw = OWNER_CASES[action]
    kw = {k: frozenset(v) if isinstance(v, set) else v for k, v in kw.items()}
    assert route_update(OWNER, text, OWNER, **kw).action == action  # the table is right
    groups = frozenset({GROUP})
    assert route_update(GROUP, text, OWNER, group_ids=groups, **kw) == Routed("ignore")
    assert route_update(STRANGER_GROUP, text, OWNER, group_ids=groups, **kw) == Routed("ignore")
    assert route_update(MEMBER, text, OWNER, **kw) == Routed("ignore")


def test_only_an_approved_group_gets_the_leaderboard() -> None:
    groups = frozenset({GROUP})
    for text in ("/leaderboard", "/leaderboard@TechRadarBrainBot", "/LEADERBOARD extra"):
        assert route_update(GROUP, text, OWNER, group_ids=groups) == Routed("leaderboard")
    assert route_update(STRANGER_GROUP, "/leaderboard", OWNER, group_ids=groups).action == "ignore"
    assert route_update(OWNER, "/leaderboard", OWNER).action == "ignore"


# --- the outbox privacy check (data leaking into a group) -----------------------------------


def _row(chat_id: int, purpose: str, kind: str = "text", buttons: Any = None) -> Outbox:
    return Outbox(chat_id=chat_id, purpose=purpose, kind=kind, text="x", buttons=buttons)


OWNER_PURPOSES = (
    "answer", "briefing", "quiz", "cards", "inbox", "quarantine", "prediction", "deep_dive",
    "voice_report", "group_request", "mistakes", "econ", "report", "pair", "essay",
)  # fmt: skip


@pytest.mark.parametrize("purpose", OWNER_PURPOSES)
def test_owner_messages_never_go_to_a_group(purpose: str) -> None:
    approved = frozenset({GROUP})
    assert may_send(_row(OWNER, purpose), OWNER, approved)
    assert not may_send(_row(GROUP, purpose), OWNER, approved)
    assert not may_send(_row(STRANGER_GROUP, purpose), OWNER, approved)
    assert not may_send(_row(MEMBER, purpose), OWNER, approved)


def test_group_kinds_only_to_approved_groups_and_in_their_own_shape() -> None:
    approved = frozenset({GROUP})
    assert may_send(_row(GROUP, "leaderboard"), OWNER, approved)
    assert may_send(_row(GROUP, "gd_topic"), OWNER, approved)
    assert may_send(_row(GROUP, "quiz_poll", "poll"), OWNER, approved)
    assert not may_send(_row(GROUP, "quiz_poll", "text"), OWNER, approved)
    assert not may_send(_row(GROUP, "leaderboard", "poll"), OWNER, approved)
    assert not may_send(_row(GROUP, "leaderboard", "voice"), OWNER, approved)
    assert not may_send(_row(GROUP, "leaderboard", "document"), OWNER, approved)
    btn = [[{"text": "Save", "data": "save_answer:1"}]]
    assert not may_send(_row(GROUP, "leaderboard", buttons=btn), OWNER, approved)
    for kind in GROUP_MESSAGE_KINDS:
        assert not may_send(_row(STRANGER_GROUP, kind), OWNER, approved)
        assert not may_send(_row(GROUP, kind), OWNER, frozenset())  # group mode off
    assert not may_send(_row(OWNER, "quiz_poll", "poll"), OWNER, approved)


def test_without_an_owner_id_group_messages_never_go_out() -> None:
    assert not may_send(_row(GROUP, "leaderboard"), None, frozenset({GROUP}))
    assert not may_send(_row(GROUP, "quiz_poll", "poll"), None, frozenset({GROUP}))
    # SEC-26 fail-closed: when owner_id is None, even owner/private messages are refused.
    assert not may_send(_row(OWNER, "answer"), None, frozenset())
    assert not may_send(_row(MEMBER, "briefing"), None, frozenset({GROUP}))


def test_member_names_cannot_carry_links_mentions_or_markup() -> None:
    evil = "Visit evil.example/x @owner <b>*hi*</b>‮​"
    clean = clean_display_name(evil)
    assert "." not in clean and "@" not in clean and "<" not in clean and "/" not in clean
    assert "‮" not in clean and "​" not in clean
    assert len(clean_display_name("A" * 100)) == 32
    assert clean_display_name("") == clean_display_name("!!!") == "Member"
    text = leaderboard([(evil, 3), ("Ravi", 2)])
    assert "evil.example" not in text and "@owner" not in text
    assert text.startswith("🏆 This week: 1. ")


# --- the bot: a fake database behind the store functions ------------------------------------


def _context(groups_on: bool = True) -> tuple[Any, Any]:
    session = MagicMock()
    session.commit = AsyncMock()

    @asynccontextmanager
    async def factory():
        yield session

    context = MagicMock()
    context.bot.leave_chat = AsyncMock()
    context.application.bot_data = {
        "owner_id": OWNER,
        "session_factory": factory,
        "groups_on": groups_on,
        "group_salt": SALT,
    }
    return context, session


def _group_update(chat_id: int, text: str | None, kind: str = "supergroup") -> Any:
    update = MagicMock()
    update.effective_chat = SimpleNamespace(id=chat_id, type=kind)
    update.effective_user = SimpleNamespace(id=MEMBER)
    update.message.text = text
    update.message.reply_text = AsyncMock()
    return update


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> dict[str, AsyncMock]:
    fakes = {
        "group_status": AsyncMock(return_value=None),
        "leaderboard_text": AsyncMock(return_value="🏆 This week: 1. Ravi 3"),
        "request_group": AsyncMock(),
        "approve_group": AsyncMock(),
        "remove_group": AsyncMock(return_value=GROUP),
        "record_poll_answer": AsyncMock(return_value=True),
        "enqueue_message": AsyncMock(return_value=1),
    }
    for name, fake in fakes.items():
        monkeypatch.setattr(gh, name, fake)
    return fakes


async def test_unknown_group_left(store) -> None:
    context, _ = _context()
    update = _group_update(STRANGER_GROUP, "/leaderboard")
    await gh.handle_group_message(update, context)
    context.bot.leave_chat.assert_awaited_once_with(STRANGER_GROUP)
    update.message.reply_text.assert_not_called()
    store["leaderboard_text"].assert_not_called()


async def test_pending_group_is_ignored_not_answered(store) -> None:
    store["group_status"].return_value = "pending"
    context, _ = _context()
    update = _group_update(GROUP, "/leaderboard")
    await gh.handle_group_message(update, context)
    update.message.reply_text.assert_not_called()
    context.bot.leave_chat.assert_not_called()


@pytest.mark.parametrize("action", sorted(OWNER_CASES))
async def test_an_approved_group_gets_nothing_for_owner_commands(store, action: str) -> None:
    store["group_status"].return_value = "approved"
    context, _ = _context()
    update = _group_update(GROUP, OWNER_CASES[action][0])
    await gh.handle_group_message(update, context)
    update.message.reply_text.assert_not_called()
    store["leaderboard_text"].assert_not_called()


async def test_approved_group_leaderboard_with_a_cooldown(store) -> None:
    store["group_status"].return_value = "approved"
    context, _ = _context()
    first = _group_update(GROUP, "/leaderboard")
    await gh.handle_group_message(first, context)
    first.message.reply_text.assert_awaited_once_with("🏆 This week: 1. Ravi 3")
    again = _group_update(GROUP, "/leaderboard")
    await gh.handle_group_message(again, context)
    again.message.reply_text.assert_not_called()


async def test_approved_group_is_silent_while_group_mode_is_off(store) -> None:
    store["group_status"].return_value = "approved"
    context, _ = _context(groups_on=False)
    update = _group_update(GROUP, "/leaderboard")
    await gh.handle_group_message(update, context)
    update.message.reply_text.assert_not_called()


async def test_main_hands_group_chats_to_the_group_handler(monkeypatch, store) -> None:
    """The owner's handlers never see a group message, even the owner's own /ask in a group."""
    monkeypatch.setattr(
        bot_main, "get_settings", lambda: SimpleNamespace(telegram_owner_chat_id=OWNER)
    )
    ask = AsyncMock()
    monkeypatch.setattr(bot_main, "handle_ask", ask)
    store["group_status"].return_value = "approved"
    context, _ = _context()
    update = _group_update(GROUP, "/ask what are the owner's notes")
    update.effective_user = SimpleNamespace(id=OWNER)
    await bot_main.handle_message(update, context)
    ask.assert_not_called()
    update.message.reply_text.assert_not_called()


def _member_update(chat_id: int, adder: int, status: str = "member") -> Any:
    update = MagicMock()
    update.my_chat_member = SimpleNamespace(
        chat=SimpleNamespace(id=chat_id, type="supergroup", title="Exam Prep <b>"),
        from_user=SimpleNamespace(id=adder),
        new_chat_member=SimpleNamespace(status=status),
    )
    return update


async def test_a_group_can_never_add_itself(store) -> None:
    """Someone else adds the bot: it leaves, nothing is recorded, the owner isn't asked."""
    context, session = _context()
    await gh.handle_my_chat_member(_member_update(STRANGER_GROUP, MEMBER), context)
    context.bot.leave_chat.assert_awaited_once_with(STRANGER_GROUP)
    store["request_group"].assert_not_called()
    store["enqueue_message"].assert_not_called()
    session.commit.assert_not_called()


async def test_owner_adding_the_bot_asks_the_owner_to_approve(store) -> None:
    store["request_group"].return_value = SimpleNamespace(id=7, title="Exam Prep")
    context, session = _context()
    await gh.handle_my_chat_member(_member_update(GROUP, OWNER), context)
    context.bot.leave_chat.assert_not_called()
    store["request_group"].assert_awaited_once()
    args, kw = store["enqueue_message"].call_args
    assert args[1] == OWNER  # to the owner's own chat, never the group
    assert [[b.data for b in row] for row in kw["buttons"]] == [["grp_ok:7", "grp_no:7"]]
    session.commit.assert_awaited_once()


async def test_readding_a_known_group_changes_nothing(store) -> None:
    store["group_status"].return_value = "pending"
    context, _ = _context()
    await gh.handle_my_chat_member(_member_update(GROUP, MEMBER), context)
    store["request_group"].assert_not_called()
    context.bot.leave_chat.assert_not_called()


def _callback(user_id: int, data: str, chat_id: int, chat_type: str = "private") -> tuple:
    context, session = _context()
    query = MagicMock()
    query.data = data
    query.from_user.id = user_id
    query.answer = AsyncMock()
    query.message.chat = SimpleNamespace(id=chat_id, type=chat_type)
    update = MagicMock()
    update.callback_query = query
    return update, context, query


@pytest.mark.parametrize("data", ["grp_ok:7", "grp_no:7", "grp_rm:7"])
async def test_a_member_cannot_approve_their_own_group(store, data: str) -> None:
    """A group member forging the owner's button, from the group or from a private chat."""
    for chat, kind in ((GROUP, "supergroup"), (MEMBER, "private")):
        update, context, query = _callback(MEMBER, data, chat, kind)
        await handle_callback_query(update, context)
    store["approve_group"].assert_not_called()
    store["remove_group"].assert_not_called()


@pytest.mark.parametrize("data", ["grp_ok:7", "grp_rm:7", "qrel:5", "qdel:5", "save_answer:3"])
async def test_no_callback_works_from_a_group_chat(monkeypatch, store, data: str) -> None:
    """Even the owner's own id on a callback from a group chat changes nothing."""
    acting = AsyncMock()
    for name in ("release_prompt", "create_ticket", "delete_item", "log_action"):
        monkeypatch.setattr(callbacks, name, acting)
    update, context, query = _callback(OWNER, data, GROUP, "supergroup")
    await handle_callback_query(update, context)
    store["approve_group"].assert_not_called()
    store["remove_group"].assert_not_called()
    acting.assert_not_called()
    query.answer.assert_awaited_once_with()


async def test_owner_approves_and_removes_in_their_own_chat(store) -> None:
    update, context, query = _callback(OWNER, "grp_ok:7", OWNER)
    await handle_callback_query(update, context)
    store["approve_group"].assert_awaited_once()
    assert store["approve_group"].call_args.args[1] == 7
    update, context, query = _callback(OWNER, "grp_rm:7", OWNER)
    await handle_callback_query(update, context)
    store["remove_group"].assert_awaited_once()
    context.bot.leave_chat.assert_awaited_once_with(GROUP)


def _poll_answer(user: Any) -> Any:
    update = MagicMock()
    update.poll_answer = SimpleNamespace(poll_id="p1", user=user, option_ids=[1])
    return update


async def test_poll_answers_need_group_mode_and_a_real_member(store) -> None:
    context, _ = _context(groups_on=False)
    await gh.handle_poll_answer(_poll_answer(SimpleNamespace(id=MEMBER, is_bot=False)), context)
    store["record_poll_answer"].assert_not_called()
    context, _ = _context()
    await gh.handle_poll_answer(_poll_answer(None), context)  # an anonymous vote
    await gh.handle_poll_answer(_poll_answer(SimpleNamespace(id=5, is_bot=True)), context)
    store["record_poll_answer"].assert_not_called()
    member = SimpleNamespace(id=MEMBER, is_bot=False, first_name="Ravi")
    await gh.handle_poll_answer(_poll_answer(member), context)
    args = store["record_poll_answer"].call_args.args
    assert args[1:] == ("p1", MEMBER, [1], "Ravi", SALT)
