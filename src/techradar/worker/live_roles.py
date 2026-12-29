"""This worker process's role router, kept fresh from the model registry (Phase 10 Task 1).

Jobs read their models with `live_roles()` instead of reading `roles.yaml`. The first job a
worker runs starts the listener (`role_reload_middleware`, set on the Procrastinate app): it
loads the registry once, then `LISTEN model_changed` with a polling fallback
(models/live.py). If the database is away the roles stay as they were (the yaml seed at
first), and no job is blocked by it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from techradar.llm.roles import Role, RoleModel
from techradar.models.live import RoleRouter, listen, refresh_router

logger = logging.getLogger(__name__)

_CONTAINER_ROLES_PATH = Path("/infra/models/roles.yaml")
ROUTER = RoleRouter(
    _CONTAINER_ROLES_PATH if _CONTAINER_ROLES_PATH.is_file() else Path("infra/models/roles.yaml")
)
START_TIMEOUT_S = 5.0
_task: asyncio.Task[None] | None = None


def live_roles() -> dict[Role, RoleModel]:
    """The roles this process uses now (a copy)."""
    return ROUTER.roles()


async def _connect() -> Any:
    import psycopg

    from techradar.settings import get_settings, read_secret

    s = get_settings()
    return await psycopg.AsyncConnection.connect(
        host=s.db_host,
        port=s.db_port,
        dbname=s.db_name,
        user="tr_app",
        password=read_secret("tr_app_password", s.secrets_dir),
        autocommit=True,
        connect_timeout=5,
    )


async def ensure_listener() -> None:
    """Load the registry once and start the listener, once per process (event loop)."""
    global _task
    if _task is not None and not _task.done():
        return
    from techradar.db.engine import make_session_factory
    from techradar.settings import Settings, get_settings

    try:
        settings = get_settings()
    except Exception:
        settings = Settings(telegram_owner_chat_id=1)
    sessions = make_session_factory("app", settings)
    try:
        await asyncio.wait_for(refresh_router(ROUTER, sessions), timeout=START_TIMEOUT_S)
    except TimeoutError:
        logger.warning("model registry not read at start; using the current roles")
    _task = asyncio.create_task(listen(ROUTER, _connect, sessions), name="model_changed")


async def role_reload_middleware(
    call_next: Callable[[], Awaitable[Any]], context: Any, worker: Any
) -> Any:
    """Worker middleware: make sure the listener runs, then run the job."""
    try:
        await ensure_listener()
    except Exception as err:  # never fail a job because of the listener
        logger.warning("model_changed listener not started: %s", type(err).__name__)
    return await call_next()
