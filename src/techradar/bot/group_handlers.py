"""Study group mode in the bot (Phase 9 Task 2).

- A message from a group the owner never added: the bot leaves it and says nothing.
- A pending group, or any group while group mode is off: ignored.
- An approved group: `/leaderboard` only (rate limited); everything else is ignored.
- The bot added to a group: if the owner added it, the group is recorded as pending and the
  owner gets Approve and Reject buttons in their own chat; anyone else, the bot leaves.
- Approve, reject, remove: the owner's own taps (`grp_ok`, `grp_no`, `grp_rm`) in the owner's
  own chat, or the owner's `/groups` list. A group can never add or approve itself.
- Quiz poll answers: only for polls we sent to an approved group; members stored by hash.

Group mode is on only when privacy mode is on and the group salt secret is readable.

SEC: SEC-26.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from techradar.bot.routing import route_update
from techradar.group.group import load_group_salt, privacy_mode_ok
from techradar.group.store import (
    approve_group,
    group_status,
    groups_listing,
    leaderboard_text,
    list_groups,
    record_poll_answer,
    remove_group,
    request_group,
)
from techradar.messaging.outbox import Button, enqueue_message

logger = logging.getLogger(__name__)

GROUP_CHAT_TYPES = frozenset({"group", "supergroup"})
GROUP_ACTIONS = frozenset({"grp_ok", "grp_no", "grp_rm"})
LEADERBOARD_COOLDOWN_S = 60.0
JOINED = frozenset({"member", "administrator", "restricted"})


def is_group_chat(chat: Any) -> bool:
    kind = getattr(chat, "type", None)
    return isinstance(kind, str) and kind in GROUP_CHAT_TYPES


async def setup_groups(bot: Any, bot_data: dict[str, Any], secrets_dir: Any) -> bool:
    """At start: group mode is on only with privacy mode on and a usable group salt."""
    salt = load_group_salt(secrets_dir)
    privacy = await privacy_mode_ok(bot)
    if not privacy:
        logger.warning("study groups are off: Telegram privacy mode is not on")
    bot_data["group_salt"] = salt
    bot_data["groups_on"] = bool(salt) and privacy
    return bool(bot_data["groups_on"])


async def _leave(bot: Any, chat_id: int) -> None:
    try:
        await bot.leave_chat(chat_id)
    except Exception:
        logger.warning("could not leave chat %s", chat_id)


async def handle_group_message(update: Any, context: Any) -> None:
    """Any message from a group chat. Strangers' groups are left without a word."""
    chat, message = update.effective_chat, update.message
    if chat is None or message is None:
        return
    bot_data = context.application.bot_data
    owner_id = bot_data.get("owner_id")
    factory = bot_data.get("session_factory")
    if owner_id is None or chat.id == owner_id or factory is None:
        return
    async with factory() as session:
        status = await group_status(session, chat.id)
    if status is None:
        logger.warning("left a group the owner never added: %s", chat.id)
        await _leave(context.bot, chat.id)
        return
    if status != "approved" or not bot_data.get("groups_on"):
        return
    routed = route_update(
        chat_id=chat.id,
        text=getattr(message, "text", None),
        owner_id=int(owner_id),
        group_ids=frozenset({chat.id}),
    )
    if routed.action != "leaderboard":
        return
    last: dict[int, float] = bot_data.setdefault("group_leaderboard_at", {})
    now_s = time.monotonic()
    if now_s - last.get(chat.id, -LEADERBOARD_COOLDOWN_S) < LEADERBOARD_COOLDOWN_S:
        return
    last[chat.id] = now_s
    async with factory() as session:
        text = await leaderboard_text(session, chat.id, now=datetime.now(UTC))
    await message.reply_text(text)


async def handle_my_chat_member(update: Any, context: Any) -> None:
    """The bot was added to (or removed from) a chat."""
    change = getattr(update, "my_chat_member", None)
    if change is None or not is_group_chat(change.chat):
        return
    new_status = getattr(getattr(change, "new_chat_member", None), "status", None)
    if new_status not in JOINED:
        return
    chat_id = change.chat.id
    bot_data = context.application.bot_data
    owner_id = bot_data.get("owner_id")
    factory = bot_data.get("session_factory")
    adder = getattr(getattr(change, "from_user", None), "id", None)
    if owner_id is None or factory is None:
        await _leave(context.bot, chat_id)
        return
    async with factory() as session:
        status = await group_status(session, chat_id)
        if status is not None:
            return  # already pending or approved; nothing changes by being re-added
        if adder != owner_id:
            logger.warning("left group %s: the bot was added by someone else", chat_id)
            await _leave(context.bot, chat_id)
            return
        row = await request_group(
            session, chat_id, getattr(change.chat, "title", None), now=datetime.now(UTC)
        )
        if row is None:
            await _leave(context.bot, chat_id)
            return
        await enqueue_message(
            session,
            int(owner_id),
            f"You added the bot to a group ({row.title or 'untitled'}). Approve it as a study "
            "group? It will only get quiz polls, the leaderboard and the discussion topic.",
            purpose="group_request",
            buttons=[
                [
                    Button(text=f"Approve {row.id}", data=f"grp_ok:{row.id}"),
                    Button(text=f"Reject {row.id}", data=f"grp_no:{row.id}"),
                ]
            ],
            ref_id=row.id,
        )
        await session.commit()


async def handle_poll_answer(update: Any, context: Any) -> None:
    """A member's answer to one of our group quiz polls."""
    answer = getattr(update, "poll_answer", None)
    if answer is None:
        return
    bot_data = context.application.bot_data
    salt, factory = bot_data.get("group_salt"), bot_data.get("session_factory")
    if not bot_data.get("groups_on") or not salt or factory is None:
        return
    user = getattr(answer, "user", None)
    if user is None or getattr(user, "is_bot", False):
        return  # an anonymous (channel) vote or a bot: not a member
    async with factory() as session:
        recorded = await record_poll_answer(
            session,
            str(answer.poll_id),
            int(user.id),
            list(answer.option_ids or []),
            getattr(user, "first_name", None),
            salt,
        )
        if recorded:
            await session.commit()


async def handle_groups_command(update: Any, bot_data: Any) -> None:
    """The owner's `/groups`: every group with Approve/Reject or Remove buttons."""
    factory = bot_data.get("session_factory")
    if factory is None:
        await update.message.reply_text("Not available yet.")
        return
    async with factory() as session:
        text, rows = groups_listing(await list_groups(session))
    markup = (
        InlineKeyboardMarkup(
            [[InlineKeyboardButton(label, callback_data=data) for label, data in r] for r in rows]
        )
        if rows
        else None
    )
    await update.message.reply_text(text, reply_markup=markup)


async def handle_group_callback(
    query: Any, bot_data: Any, bot: Any, action: str, args: list[int]
) -> None:
    """`grp_ok:<row>`, `grp_no:<row>`, `grp_rm:<row>`. Reached only after the owner check, and
    only for a button in the owner's own chat: a tap or a forged callback from any group
    chat (even the owner's own tap there) changes nothing."""
    message = query.message
    owner_id = bot_data.get("owner_id")
    if len(args) != 1 or message is None or message.chat.id != owner_id:
        await query.answer("Not available.")
        return
    factory = bot_data.get("session_factory")
    if factory is None:
        await query.answer("Not available yet.")
        return
    row_id = args[0]
    async with factory() as session:
        if action == "grp_ok":
            row = await approve_group(session, row_id, now=datetime.now(UTC))
            await session.commit()
            await query.answer("Approved." if row is not None else "Nothing to approve.")
            return
        chat_id = await remove_group(session, row_id)
        await session.commit()
    if chat_id is None:
        await query.answer("Nothing to remove.")
        return
    await _leave(bot, chat_id)
    await query.answer("Removed." if action == "grp_rm" else "Rejected.")
