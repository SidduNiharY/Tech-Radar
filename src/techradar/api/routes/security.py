"""Security screen GET routes: alerts and heartbeat (Phase 4 Task 5b, read-only).

Reads the alerter's log at `settings.alert_log` (a fixed path from the settings, never from a
request). Alert text is returned as data with tokens redacted; the web shows it as text.
A missing or damaged log gives an empty answer, not an error.

Heartbeat `last_sent` is the newest log entry with source `alerter` and rule `heartbeat`; the
heartbeat runner must log one for it to show (see the report).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

import anyio
from fastapi import APIRouter, Query

from techradar.api.deps import AppSettings, Now
from techradar.api.schemas import AlertOut, HeartbeatOut
from techradar.hostsec.alerts import Alert, AlertLog, Level
from techradar.logs import RedactingFilter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/security", tags=["security"])

MAX_ALERTS = 500

Days = Annotated[int, Query(ge=1, le=30)]


def _read(path: Path, since: datetime) -> list[Alert]:
    try:
        return AlertLog(path).since(since)
    except Exception:  # an unreadable log must not break the screen
        logger.warning("alert log unreadable")
        return []


@router.get("/alerts", response_model=list[AlertOut])
async def alerts(settings: AppSettings, now: Now, days: Days = 7) -> list[AlertOut]:
    found = await anyio.to_thread.run_sync(_read, settings.alert_log, now - timedelta(days=days))
    newest = sorted(found, key=lambda a: a.at, reverse=True)[:MAX_ALERTS]
    redact = RedactingFilter().redact
    return [
        AlertOut(
            level=a.level.value,  # type: ignore[arg-type]
            source=a.source,
            rule=a.rule,
            service=a.service,
            summary=redact(a.summary),
            at=a.at,
        )
        for a in newest
    ]


@router.get("/heartbeat", response_model=HeartbeatOut)
async def heartbeat(settings: AppSettings, now: Now) -> HeartbeatOut:
    month = await anyio.to_thread.run_sync(_read, settings.alert_log, now - timedelta(days=30))
    day_start = now - timedelta(hours=24)
    last_day = [a for a in month if a.at >= day_start]
    beats = [a.at for a in month if a.source == "alerter" and a.rule == "heartbeat"]
    return HeartbeatOut(
        last_sent=max(beats) if beats else None,
        critical_24h=sum(1 for a in last_day if a.level == Level.CRITICAL),
        warnings_24h=sum(1 for a in last_day if a.level == Level.WARNING),
    )
