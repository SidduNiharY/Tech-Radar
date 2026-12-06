"""Outbox queue management and delivery for Telegram messaging (Phase 2b Task 6).

SEC: SEC-26, SEC-37, SEC-39, SEC-41.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from techradar.db.models import Outbox, StudyGroup
from techradar.group.group import GROUP_MESSAGE_KINDS

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
_CALLBACK_PATTERN = re.compile(r"^[a-z_]{1,20}(:[0-9]{1,12}){1,2}$")


class Button(BaseModel):
    """Inline keyboard button specification for outbound messages."""

    text: Annotated[str, Field(min_length=1, max_length=32)]
    data: Annotated[str, Field(pattern=r"^[a-z_]{1,20}(:[0-9]{1,12}){1,2}$")]


def parse_callback(data: str) -> tuple[str, list[int]] | None:
    """Parse and validate callback query data into an action and integer arguments."""
    if not isinstance(data, str) or len(data) > 64:
        return None
    if not _CALLBACK_PATTERN.match(data):
        return None
    parts = data.split(":")
    action = parts[0]
    try:
        args = [int(p) for p in parts[1:]]
        return (action, args)
    except ValueError:
        return None


async def enqueue_message(
    session: AsyncSession,
    chat_id: int,
    text: str,
    *,
    purpose: str,
    buttons: list[list[Button]] | None = None,
    kind: Literal["text", "voice", "document", "poll"] = "text",
    file_path: str | None = None,
    ref_id: int | None = None,
) -> int:
    """Enqueue an outbound message for delivery via Telegram outbox."""
    truncated = text[:4096]
    buttons_data = (
        [[b.model_dump() for b in row] for row in buttons] if buttons is not None else None
    )

    msg = Outbox(
        chat_id=chat_id,
        text=truncated,
        purpose=purpose,
        buttons=buttons_data,
        kind=kind,
        file_path=file_path,
        ref_id=ref_id,
        attempts=0,
    )
    session.add(msg)
    await session.flush()
    return msg.id


def voice_file(file_path: str | None, voice_out: Path | None) -> Path | None:
    """The file of a voice message, only when it is a real file inside `voice_out`."""
    if not file_path or voice_out is None:
        return None
    path = Path(file_path)
    if path.is_symlink() or not path.is_file():
        return None
    try:
        path.resolve().relative_to(voice_out.resolve())
    except ValueError:
        return None
    return path


def may_send(msg: Outbox, owner_id: int | None, approved_groups: frozenset[int]) -> bool:
    """The outbox's privacy check (SEC-26), applied to every row before it is sent.

    The owner's chat gets anything but a poll. Any other chat must be an approved study group
    (`approved_groups`, empty while group mode is off), and then only a `GROUP_MESSAGE_KINDS`
    message: a plain text with no buttons, or a quiz poll. So a row that names a group by
    mistake can never carry the owner's notes, answers, library, review items or predictions.
    Without an `owner_id`, group messages and polls are never sent.
    """
    if owner_id is None:
        return msg.purpose not in GROUP_MESSAGE_KINDS and msg.kind != "poll"
    if msg.chat_id == owner_id:
        return msg.kind != "poll"
    if msg.chat_id not in approved_groups or msg.purpose not in GROUP_MESSAGE_KINDS:
        return False
    if msg.buttons:
        return False
    return msg.kind == ("poll" if msg.purpose == "quiz_poll" else "text")


async def _approved_groups(session: AsyncSession) -> frozenset[int]:
    rows = await session.scalars(select(StudyGroup.chat_id).where(StudyGroup.status == "approved"))
    return frozenset(int(r) for r in rows)


async def _deliver_poll(bot: Any, session: AsyncSession, msg: Outbox) -> Any:
    """A group quiz poll, built from its MCQ at send time and recorded for its answers."""
    from techradar.group.store import group_mcq, poll_spec, record_poll  # import cycle

    mcq = await group_mcq(session, msg.ref_id) if msg.ref_id is not None else None
    spec = poll_spec(mcq) if mcq is not None else None
    if mcq is None or spec is None:
        raise ValueError("the quiz poll's MCQ is gone or may not go to a group")
    sent = await bot.send_poll(
        chat_id=msg.chat_id,
        question=spec.question,
        options=spec.options,
        type="quiz",
        is_anonymous=False,
        correct_option_id=spec.correct_option_id,
        explanation=spec.explanation or None,
    )
    poll_id = getattr(getattr(sent, "poll", None), "id", None)
    if poll_id:
        await record_poll(session, str(poll_id), mcq.id, msg.chat_id)
    return sent


async def _deliver(bot: Any, msg: Outbox, reply_markup: Any, voice_out: Path | None) -> Any:
    if msg.kind == "voice":
        path = voice_file(msg.file_path, voice_out)
        if path is None:
            raise ValueError("voice file missing or outside the voice folder")
        with path.open("rb") as handle:
            return await bot.send_voice(
                chat_id=msg.chat_id, voice=handle, reply_markup=reply_markup
            )
    from telegram import LinkPreviewOptions

    return await bot.send_message(
        chat_id=msg.chat_id,
        text=msg.text,
        reply_markup=reply_markup,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


async def send_pending(
    bot: Any,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    limit: int = 20,
    voice_out: Path | None = None,
    owner_id: int | None = None,
    groups_on: bool = False,
) -> int:
    """Send up to limit pending outbox messages via Telegram.

    `voice_out` is the only folder a `voice` message may be sent from (Phase 6). Every row
    passes `may_send` first (Phase 9); a row it refuses is never retried. `groups_on` stays
    False until the bot has checked privacy mode and the group salt.
    """
    sent_count = 0
    async with session_factory() as session:
        stmt = (
            select(Outbox)
            .where(Outbox.sent_at.is_(None), Outbox.attempts < MAX_ATTEMPTS)
            .order_by(Outbox.id.asc())
            .limit(limit)
        )
        res = await session.execute(stmt)
        messages = list(res.scalars().all())
        approved: frozenset[int] = frozenset()
        if groups_on and owner_id is not None and any(m.chat_id != owner_id for m in messages):
            approved = await _approved_groups(session)

        for msg in messages:
            if not may_send(msg, owner_id, approved):
                msg.attempts = MAX_ATTEMPTS
                msg.last_error = "refused: not for this chat"
                logger.warning("outbox message %d refused for chat %s", msg.id, msg.chat_id)
                continue
            try:
                reply_markup = None
                if msg.buttons:
                    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

                    keyboard = [
                        [InlineKeyboardButton(b["text"], callback_data=b["data"]) for b in row]
                        for row in msg.buttons
                    ]
                    reply_markup = InlineKeyboardMarkup(keyboard)

                if msg.kind == "poll":
                    sent = await _deliver_poll(bot, session, msg)
                else:
                    sent = await _deliver(bot, msg, reply_markup, voice_out)
                msg.sent_at = datetime.now(UTC)
                msg.sent_message_id = getattr(sent, "message_id", 1)
                sent_count += 1
            except Exception as exc:
                msg.attempts += 1
                msg.last_error = str(exc)[:500]
                logger.warning(
                    "Failed to deliver outbox message %d (attempt %d): %s",
                    msg.id,
                    msg.attempts,
                    exc,
                )

        await session.commit()

    return sent_count
