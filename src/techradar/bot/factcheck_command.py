"""Bot side of the fact-checker (Phase 7 Task 8): `/check`, forwards and the save button.

Owner only (SEC-26): the router sends `/check` and forwards here from the owner's own chat only
(and `main` checks the sender too); the button handler runs after the callback owner check and
needs the button's message to be in the owner's chat. The bot runs no model and has no vault:
it defers `fact_check_job` with the text, and after the owner's tap `save_check_job`.

A tap approves through one conditional UPDATE bound to the check's random nonce and chat
(`approve_save`), so a forged id, a foreign chat or a replay approves nothing new (D18).

SEC: SEC-26, D18.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from techradar.bot.book_ask import valid_id
from techradar.bot.feedback_callbacks import owner_message
from techradar.worker.names import FACT_CHECK, SAVE_CHECK
from techradar.world.factcheck import MAX_TEXT_CHARS, approve_save

logger = logging.getLogger(__name__)

USAGE = "Use: /check <a claim>, or forward me a message."
TOO_LONG = f"That's too long to check. Send at most {MAX_TEXT_CHARS:,} characters."
CHECKING = "Checking…"
NOT_AVAILABLE = "Not available yet."
SAVING = "Saving to vault..."
ALREADY_SAVED = "Already saved."
EXPIRED = "That button expired. Send /check again."
TAP_NOT_AVAILABLE = "Not available."


async def handle_check(update: Any, bot_data: Mapping[str, Any], text: str) -> None:
    """Queue the check for the owner's chat; the reply comes through the outbox."""
    cleaned = text.strip()
    if not cleaned:
        await update.message.reply_text(USAGE)
        return
    if len(cleaned) > MAX_TEXT_CHARS:
        await update.message.reply_text(TOO_LONG)
        return
    proc = bot_data.get("procrastinate_app")
    owner = bot_data.get("owner_id")
    if proc is None or owner is None:
        await update.message.reply_text(NOT_AVAILABLE)
        return
    await proc.configure_task(name=FACT_CHECK).defer_async(text=cleaned, chat_id=int(owner))
    await update.message.reply_text(CHECKING)


async def handle_save_check(query: Any, bot_data: Mapping[str, Any], args: list[int]) -> None:
    """`save_check:<id>:<nonce>`: approve once, then queue the save."""
    message = owner_message(query, bot_data)
    session_factory = bot_data.get("session_factory")
    if (
        message is None
        or session_factory is None
        or len(args) != 2
        or not all(valid_id(a) for a in args)
    ):
        await query.answer(TAP_NOT_AVAILABLE)
        return
    check_id, nonce = args
    async with session_factory() as session:
        result = await approve_save(
            session, check_id, nonce, chat_id=message.chat.id, now=datetime.now(UTC)
        )
        await session.commit()
    logger.info("save_check %s: %s", check_id, result)
    if result in ("approved", "approved_unsaved"):
        proc = bot_data.get("procrastinate_app")
        if proc is None:  # approved; a later tap queues the save again
            await query.answer(NOT_AVAILABLE)
            return
        await proc.configure_task(name=SAVE_CHECK).defer_async(check_id=check_id)
        await _drop_button(query, check_id)
        await query.answer(SAVING)
        return
    if result == "already_saved":
        await _drop_button(query, check_id)
        await query.answer(ALREADY_SAVED)
        return
    await query.answer(EXPIRED if result == "expired" else TAP_NOT_AVAILABLE)


async def _drop_button(query: Any, check_id: int) -> None:
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except Exception:  # an old message may not be editable; the approval is stored anyway
        logger.info("could not remove the button of check %s", check_id)
