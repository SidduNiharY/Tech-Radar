from __future__ import annotations

import re
import urllib.parse
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import Alert, ExamWatch
from techradar.exams.watcher import clean_exam_notice_title as _strip_notice_markup
from techradar.messaging.outbox import enqueue_message

_SAFE_WATCH_UUID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
ALLOWED_CHANGEDETECTION_HOSTS = frozenset({"changedetection", "127.0.0.1", "localhost"})


def validate_changedetection_base_url(base_url: str) -> str:
    """Ensure `base_url` points strictly to the internal changedetection service."""
    parsed = urllib.parse.urlsplit(base_url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError("changedetection base_url must use http or https")
    if parsed.username or parsed.password:
        raise ValueError("userinfo is forbidden in changedetection base_url")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_CHANGEDETECTION_HOSTS:
        raise ValueError(f"disallowed changedetection host: {host!r}")
    return base_url.strip().rstrip("/")


TRAILING_DATE_RE = re.compile(
    r"[-–—|:/,]?\s*"
    r"(?:"
    r"[\(\[]\s*(?:(?:dt\.?|dated|date)\s*[:.-]?\s*)?"
    r"(?:"
    r"\d{1,2}[-/.–]\d{1,2}[-/.–]\d{2,4}"
    r"|\d{4}[-/.–]\d{1,2}[-/.–]\d{1,2}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+[,\s]+\d{2,4}"
    r"|[A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?[,\s]+\d{2,4}"
    r")\s*[\)\]]"
    r"|"
    r"(?:(?:dt\.?|dated|date)\s*[:.-]?\s*)?"
    r"(?:"
    r"\d{1,2}[-/.–]\d{1,2}[-/.–]\d{2,4}"
    r"|\d{4}[-/.–]\d{1,2}[-/.–]\d{1,2}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)[,\s]+\d{2,4}"
    r")"
    r")\s*$",
    re.IGNORECASE,
)


def clean_exam_notice_title(title: str) -> str:
    """Clean noise, trailing dates, and excessive whitespace from an exam notice headline.

    Reuses `techradar.exams.watcher.clean_exam_notice_title` to strip scripts, styles, raw HTML
    tags, embedded URLs, and control/bidi characters while preserving Indic scripts and exam
    acronyms, then strips trailing dates and separator noise.
    """
    text = _strip_notice_markup(title)
    if not text:
        return ""
    text = TRAILING_DATE_RE.sub("", text)
    text = text.rstrip(" -–—|:/,")
    return re.sub(r"\s+", " ", text).strip()


class ChangeEvent(BaseModel):
    """Change event detected on a monitored exam watch target."""

    watch_uuid: str
    title: str
    url: str
    changed_at: datetime


def parse_changedetection_watches(
    payload: Mapping[str, Any],
    since: datetime,
) -> list[ChangeEvent]:
    """Parse changedetection `/api/v1/watch` JSON into sanitized `ChangeEvent` objects.

    Filters strictly to watches with `last_changed` after `since`. Titles are passed through
    `clean_exam_notice_title` so zero raw HTML or embedded links propagate.
    """
    since_utc = since.replace(tzinfo=UTC) if since.tzinfo is None else since.astimezone(UTC)
    events: list[ChangeEvent] = []
    for watch_uuid, info in payload.items():
        if not isinstance(watch_uuid, str) or not isinstance(info, Mapping):
            continue
        raw_changed = info.get("last_changed")
        if raw_changed is None or isinstance(raw_changed, bool):
            continue
        try:
            ts = float(raw_changed)
        except TypeError, ValueError:
            continue
        if ts <= 0:
            continue
        changed_at = datetime.fromtimestamp(ts, tz=UTC)
        if changed_at <= since_utc:
            continue
        raw_title = str(info.get("title") or "")
        raw_url = str(info.get("url") or "").strip()
        events.append(
            ChangeEvent(
                watch_uuid=watch_uuid,
                title=clean_exam_notice_title(raw_title),
                url=raw_url,
                changed_at=changed_at,
            )
        )
    events.sort(key=lambda e: e.changed_at)
    return events


async def poll_changes(
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    since: datetime,
) -> list[ChangeEvent]:
    """Poll changedetection.io `/api/v1/watch` and return watches changed after `since`."""
    root = validate_changedetection_base_url(base_url)
    resp = await client.get(
        f"{root}/api/v1/watch",
        headers={"x-api-key": api_key},
        follow_redirects=False,
    )
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, Mapping):
        return []
    return parse_changedetection_watches(payload, since)


async def fetch_watch_snapshot_title(
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    watch_uuid: str,
) -> str:
    """Fetch a watch's latest snapshot text and sanitize it through `clean_exam_notice_title`."""
    if not _SAFE_WATCH_UUID_RE.fullmatch(watch_uuid):
        raise ValueError("invalid watch_uuid")
    root = validate_changedetection_base_url(base_url)
    resp = await client.get(
        f"{root}/api/v1/watch/{watch_uuid}/history/latest",
        headers={"x-api-key": api_key},
        follow_redirects=False,
    )
    resp.raise_for_status()
    return clean_exam_notice_title(resp.text[:2000])


def render_alert(e: ChangeEvent) -> str:
    """Render plain-text exam alert message for Telegram outbox.

    Title and URL come strictly from the ChangeEvent (configured exam_watches row),
    never from unvetted page body.
    """
    return f"📅 Exam update: {e.title} changed. Open: {e.url}"


async def is_alert_sent(
    session: AsyncSession,
    watch_id: int,
    changed_at: datetime,
) -> bool:
    """Check if an alert for this watch and timestamp has already been recorded/sent."""
    stmt = (
        select(Alert.id)
        .where(
            Alert.watch_id == watch_id,
            Alert.changed_at == changed_at,
        )
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none() is not None


async def record_and_enqueue_alert(
    session: AsyncSession,
    watch_id: int,
    event: ChangeEvent,
    owner_chat_id: int,
) -> int | None:
    """Record an Alert row in the database and enqueue to outbox with purpose='alert'.

    Ref_id is set to alert.id. Returns the new Alert id, or None if already sent.
    """
    if await is_alert_sent(session, watch_id, event.changed_at):
        return None

    alert = Alert(
        watch_id=watch_id,
        changed_at=event.changed_at,
        sent_at=None,
    )
    session.add(alert)
    await session.flush()

    text = render_alert(event)
    await enqueue_message(
        session,
        owner_chat_id,
        text,
        purpose="alert",
        ref_id=alert.id,
    )
    return alert.id


class PollResult(BaseModel):
    """Summary of an exam poll run."""

    events_count: int = 0
    alerts_sent: int = 0
    alerts_skipped: int = 0
    alert_ids: list[int] = Field(default_factory=list)


async def run_exam_poll(
    session: AsyncSession,
    *,
    now: datetime,
    events: list[ChangeEvent],
    owner_chat_id: int,
) -> PollResult:
    """Process incoming change events, deduplicate, record alerts, and enqueue to outbox.

    Title and URL used in the alert message come strictly from the configured exam_watches row;
    an event whose watch_uuid is not a configured watch is skipped.
    """
    alerts_sent = 0
    alerts_skipped = 0
    alert_ids: list[int] = []

    for event in events:
        # Only a watch the owner configured can alert (matched by its stored watch_uuid): an
        # event for any other uuid is dropped, so page-supplied text never becomes a watch.
        result = await session.execute(
            select(ExamWatch).where(ExamWatch.watch_uuid == event.watch_uuid)
        )
        watch = result.scalar_one_or_none()
        if watch is None:
            alerts_skipped += 1
            continue

        # Title and URL come strictly from exam_watches row
        configured_event = ChangeEvent(
            watch_uuid=watch.watch_uuid,
            title=watch.title,
            url=watch.url,
            changed_at=event.changed_at,
        )

        alert_id = await record_and_enqueue_alert(
            session,
            watch.id,
            configured_event,
            owner_chat_id,
        )
        if alert_id is not None:
            alerts_sent += 1
            alert_ids.append(alert_id)
        else:
            alerts_skipped += 1

    return PollResult(
        events_count=len(events),
        alerts_sent=alerts_sent,
        alerts_skipped=alerts_skipped,
        alert_ids=alert_ids,
    )
