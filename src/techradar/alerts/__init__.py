from __future__ import annotations

from techradar.alerts.setup import load_watches, setup_watches
from techradar.alerts.watcher import (
    ChangeEvent,
    PollResult,
    clean_exam_notice_title,
    fetch_watch_snapshot_title,
    is_alert_sent,
    parse_changedetection_watches,
    poll_changes,
    record_and_enqueue_alert,
    render_alert,
    run_exam_poll,
)

__all__ = [
    "ChangeEvent",
    "PollResult",
    "clean_exam_notice_title",
    "fetch_watch_snapshot_title",
    "is_alert_sent",
    "load_watches",
    "parse_changedetection_watches",
    "poll_changes",
    "record_and_enqueue_alert",
    "render_alert",
    "run_exam_poll",
    "setup_watches",
]
