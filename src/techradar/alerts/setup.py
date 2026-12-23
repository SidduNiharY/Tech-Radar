"""Idempotent changedetection.io watch setup (Phase 3 Task 7).

Validates every watch URL strictly against the Squid egress allowlist (`check_url`) fail-closed
BEFORE making any API request, so non-allowlisted URLs are never registered.

SEC: SEC-05, SEC-10, SEC-25.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import yaml

from techradar.alerts.watcher import (
    clean_exam_notice_title,
    validate_changedetection_base_url,
)
from techradar.security.urls import UrlRejected, check_url, load_allowlist

logger = logging.getLogger(__name__)


def _normalize_existing_url(raw: str, allowed: frozenset[str]) -> str:
    try:
        return check_url(raw, allowed)
    except UrlRejected:
        return raw.strip().rstrip("/").lower()


async def setup_watches(
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    watches: Sequence[dict[str, Any]],
    allowed: frozenset[str],
) -> int:
    """Register missing watches on changedetection.io idempotently by normalized URL.

    Raises `UrlRejected` immediately (before calling the API) if any watch URL is not allowed
    by `allowed`. Returns the number of newly created watches.
    """
    validated: list[tuple[str, str]] = []
    for entry in watches:
        raw_url = str(entry.get("url", "")).strip()
        raw_title = str(entry.get("title", "")).strip()
        norm_url = check_url(raw_url, allowed)  # fail-closed
        clean_title = clean_exam_notice_title(raw_title) or norm_url
        validated.append((norm_url, clean_title))

    if not validated:
        return 0

    root = validate_changedetection_base_url(base_url)
    headers = {"x-api-key": api_key}
    resp = await client.get(f"{root}/api/v1/watch", headers=headers, follow_redirects=False)
    resp.raise_for_status()
    payload = resp.json()

    existing_urls: set[str] = set()
    if isinstance(payload, dict):
        for info in payload.values():
            if isinstance(info, dict) and isinstance(info.get("url"), str):
                existing_urls.add(_normalize_existing_url(info["url"], allowed))

    created = 0
    for norm_url, clean_title in validated:
        if norm_url in existing_urls:
            continue
        post_resp = await client.post(
            f"{root}/api/v1/watch",
            headers=headers,
            json={"url": norm_url, "title": clean_title},
            follow_redirects=False,
        )
        post_resp.raise_for_status()
        existing_urls.add(norm_url)
        created += 1

    return created


def load_watches(path: Path) -> list[dict[str, str]]:
    """Load watch definitions `{title, url}` from YAML using `yaml.safe_load`."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("watches YAML must be a list of {title, url} mappings")
    items: list[dict[str, str]] = []
    for entry in raw:
        if not isinstance(entry, dict) or "url" not in entry or "title" not in entry:
            raise ValueError("each watch entry must contain 'title' and 'url'")
        items.append({"title": str(entry["title"]), "url": str(entry["url"])})
    return items


async def _main() -> None:
    from techradar.settings import get_settings, read_secret

    settings = get_settings()
    allowed = load_allowlist(settings.squid_allowlist)
    watches = load_watches(Path("infra/changedetection/watches.yaml"))
    api_key = read_secret("changedetection_api_key", settings.secrets_dir)
    async with httpx.AsyncClient(timeout=15.0, trust_env=False, follow_redirects=False) as client:
        created = await setup_watches(
            client, "http://changedetection:5000", api_key, watches, allowed
        )
    logger.info("changedetection watches created: %d", created)


if __name__ == "__main__":
    import asyncio

    asyncio.run(_main())
