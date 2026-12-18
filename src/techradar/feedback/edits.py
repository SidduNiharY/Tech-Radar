"""Track user edits to AI-generated notes and summaries, compute metrics and critique signals.

SEC: SEC-24 (no symlink following, O_NOFOLLOW + dir_fd, mode 0600 atomic snapshots).
"""

from __future__ import annotations

import contextlib
import difflib
import errno
import hashlib
import logging
import os
import re
import secrets
import stat
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from techradar.db.models import Edit
from techradar.rag.chunker import parse_front_matter

logger = logging.getLogger(__name__)

MAX_NOTE_BYTES: int = 2_000_000
DEFAULT_SNAPSHOT_DIR: Path = Path("data/generated-snapshots")


class SnapshotSecurityError(ValueError):
    """Raised when a snapshot path violates symlink or file-type safety checks."""


class EditMetrics(BaseModel):
    """Metrics comparing generated content with subsequent user edits."""

    length_change: int = Field(description="Character difference (edited - generated)")
    sections_removed: list[str] = Field(
        default_factory=list, description="Markdown ## headings removed by user"
    )
    words_replaced: int = Field(
        default=0, description="Estimated count of replaced or heavily edited words"
    )


def _extract_headings(text: str) -> list[str]:
    """Extract level-2 markdown headings."""
    return [m.group(1).strip() for m in re.finditer(r"^##\s+(.+)$", text, flags=re.MULTILINE)]


def _extract_words(text: str) -> list[str]:
    """Extract tokenized words from text."""
    return re.findall(r"\b\w+\b", text)


def compare_edit(generated: str, edited: str) -> EditMetrics:
    """Compare generated note with edited note to extract diff metrics."""
    gen_headings = _extract_headings(generated)
    edited_headings = set(_extract_headings(edited))
    removed = [h for h in gen_headings if h not in edited_headings]

    length_change = len(edited) - len(generated)

    gen_words = _extract_words(generated)
    edited_words = _extract_words(edited)
    matcher = difflib.SequenceMatcher(None, gen_words, edited_words)

    words_replaced = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "replace":
            words_replaced += max(i2 - i1, j2 - j1)

    return EditMetrics(
        length_change=length_change,
        sections_removed=removed,
        words_replaced=words_replaced,
    )


def diff_ratio(generated: str, edited: str) -> float:
    """Compute overall similarity ratio between generated and edited text."""
    matcher = difflib.SequenceMatcher(None, generated, edited)
    return matcher.ratio()


def generate_critique_signals(
    metrics: EditMetrics,
    original_length: int | None = None,
) -> list[str]:
    """Derive critique signals (e.g. shorten, remove_section) from edit metrics."""
    signals: list[str] = []
    for sec in metrics.sections_removed:
        signals.append(f"remove_section:{sec}")

    if original_length and original_length > 0:
        ratio = metrics.length_change / original_length
        if ratio <= -0.3:
            signals.append("shorten")
    elif metrics.length_change < -200:
        signals.append("shorten")

    if metrics.words_replaced >= 20:
        signals.append("heavy_rephrase")

    return signals


def snapshot_path(doc_path: str, base_dir: Path | None = None) -> Path:
    """Compute deterministic snapshot path from document path."""
    digest = hashlib.sha256(doc_path.encode("utf-8")).hexdigest()
    root = base_dir or DEFAULT_SNAPSHOT_DIR
    return root / f"{digest}.md"


def _open_dir_nofollow(path: Path) -> int:
    """Open an existing directory without following a symlink on the final component."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        return os.open(path, flags)
    except OSError as err:
        if err.errno in (errno.ELOOP, errno.ENOTDIR):
            raise SnapshotSecurityError(
                f"Directory must be a real directory, not a symlink: {path}"
            ) from err
        raise


def _check_not_symlink_entry(dfd: int, name: str) -> None:
    """Refuse if `name` inside `dfd` already exists as a symlink or non-regular file."""
    try:
        st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise SnapshotSecurityError(f"Refusing to write through non-regular snapshot: {name}")


def _read_regular_file_nofollow(dfd: int, name: str, max_bytes: int = MAX_NOTE_BYTES) -> str | None:
    """Read a regular UTF-8 file relative to `dfd` using O_NOFOLLOW; None on symlink/error."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dfd)
    except OSError:
        return None
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode) or fst.st_size == 0 or fst.st_size > max_bytes:
            os.close(fd)
            return None
        try:
            f = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
        with f:
            raw = f.read(max_bytes + 1)
    except OSError:
        return None
    if len(raw) > max_bytes:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def save_snapshot(
    doc_path: str,
    content: str,
    *,
    is_generated: bool = True,
    base_dir: Path | None = None,
) -> Path | None:
    """Save snapshot of generated note content atomically (mode 0600, O_NOFOLLOW, dir_fd)."""
    if not is_generated:
        return None
    root = base_dir or DEFAULT_SNAPSHOT_DIR
    if root.is_symlink():
        raise SnapshotSecurityError(f"Snapshot directory cannot be a symlink: {root}")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)

    digest = hashlib.sha256(doc_path.encode("utf-8")).hexdigest()
    filename = f"{digest}.md"
    tmp_name = f".{digest}.{secrets.token_hex(8)}.tmp"
    payload = content.encode("utf-8")

    dfd = _open_dir_nofollow(root)
    try:
        _check_not_symlink_entry(dfd, filename)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(tmp_name, flags, 0o600, dir_fd=dfd)
        try:
            try:
                f = os.fdopen(fd, "wb")
            except BaseException:
                os.close(fd)
                raise
            with f:
                os.fchmod(f.fileno(), 0o600)
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            _check_not_symlink_entry(dfd, filename)
            os.replace(tmp_name, filename, src_dir_fd=dfd, dst_dir_fd=dfd)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name, dir_fd=dfd)
            raise
    finally:
        os.close(dfd)

    return root / filename


def load_snapshot(doc_path: str, base_dir: Path | None = None) -> str | None:
    """Load latest generated snapshot for document safely without following symlinks."""
    root = base_dir or DEFAULT_SNAPSHOT_DIR
    if root.is_symlink():
        return None
    try:
        dfd = _open_dir_nofollow(root)
    except FileNotFoundError, SnapshotSecurityError, OSError:
        return None
    try:
        digest = hashlib.sha256(doc_path.encode("utf-8")).hexdigest()
        return _read_regular_file_nofollow(dfd, f"{digest}.md")
    finally:
        os.close(dfd)


def _iter_vault_markdown(vault_dir: Path, *, skip: Sequence[str] = ()) -> Iterator[tuple[str, str]]:
    """Yield `(rel_posix_path, content)` for regular `.md` files under `vault_dir` (O_NOFOLLOW)."""
    if vault_dir.is_symlink():
        return
    try:
        root_fd = _open_dir_nofollow(vault_dir)
    except FileNotFoundError, SnapshotSecurityError, OSError:
        return

    skip_set = set(skip)

    def _walk(dfd: int, prefix: str) -> Iterator[tuple[str, str]]:
        try:
            names = sorted(os.listdir(dfd))
        except OSError:
            return
        for name in names:
            if name.startswith(".") or name in (".obsidian", ".trash"):
                continue
            rel = f"{prefix}/{name}" if prefix else name
            if name in skip_set or rel in skip_set:
                continue
            try:
                st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                continue
            if stat.S_ISDIR(st.st_mode):
                try:
                    child_fd = os.open(
                        name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dfd
                    )
                except OSError:
                    continue
                try:
                    yield from _walk(child_fd, rel)
                finally:
                    os.close(child_fd)
            elif stat.S_ISREG(st.st_mode) and name.endswith(".md"):
                if st.st_size == 0 or st.st_size > MAX_NOTE_BYTES:
                    continue
                text = _read_regular_file_nofollow(dfd, name)
                if text is not None:
                    yield rel, text

    try:
        yield from _walk(root_fd, "")
    finally:
        os.close(root_fd)


async def record_edit(
    session: AsyncSession,
    *,
    doc_path: str,
    before: str,
    after: str,
    at: datetime | None = None,
) -> Edit:
    """Record an edit to an AI-generated note in the database."""
    metrics = compare_edit(before, after)
    before_hash = hashlib.sha256(before.encode("utf-8")).hexdigest()
    after_hash = hashlib.sha256(after.encode("utf-8")).hexdigest()

    kwargs: dict[str, object] = {}
    if at is not None:
        kwargs["at"] = at

    edit_row = Edit(
        doc_path=doc_path,
        before_hash=before_hash,
        after_hash=after_hash,
        length_change=metrics.length_change,
        sections_removed=metrics.sections_removed,
        words_replaced=metrics.words_replaced,
        **kwargs,
    )
    session.add(edit_row)
    await session.flush()
    return edit_row


async def record_vault_edits(
    session: AsyncSession,
    vault_dir: Path,
    snapshot_dir: Path,
    now: datetime | None = None,
    *,
    skip: Sequence[str] = (),
) -> int:
    """Scan generated vault notes safely and record owner edits against their snapshots.

    - Reads only regular `.md` files with `generated: true` frontmatter (never follows symlinks).
    - Baselines a snapshot on first sight without recording an edit.
    - Records an `edits` row only when the note hash differs from the snapshot AND from the
      most recently recorded `after_hash` for that `doc_path`.
    """
    ts = now or datetime.now(UTC)
    recorded = 0
    for rel_path, content in _iter_vault_markdown(vault_dir, skip=skip):
        fm, _ = parse_front_matter(content)
        if fm.get("generated") is not True:
            continue

        snap = load_snapshot(rel_path, base_dir=snapshot_dir)
        if snap is None:
            try:
                save_snapshot(rel_path, content, is_generated=True, base_dir=snapshot_dir)
            except SnapshotSecurityError, OSError:
                logger.warning("skipping unsafe snapshot baseline for %s", rel_path)
            continue

        snap_hash = hashlib.sha256(snap.encode("utf-8")).hexdigest()
        after_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if after_hash == snap_hash:
            continue

        last_after = (
            await session.execute(
                select(Edit.after_hash)
                .where(Edit.doc_path == rel_path)
                .order_by(Edit.at.desc(), Edit.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if last_after == after_hash:
            continue

        await record_edit(session, doc_path=rel_path, before=snap, after=content, at=ts)
        recorded += 1

    return recorded
