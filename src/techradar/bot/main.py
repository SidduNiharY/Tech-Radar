"""Owner-only Telegram bot application (Phase 2b Task 6).

SEC: SEC-26, SEC-37, SEC-39, SEC-41.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from telegram import (
    Audio,
    Document,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MessageOrigin,
    Update,
    VideoNote,
    Voice,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    ContextTypes,
    MessageHandler,
    PollAnswerHandler,
    filters,
)

from techradar.bot.book_ask import find_ready_doc, handle_ask, reply_message_id
from techradar.bot.callbacks import handle_callback_query
from techradar.bot.drill import start_drill
from techradar.bot.econ import handle_econ
from techradar.bot.english_commands import (
    handle_essay_reply,
    handle_polish,
    handle_reflection_reply,
    handle_story,
    story_is_open,
)
from techradar.bot.factcheck_command import handle_check
from techradar.bot.group_handlers import (
    handle_group_message,
    handle_groups_command,
    handle_my_chat_member,
    handle_poll_answer,
    is_group_chat,
    setup_groups,
)
from techradar.bot.improvements_command import handle_fix, handle_improvements
from techradar.bot.intake import (
    NOT_SAVED_REPLY,
    handle_document,
    handle_link,
    handle_paste,
    is_owner_message,
)
from techradar.bot.mock_intake import mock_handler
from techradar.bot.packs_command import packs_reply
from techradar.bot.planner_commands import handle_planner_command
from techradar.bot.practice_commands import COMMAND_JOBS, handle_inbox, handle_practice_command
from techradar.bot.predict import find_prediction, handle_predict, handle_prediction_reply
from techradar.bot.render import START_TEXT, render_status
from techradar.bot.reply_target import find_reply_target
from techradar.bot.routing import route_update
from techradar.bot.setup_command import handle_setup
from techradar.bot.take_reply import handle_take
from techradar.bot.voice_intake import handle_voice
from techradar.db.engine import make_session_factory
from techradar.library.quarantine import quarantine_listing
from techradar.logs import configure_logging
from techradar.messaging.outbox import send_pending
from techradar.ops.status import (
    check_db_live,
    check_disk_live,
    check_ollama_live,
    collect_status,
)
from techradar.settings import get_settings, read_secret
from techradar.voice.intake import NOT_VOICE_REPLY
from techradar.worker.names import queue_for_task

logger = logging.getLogger(__name__)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle incoming messages and dispatch to routed handler."""
    if not update.effective_chat or not update.message:
        return

    chat_id = update.effective_chat.id
    text = update.message.text
    settings = get_settings()

    # --- Phase 9: a group chat never reaches the owner's handlers below (SEC-26) ---
    if chat_id != settings.telegram_owner_chat_id and is_group_chat(update.effective_chat):
        await handle_group_message(update, context)
        return

    # --- Phase 3 Task 3: a document is checked before any download, owner only (SEC-26) ---
    if isinstance(getattr(update.message, "document", None), Document):
        if not is_owner_message(update, settings.telegram_owner_chat_id):
            logger.warning("ignored a file from chat %s", chat_id)
            return
        try:
            await handle_document(update, context)
        except Exception:
            logger.exception("could not take a document from the owner")
            await update.message.reply_text(NOT_SAVED_REPLY)
        return

    # --- Phase 6 Task 1: a voice note is checked before any download, owner only (SEC-26) ---
    message = update.message
    if isinstance(getattr(message, "voice", None), Voice):
        if not is_owner_message(update, settings.telegram_owner_chat_id):
            logger.warning("ignored a voice note from chat %s", chat_id)
            return
        try:
            await handle_voice(update, context)
        except Exception:
            logger.exception("could not take a voice note from the owner")
            await message.reply_text(NOT_SAVED_REPLY)
        return
    if isinstance(getattr(message, "audio", None), Audio) or isinstance(
        getattr(message, "video_note", None), VideoNote
    ):  # only voice notes are analysed; nothing else is downloaded
        if is_owner_message(update, settings.telegram_owner_chat_id):
            await message.reply_text(NOT_VOICE_REPLY)
        return

    # A reply to a Ready message asks that book. Only the owner's own chat is looked up, and
    # a database failure never silently widens the question to every note.
    reply_id = reply_message_id(update.message)
    ready_doc: int | None = None
    if reply_id is not None and chat_id == settings.telegram_owner_chat_id:
        try:
            ready_doc = await find_ready_doc(context.application.bot_data, chat_id, reply_id)
        except Exception:
            logger.exception("could not look up the Ready message")
            await update.message.reply_text("Not available yet.")
            return

    # --- Phase 3: what the reply points at; a sent briefing message makes it a "My take" ---
    reply_purpose: str | None = None
    reply_ref: int | None = None
    if reply_id is not None and chat_id == settings.telegram_owner_chat_id and ready_doc is None:
        try:
            target = await find_reply_target(context.application.bot_data, chat_id, reply_id)
        except Exception:
            logger.exception("could not look up the replied-to message")
            await update.message.reply_text("Not available yet.")
            return
        if target is not None:
            reply_purpose, reply_ref = target

    # --- Phase 7: a reply to a prediction reminder (the owner's own chat only) ---
    prediction_id: int | None = None
    if reply_id is not None and chat_id == settings.telegram_owner_chat_id:
        try:
            prediction_id = await find_prediction(context.application.bot_data, chat_id, reply_id)
        except Exception:
            logger.exception("could not look up the prediction reminder")

    # --- Phase 6: is a /story draft open? (the owner's own chat only) ---
    story_open = False
    if chat_id == settings.telegram_owner_chat_id and text and not text.startswith("/"):
        try:
            story_open = await story_is_open(context.application.bot_data, chat_id)
        except Exception:
            logger.exception("could not look up the story draft")

    routed = route_update(
        chat_id=chat_id,
        text=text,
        owner_id=settings.telegram_owner_chat_id,
        reply_to_message_id=reply_id,
        ready_message_ids=frozenset({reply_id}) if ready_doc and reply_id else frozenset(),
        reply_to_purpose=reply_purpose,
        reply_to_ref=reply_ref,
        prediction_message_ids=(
            frozenset({reply_id}) if prediction_id and reply_id else frozenset()
        ),
        story_open=story_open,
        # Phase 7 Task 8: a forward (someone else's words) is only ever fact-checked
        forwarded=isinstance(getattr(update.message, "forward_origin", None), MessageOrigin),
    )

    if routed.action == "ignore":
        if chat_id != settings.telegram_owner_chat_id:
            logger.warning("ignored update from chat %s", chat_id)
        return

    if routed.action == "start":
        await update.message.reply_text(START_TEXT)
        return

    if routed.action == "status":
        status = await collect_status(
            check_db=functools.partial(check_db_live, "bot"),
            check_ollama=check_ollama_live,
            check_disk=check_disk_live,
        )
        reply = render_status(status)
        await update.message.reply_text(reply)
        return

    # --- Phase 8 ---
    if routed.action == "drill":  # the router allows it from the owner's own chat only
        await start_drill(update, context.application.bot_data, settings.tz)
        return
    # --- end Phase 8 ---

    if routed.action == "quarantine":  # the router allows it from the owner's own chat only
        session_factory = context.application.bot_data.get("session_factory")
        if session_factory is None:
            await update.message.reply_text("Not available yet.")
            return
        async with session_factory() as session:
            text, buttons = await quarantine_listing(session)
        markup = (
            InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton(b.text, callback_data=b.data) for b in row]
                    for row in buttons
                ]
            )
            if buttons
            else None
        )
        await update.message.reply_text(text, reply_markup=markup)
        return

    # --- Phase 11: the router allows it from the owner's own chat only ---
    if routed.action == "improvements":
        await handle_improvements(update, context.application.bot_data)
        return
    if routed.action == "fix":
        await handle_fix(update, context.application.bot_data, routed.arg)
        return
    if routed.action == "setup":
        await handle_setup(update, context.application.bot_data)
        return

    if routed.action == "groups":  # --- Phase 9: the router allows the owner's own chat only
        await handle_groups_command(update, context.application.bot_data)
        return

    if routed.action == "packs":  # the router allows it from the owner's own chat only
        bot_data = context.application.bot_data
        owner = settings.telegram_owner_chat_id
        reply = await packs_reply(chat_id, owner, bot_data.get("session_factory"))
        if reply is not None:
            await update.message.reply_text(reply)
        return

    # --- Phase 5 ---
    if routed.action in ("study", "stop", "skill"):  # the router allows the owner's chat only
        try:
            reply = await handle_planner_command(
                routed.action, routed.arg, context.application.bot_data
            )
        except Exception:
            logger.exception("planner command failed")
            reply = "Not available yet."
        await update.message.reply_text(reply)
        return

    if routed.action == "inbox":  # --- Phase 3: the review inbox (owner's chat only) ---
        await handle_inbox(update, context.application.bot_data)
        return

    if routed.action in COMMAND_JOBS:  # --- Phase 3: /quiz and /cards queue a job by name ---
        await handle_practice_command(update, context.application.bot_data, routed.action)
        return

    if routed.action == "take" and reply_ref is not None:  # --- Phase 3 ---
        await handle_take(update, context.application.bot_data, routed.arg, reply_ref)
        return

    # --- Phase 7: the router allows both from the owner's own chat only ---
    if routed.action == "econ":
        await handle_econ(update, context.application.bot_data, routed.arg)
        return

    # --- Phase 6: English practice (the router allows the owner's own chat only) ---
    if routed.action == "polish":
        await handle_polish(update, context.application.bot_data, routed.arg)
        return
    if routed.action == "story":
        await handle_story(update, context.application.bot_data, chat_id, None)
        return
    if routed.action == "story_reply":
        await handle_story(update, context.application.bot_data, chat_id, routed.arg)
        return
    if routed.action == "essay_reply" and reply_ref is not None:
        await handle_essay_reply(update, context.application.bot_data, reply_ref, routed.arg)
        return
    if routed.action == "reflection_reply":
        await handle_reflection_reply(update, context.application.bot_data, routed.arg)
        return
    # --- end Phase 6 ---

    if routed.action == "predict":
        today = datetime.now(ZoneInfo(settings.tz)).date()
        await handle_predict(update, context.application.bot_data, routed.arg, today=today)
        return

    # --- Phase 7 Task 8: /check and forwards (the router allows the owner's own chat only) ---
    if routed.action == "check":
        if not is_owner_message(update, settings.telegram_owner_chat_id):
            return
        await handle_check(update, context.application.bot_data, routed.arg)
        return

    if routed.action == "prediction_reply" and prediction_id is not None:
        await handle_prediction_reply(
            update, context.application.bot_data, prediction_id, routed.arg
        )
        return

    # --- Phase 3 Task 3: the router allows both from the owner's own chat only ---
    if routed.action in ("link", "paste"):
        if not is_owner_message(update, settings.telegram_owner_chat_id):
            return
        if routed.action == "link":
            await handle_link(update, context.application.bot_data, routed.arg)
        else:
            await handle_paste(update, context.application.bot_data, routed.arg)
        return

    if routed.action in ("ask", "ask_book"):
        await handle_ask(
            update,
            context.application.bot_data,
            routed.arg,
            doc_id=ready_doc,
            max_chars=settings.max_question_chars,
        )


async def outbox_worker(
    app_bot: Any,
    session_factory: Any,
    voice_out: Path | None = None,
    *,
    owner_id: int | None = None,
    bot_data: dict[str, Any] | None = None,
) -> None:
    """Periodically drain and send pending outbox messages.

    Every row passes the outbox privacy check: only the owner's chat, or an approved study
    group with a group message kind while group mode is on (Phase 9).
    """
    while True:
        try:
            await send_pending(
                app_bot,
                session_factory,
                voice_out=voice_out,
                owner_id=owner_id,
                groups_on=bool((bot_data or {}).get("groups_on")),
            )
        except Exception as exc:
            logger.warning("Error in outbox worker: %s", exc)
        await asyncio.sleep(5.0)


async def post_init(application: Application) -> None:
    """Initialize bot dependencies and launch outbox background loop."""
    settings = get_settings()
    session_factory = make_session_factory("bot", settings)
    application.bot_data["owner_id"] = settings.telegram_owner_chat_id
    application.bot_data["tz"] = settings.tz  # Phase 3: "today" for quiz answers is local
    # /quarantine and its buttons (bot/callbacks.py). No release gate: the bot never runs
    # the Intake Gateway; released library docs are re-gated in the parser sandbox.
    application.bot_data["session_factory"] = session_factory
    # The bot mounts only data/quarantine (rw, to delete held copies); worker-bulk deletes
    # the originals of deleted held library docs, so the bot never writes the library.
    application.bot_data["quarantine_dir"] = settings.data_dir / "quarantine"
    # --- Phase 5 --- (`/skill` defers to worker `io`; bot never mounts `data/vault`)
    application.bot_data["tz"] = settings.tz  # Phase 8: the day a drill question belongs to
    # --- Phase 3 Task 3: the bot's private drop folder for owner PDFs and pasted notes. The
    # worker's owner_file job moves them into raw/; the bot never mounts raw/ or parse-jobs/.
    # Phase 8 `mock` scorecards use its `mock/` subfolder and the worker's owner_mock job.
    application.bot_data["owner_in_dir"] = settings.data_dir / "telegram-in"
    # --- Phase 6 Task 1: voice notes are saved in data/voice/in (the bot's only voice mount)
    application.bot_data["voice_dir"] = settings.data_dir / "voice"

    try:
        from procrastinate import App, PsycopgConnector

        try:
            pw = read_secret("tr_bot_password", settings.secrets_dir)
        except Exception:
            pw = ""

        connector = PsycopgConnector(
            kwargs={
                "host": settings.db_host,
                "port": settings.db_port,
                "dbname": settings.db_name,
                "user": "tr_bot",
                "password": pw,
            }
        )
        proc_app = App(connector=connector)

        class _RoutedTaskDeferrer:
            def __init__(self, router: Any, name: str, queue: str, kwargs: dict[str, Any]) -> None:
                self._router = router
                self._name = name
                self._queue = queue
                self._kwargs = kwargs

            async def defer_async(self, **task_kwargs: Any) -> Any:
                inner = await self._router._ensure_open()
                return await inner.configure_task(
                    name=self._name, queue=self._queue, **self._kwargs
                ).defer_async(**task_kwargs)

        class _RoutedProcrastinateApp:
            """Route `configure_task(name=...)` onto each task's worker queue and open lazily."""

            def __init__(self, inner: Any) -> None:
                self._inner = inner
                self._opened = False
                self._lock = asyncio.Lock()

            async def _ensure_open(self) -> Any:
                async with self._lock:
                    if not self._opened:
                        await self._inner.open_async()
                        self._opened = True
                return self._inner

            def configure_task(self, *, name: str, queue: str | None = None, **kwargs: Any) -> Any:
                target_queue = queue if queue is not None else queue_for_task(name)
                return _RoutedTaskDeferrer(self, name, target_queue, kwargs)

            def __getattr__(self, item: str) -> Any:
                return getattr(self._inner, item)

        application.bot_data["procrastinate_app"] = _RoutedProcrastinateApp(proc_app)
    except Exception as exc:
        logger.warning("Failed to initialize procrastinate in bot: %s", exc)

    # --- Phase 9: study groups only with privacy mode on and the `group_salt` secret ---
    # WIRING(owner): create secrets/group_salt (mode 0600, at least 16 random characters, e.g.
    # `openssl rand -hex 32`) and list it under the bot's `secrets:` in compose.yaml. Without
    # it group mode stays off: groups are left or ignored and nothing is sent to them. Keep
    # Telegram privacy mode on (BotFather /setprivacy: Enable), or group mode stays off too.
    # Known gap: a group upgraded to a supergroup gets a new chat id; the owner re-adds the bot.
    await setup_groups(application.bot, application.bot_data, settings.secrets_dir)

    asyncio.create_task(
        outbox_worker(
            application.bot,
            session_factory,
            settings.data_dir / "voice" / "out",
            owner_id=settings.telegram_owner_chat_id,
            bot_data=application.bot_data,
        )
    )


def main() -> None:
    """Entry point for the Telegram bot daemon."""
    settings = get_settings()
    token = read_secret("telegram_bot_token", settings.secrets_dir)
    configure_logging(secrets=[token])
    # Silence httpx INFO request logging so Telegram Bot API URLs never appear in logs (SEC-10).
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    app = Application.builder().token(token).post_init(post_init).build()
    # Phase 9: every group message goes to the group handler first (leave, ignore or
    # /leaderboard), so no other handler ever sees it.
    app.add_handler(MessageHandler(filters.ChatType.GROUPS, handle_group_message))
    app.add_handler(ChatMemberHandler(handle_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(PollAnswerHandler(handle_poll_answer))
    app.add_handler(mock_handler())  # Phase 8: a `mock` scorecard, before the general handler
    # WIRING(claude): Phase 9 Task 1 (handwritten notes, caption `note`) is not built. It should
    # reuse the owner-only photo path the `mock` caption uses once that moves to the bot's
    # telegram-in drop folder and a worker job (another branch, migration 0015_mock_jobs):
    # `purpose="handwriting"`, the parser sandbox's re-encoded PNG, then `read_handwriting`
    # (Role.VISION, OCR text wrapped as untrusted, NoLinks output). The maths check needs
    # `sympy` `parse_latex` in a spawn child with a 5 s timeout, and `sympy` is not approved
    # (owner). Until then formulas would be stored as `unverified`; never eval or sympify.
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE, handle_message))
    app.add_handler(CallbackQueryHandler(handle_callback_query))

    logger.info("Starting Telegram bot for owner %s...", settings.telegram_owner_chat_id)
    app.run_polling()


if __name__ == "__main__":
    main()
