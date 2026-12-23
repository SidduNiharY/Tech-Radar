from __future__ import annotations

import json
import urllib.parse
from collections.abc import Mapping
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from techradar.security.text import sanitize_text
from techradar.security.urls import check_url

WIKIPEDIA_LICENSE = "CC BY-SA 4.0"
MAX_SUMMARY_BYTES = 256_000
USER_AGENT = "TechRadarBrain/0.1 (personal, non-commercial)"


class WikipediaFetchError(RuntimeError):
    """Raised when a Wikipedia summary request fails or returns an invalid payload."""


class WikipediaSummary(BaseModel):
    """Minimal sanitized summary metadata returned by Wikipedia's REST API."""

    model_config = ConfigDict(extra="forbid")

    title: str
    extract: str
    url: str
    license: str = WIKIPEDIA_LICENSE


class WikipediaHttpClient(Protocol):
    """Minimal async HTTP client interface for offline-testable Wikipedia fetches."""

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float = 10.0,  # noqa: ASYNC109
        follow_redirects: bool = False,
    ) -> Any: ...


def wikipedia_url(title: str, lang: Literal["en"] = "en") -> str:
    """Generate the official Wikipedia REST API HTML endpoint URL for a page title."""
    quoted = urllib.parse.quote(title)
    return f"https://{lang}.wikipedia.org/w/rest.php/v1/page/{quoted}/html"


def wikipedia_summary_url(title: str, lang: Literal["en"] = "en") -> str:
    """Generate the official Wikipedia REST API summary endpoint URL for a page title."""
    quoted = urllib.parse.quote(title.strip(), safe="")
    return f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quoted}"


def _response_bytes(resp: Any) -> bytes:
    content = getattr(resp, "content", None)
    if isinstance(content, (bytes, bytearray)):
        return bytes(content)
    text = getattr(resp, "text", None)
    if isinstance(text, str):
        return text.encode("utf-8")
    raise WikipediaFetchError("Wikipedia response body is missing")


async def fetch_wikipedia_summary(
    topic: str,
    client: WikipediaHttpClient,
    allowed_hosts: frozenset[str],
    *,
    lang: Literal["en"] = "en",
    timeout_s: float = 10.0,
    max_bytes: int = MAX_SUMMARY_BYTES,
) -> WikipediaSummary:
    """Fetch a Wikipedia page summary after fail-closed allowlist verification (SEC-05).

    Raises `UrlRejected` when `en.wikipedia.org` (or the requested language host) is not
    permitted by `allowed_hosts`. Never follows redirects.
    """
    cleaned_topic = topic.strip()
    if not cleaned_topic:
        raise ValueError("topic must not be empty")

    checked = check_url(wikipedia_summary_url(cleaned_topic, lang=lang), allowed_hosts)
    resp = await client.get(
        checked,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=timeout_s,
        follow_redirects=False,
    )
    status_code = getattr(resp, "status_code", 0)
    if status_code != 200:
        raise WikipediaFetchError(f"Wikipedia returned HTTP {status_code}")

    raw = _response_bytes(resp)
    if len(raw) > max_bytes:
        raise WikipediaFetchError("Wikipedia summary response exceeds size cap")

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise WikipediaFetchError("Wikipedia summary response is not valid JSON") from exc

    if not isinstance(payload, dict):
        raise WikipediaFetchError("Wikipedia summary payload must be a JSON object")

    title = sanitize_text(str(payload.get("title") or cleaned_topic)).strip()[:300]
    extract = sanitize_text(str(payload.get("extract") or "")).strip()[:4000]
    if not title or not extract:
        raise WikipediaFetchError("Wikipedia summary is missing title or extract")

    page_url = checked
    content_urls = payload.get("content_urls")
    if isinstance(content_urls, dict):
        desktop = content_urls.get("desktop")
        candidate = desktop.get("page") if isinstance(desktop, dict) else None
        if isinstance(candidate, str) and candidate:
            try:
                page_url = check_url(candidate, allowed_hosts)
            except Exception:
                page_url = checked

    return WikipediaSummary(
        title=title,
        extract=extract,
        url=page_url,
        license=WIKIPEDIA_LICENSE,
    )
