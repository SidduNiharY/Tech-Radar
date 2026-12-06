"""Read owner pages from the vault without following links (Phase 9 Task 6).

Each folder below the vault root is opened relative to its parent with O_NOFOLLOW, the file
too, and only a regular file under the size cap is read. A planted symlink (to a secret, to
another folder) is refused, never followed. The text comes back sanitized; callers still treat
it as data.

SEC: SEC-18, SEC-20.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Sequence
from pathlib import Path

from techradar.security.text import sanitize_text

MAX_PAGE_BYTES = 200_000
MAX_PAGES = 50
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _open_folder(root: Path, parts: Sequence[str]) -> int | None:
    try:
        fd = os.open(root, _DIR_FLAGS)
    except OSError:
        return None
    for part in parts:
        if not _NAME.fullmatch(part) or part in (".", ".."):
            os.close(fd)
            return None
        try:
            nfd = os.open(part, _DIR_FLAGS, dir_fd=fd)
        except OSError:
            os.close(fd)
            return None
        os.close(fd)
        fd = nfd
    return fd


def _read_in(dfd: int, name: str, max_bytes: int) -> str | None:
    if not _NAME.fullmatch(name):
        return None
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dfd)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as handle:
        st = os.fstat(handle.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            return None
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        return None
    return sanitize_text(raw.decode("utf-8", errors="replace"))


def read_page(vault_root: Path, rel: str, max_bytes: int = MAX_PAGE_BYTES) -> str | None:
    """The sanitized text of `vault_root/rel`, or None (missing, a link, not a file, too big)."""
    parts = [p for p in rel.split("/") if p]
    if not parts:
        return None
    dfd = _open_folder(vault_root, parts[:-1])
    if dfd is None:
        return None
    try:
        return _read_in(dfd, parts[-1], max_bytes)
    finally:
        os.close(dfd)


def read_folder(
    vault_root: Path, folder: str, *, suffix: str = ".md", limit: int = MAX_PAGES
) -> list[tuple[str, str]]:
    """(name, text) of up to `limit` readable pages directly in `folder`, by name."""
    dfd = _open_folder(vault_root, [p for p in folder.split("/") if p])
    if dfd is None:
        return []
    try:
        names = sorted(n for n in os.listdir(dfd) if n.endswith(suffix) and _NAME.fullmatch(n))
        pages: list[tuple[str, str]] = []
        for name in names:
            if len(pages) >= limit:
                break
            text = _read_in(dfd, name, MAX_PAGE_BYTES)
            if text is not None:
                pages.append((name, text))
        return pages
    finally:
        os.close(dfd)
