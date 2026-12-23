"""Official answer keys: the offline parts of Phase 8 Task 6b.

- `load_capture_pattern` accepts the owner's pattern only when it starts with
  `^https://<official host>/`, the host written with escaped dots only, and the pattern
  has no alternation (`|`): otherwise a pattern could match another site.
- `matching_links` finds links on an already fetched page with the standard library's
  HTML parser (never a model), and keeps a link only when it matches the pattern AND is
  itself `https` on an official host without userinfo or port (defence in depth). The
  page and the links it looks at are bounded.
- `render_answer_key_notice` shows a cleaned, shortened file name.

WIRING(claude): fetching is not built. `capture_answer_keys` (fetch the watched page
through the fetcher, download each new matching PDF into `library-packs/answer_keys/`)
needs the exam bodies' hosts in `infra/squid/allowlist.txt`, which only the owner adds.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit

from techradar.library.inbox import clean_text
from techradar.security.urls import check_url

OFFICIAL_SUFFIXES = (".gov.in", ".nic.in", ".ac.in", ".edu.in")
OFFICIAL_DOMAINS = frozenset(
    {
        "rbi.org.in",
        "ibps.in",
        "sbi.co.in",
        "nios.ac.in",
    }
)
MAX_PAGE_CHARS = 2_000_000
MAX_PAGE_BYTES = 2_000_000
MAX_ANSWER_KEY_BYTES = 20_000_000
MAX_HREFS = 5_000
MAX_HREF_CHARS = 2_000
MAX_LINKS = 20
MAX_NOTICE_NAME = 120
MAX_NOTICE_EXAM = 40
USER_AGENT = "TechRadarBrain/0.1 (personal, non-commercial)"
_PREFIX = "^https://"
# Labels of letters, digits and hyphens joined by escaped dots, then the path's slash.
_HOST = re.compile(r"([A-Za-z0-9-]+(?:\\\.[A-Za-z0-9-]+)+)/")
_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class AnswerKeyHttpClient(Protocol):
    """Minimal async HTTP client interface for offline-testable answer-key captures."""

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float = 20.0,  # noqa: ASYNC109
        follow_redirects: bool = False,
    ) -> Any: ...


def is_official_host(host: str) -> bool:
    """Return True if host belongs to an allowlisted official government/academic portal."""
    h = host.strip().lower().rstrip(".")
    if not h:
        return False
    if any(h == d or h.endswith("." + d) for d in OFFICIAL_DOMAINS):
        return True
    if any(h.endswith(s) and len(h) > len(s) for s in OFFICIAL_SUFFIXES):
        return True
    return False


def load_capture_pattern(pattern_str: str) -> re.Pattern[str]:
    """Validate and compile an answer key capture pattern anchored to an official host."""
    if not pattern_str.startswith(_PREFIX):
        raise ValueError("Pattern must start with '^https://'")
    if "|" in pattern_str:
        raise ValueError("Pattern must not use alternation ('|')")
    m = _HOST.match(pattern_str, len(_PREFIX))
    if m is None:
        raise ValueError(
            "Pattern must name the host with escaped dots, then '/', e.g. ^https://ssc\\.gov\\.in/"
        )
    host = m.group(1).replace("\\.", ".").lower()
    if not is_official_host(host):
        raise ValueError(f"Host '{host}' is not an allowlisted official host")
    return re.compile(pattern_str)


class _HrefParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a" and len(self.hrefs) < MAX_HREFS:
            for k, v in attrs:
                if k.lower() == "href" and v:
                    self.hrefs.append(v)


def _official_https(url: str) -> bool:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and parts.username is None
        and parts.password is None
        and port is None
        and is_official_host(parts.hostname or "")
    )


def matching_links(html: str, base_url: str, pattern: re.Pattern[str]) -> list[str]:
    """Absolute https links to official hosts matching pattern, in page order, deduplicated,
    at most 20. Only the first 2,000,000 characters and 5,000 links of a page are read."""
    parser = _HrefParser()
    parser.feed(html[:MAX_PAGE_CHARS])
    parser.close()

    seen: set[str] = set()
    matches: list[str] = []
    for href in parser.hrefs:
        if len(href) > MAX_HREF_CHARS:
            continue
        abs_url = urljoin(base_url, href.strip())
        if abs_url in seen or not pattern.search(abs_url) or not _official_https(abs_url):
            continue
        seen.add(abs_url)
        matches.append(abs_url)
        if len(matches) >= MAX_LINKS:
            break
    return matches


def render_answer_key_notice(file_name: str, exam: str) -> str:
    """Render notification message when an official answer key is captured."""
    name = clean_text(file_name, MAX_NOTICE_NAME) or "answer key"
    label = clean_text(exam, MAX_NOTICE_EXAM).upper()
    return f"New answer key saved: {name} ({label}). It's in your library."


def _safe_exam_slug(exam: str) -> str:
    slug = _SLUG_RE.sub("_", exam.strip().lower()).strip("_-")
    return slug[:40] or "exam"


def _response_bytes(resp: Any) -> bytes:
    content = getattr(resp, "content", None)
    if isinstance(content, (bytes, bytearray)):
        return bytes(content)
    text = getattr(resp, "text", None)
    if isinstance(text, str):
        return text.encode("utf-8")
    raise ValueError("HTTP response body is missing")


def _write_pdf_nofollow(base_dir: Path, parts: tuple[str, ...], name: str, data: bytes) -> Path:
    """Create directories and write PDF content-addressed without following symlinks."""
    base_dir.mkdir(parents=True, exist_ok=True)
    dfd = os.open(base_dir, _DIR_FLAGS)
    try:
        for part in parts:
            try:
                os.mkdir(part, 0o750, dir_fd=dfd)
            except FileExistsError:
                pass
            next_fd = os.open(part, _DIR_FLAGS, dir_fd=dfd)
            os.close(dfd)
            dfd = next_fd
        try:
            fd = os.open(
                name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o640,
                dir_fd=dfd,
            )
        except FileExistsError:
            return base_dir.joinpath(*parts, name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
        except BaseException:
            os.unlink(name, dir_fd=dfd)
            raise
    finally:
        os.close(dfd)
    return base_dir.joinpath(*parts, name)


async def capture_answer_keys(
    watch_url: str,
    capture_pattern: str,
    exam: str,
    client: AnswerKeyHttpClient,
    allowed_hosts: frozenset[str],
    packs_dir: Path,
    *,
    seen_urls: set[str] | None = None,
    year: int | None = None,
    timeout_s: float = 20.0,
    max_pdf_bytes: int = MAX_ANSWER_KEY_BYTES,
) -> list[Path]:
    """Fetch a watched official page and save new matching PDFs without decoding them.

    Enforces `load_capture_pattern` and fail-closed `check_url` against `allowed_hosts` on
    both the watched page and every candidate PDF link. Never imports `docling`, `rapidocr`,
    or `techradar.parser` (Import Linter Contract 8, SEC-06).
    """
    pattern = load_capture_pattern(capture_pattern)
    checked_page = check_url(watch_url, allowed_hosts)
    page_resp = await client.get(
        checked_page,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
        timeout=timeout_s,
        follow_redirects=False,
    )
    if getattr(page_resp, "status_code", 0) != 200:
        raise ValueError(f"Watched page returned HTTP {getattr(page_resp, 'status_code', 0)}")
    page_bytes = _response_bytes(page_resp)
    if len(page_bytes) > MAX_PAGE_BYTES:
        raise ValueError("Watched page exceeds size cap")
    html = page_bytes.decode("utf-8", errors="replace")

    links = matching_links(html, checked_page, pattern)
    seen = seen_urls if seen_urls is not None else set()
    yr = str(year if year is not None else datetime.now(UTC).year)
    subdir_parts = ("answer_keys", _safe_exam_slug(exam), yr)
    saved: list[Path] = []

    for link in links:
        if link in seen:
            continue
        checked_link = check_url(link, allowed_hosts)
        pdf_resp = await client.get(
            checked_link,
            headers={"User-Agent": USER_AGENT, "Accept": "application/pdf"},
            timeout=timeout_s,
            follow_redirects=False,
        )
        if getattr(pdf_resp, "status_code", 0) != 200:
            continue
        raw_headers = getattr(pdf_resp, "headers", None) or {}
        ctype = ""
        for k, v in raw_headers.items():
            if str(k).lower() == "content-type":
                ctype = str(v).split(";", 1)[0].strip().lower()
                break
        body = _response_bytes(pdf_resp)
        if len(body) > max_pdf_bytes:
            continue
        if ctype != "application/pdf" and not body.startswith(b"%PDF-"):
            continue
        if not body.startswith(b"%PDF-"):
            continue
        digest = hashlib.sha256(body).hexdigest()
        dest = _write_pdf_nofollow(packs_dir, subdir_parts, f"{digest[:16]}.pdf", body)
        seen.add(link)
        saved.append(dest)

    return saved
