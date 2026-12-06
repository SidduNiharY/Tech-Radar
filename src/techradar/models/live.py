"""The worker's live role router (Phase 10 Task 1). SEC-23, SEC-30.

`RoleRouter` holds which model serves each role in this process. It starts from `roles.yaml`
and is rebuilt from the Postgres registry (`load_roles_from_db`) whenever the registry
changes. `listen` keeps it fresh: `LISTEN model_changed`, with a poll every `poll_s` seconds
as the fallback (no notification for a while, or no LISTEN connection at all).

Security:
- A notification is only a hint. Its payload is ignored; the registry rows are read again and
  are the only truth, so a stray `NOTIFY model_changed` from any database client can at most
  cause one extra read.
- A registry that fails the checks (a worker/checker family clash, an unknown tag shape) is
  never applied: the router keeps the last good roles and logs an error.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from techradar.db.models import ModelRegistry
from techradar.llm.roles import Role, RoleConfigError, RoleModel, load_roles
from techradar.models.registry import DEFAULT_ROLES_PATH, NOTIFY_CHANNEL, load_roles_from_db

logger = logging.getLogger(__name__)

POLL_S = 30.0
Stamp = tuple[tuple[str, str, str], ...]
Loader = Callable[[AsyncSession, Path], Awaitable[dict[Role, RoleModel]]]


async def registry_stamp(session: AsyncSession) -> Stamp:
    """The registry rows (at most one per role), to tell whether anything changed."""
    rows = await session.execute(
        select(ModelRegistry.role, ModelRegistry.ollama_tag, ModelRegistry.family).order_by(
            ModelRegistry.role
        )
    )
    return tuple((str(r.role), str(r.ollama_tag), str(r.family)) for r in rows)


class RoleRouter:
    """Roles for this process: the yaml seed until the first reload, then the registry."""

    def __init__(
        self,
        fallback: Path = DEFAULT_ROLES_PATH,
        *,
        loader: Loader = load_roles_from_db,
        stamp: Callable[[AsyncSession], Awaitable[Stamp]] = registry_stamp,
    ) -> None:
        self.fallback = fallback
        self._loader = loader
        self._stamp_of = stamp
        self._roles: dict[Role, RoleModel] | None = None
        self._stamp: Stamp | None = None
        self.reloads = 0

    def roles(self) -> dict[Role, RoleModel]:
        """A copy of the current roles (the yaml seed if nothing was loaded yet)."""
        if self._roles is None:
            self._roles = load_roles(self.fallback, allow_cloud=False)
        return dict(self._roles)

    async def refresh(self, session: AsyncSession) -> bool:
        """Rebuild from the registry if its rows changed. True when the roles were replaced."""
        stamp = await self._stamp_of(session)
        if stamp == self._stamp and self._roles is not None:
            return False
        try:
            roles = await self._loader(session, self.fallback)
        except (RoleConfigError, ValidationError, ValueError) as err:
            logger.error("model registry rejected, keeping the current roles: %s", err)
            return False
        self._roles, self._stamp = roles, stamp
        self.reloads += 1
        logger.info("roles reloaded from the model registry")
        return True


class Notifier(Protocol):
    """The part of a psycopg AsyncConnection that `listen` uses."""

    async def execute(self, query: Any, *args: Any, **kwargs: Any) -> Any: ...

    def notifies(self, *, timeout: float | None = None, stop_after: int | None = None) -> Any: ...


Connect = Callable[[], Awaitable[AbstractAsyncContextManager[Notifier]]]


async def refresh_router(router: RoleRouter, sessions: async_sessionmaker[AsyncSession]) -> None:
    try:
        async with sessions() as session:
            await router.refresh(session)
    except Exception as err:  # the database is away: keep the roles, try again later
        logger.warning("model registry read failed: %s", type(err).__name__)


async def _wait(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def listen(
    router: RoleRouter,
    connect: Connect,
    sessions: async_sessionmaker[AsyncSession],
    *,
    poll_s: float = POLL_S,
    stop: asyncio.Event | None = None,
) -> None:
    """Keep `router` fresh until `stop` is set: on every `model_changed`, and every `poll_s`."""
    stop = stop or asyncio.Event()
    while not stop.is_set():
        try:
            async with await connect() as conn:
                await conn.execute(f"LISTEN {NOTIFY_CHANNEL}")
                await refresh_router(router, sessions)  # catch up on anything missed
                while not stop.is_set():
                    async for _notify in conn.notifies(timeout=poll_s, stop_after=1):
                        pass  # the payload is ignored: the rows are read again
                    await refresh_router(router, sessions)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # no LISTEN connection: poll instead, retry LISTEN later
            name = type(err).__name__
            logger.warning("LISTEN %s unavailable (%s); polling", NOTIFY_CHANNEL, name)
            await refresh_router(router, sessions)
            await _wait(stop, poll_s)
