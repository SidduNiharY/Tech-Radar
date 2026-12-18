"""Secure library file uploads (SEC-57, Decision D48)."""

from __future__ import annotations

import contextlib
import errno
import os
import secrets
import stat
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

# Max upload size: 300MB per Decision D37 & D48
MAX_UPLOAD_SIZE_BYTES: int = 300 * 1024 * 1024
UPLOAD_DIR_MAX_BYTES: int = 5_000_000_000
UPLOADS_PER_HOUR: int = 20
MAX_FILENAME_HEADER_BYTES: int = 255
MAX_STEM_CHARS: int = 120
MAX_COLLISION_ATTEMPTS: int = 100

# Allowed file extensions per SEC-57 & Decision D48
ALLOWED_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".docx", ".epub", ".mp4", ".mp3", ".txt"})


class SecurityError(ValueError):
    """Raised when an upload security constraint is violated."""


class UnsupportedUploadError(ValueError):
    """Raised when an uploaded file has a disallowed extension."""


class UploadTooLargeError(ValueError):
    """Raised when an uploaded payload exceeds the configured byte cap."""


class UploadStorageFullError(OSError):
    """Raised when saving an upload would exceed the uploads directory quota."""


@dataclass(frozen=True)
class UploadLimits:
    """Per-upload size cap, total directory quota, and hourly rate limit."""

    max_bytes: int = MAX_UPLOAD_SIZE_BYTES
    max_dir_bytes: int = UPLOAD_DIR_MAX_BYTES
    max_per_hour: int = UPLOADS_PER_HOUR


def sanitize_upload_filename(raw_filename: str) -> str:
    """Sanitize upload filename to prevent path traversal and enforce safe extensions.

    SEC-57 & Decision D48:
    - Strips path traversal attempts (e.g. `../../etc/passwd.pdf` -> `etc_passwd.pdf`).
    - Rejects null bytes and non-printable characters.
    - Enforces safe extensions (.pdf, .docx, .epub, .mp4, .mp3, .txt).
    """
    if not raw_filename or not raw_filename.strip():
        raise ValueError("Filename cannot be empty")

    if "\x00" in raw_filename:
        raise SecurityError("Null bytes are not allowed in filename")

    if not raw_filename.isprintable():
        raise SecurityError("Non-printable characters are not allowed in filename")

    # Normalize backslashes to forward slashes for cross-platform safety
    normalized = raw_filename.replace("\\", "/")

    # Split into parts and strip traversal tokens (. and ..)
    clean_parts: list[str] = []
    for part in normalized.split("/"):
        p = part.strip()
        if not p or all(c == "." for c in p):
            continue
        p = p.lstrip(".")
        if p:
            clean_parts.append(p)

    if not clean_parts:
        raise SecurityError(f"Invalid filename or path traversal attempt: {raw_filename!r}")

    sanitized = "_".join(clean_parts)
    ext = Path(sanitized).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise UnsupportedUploadError(
            f"Disallowed file extension {ext!r}. Allowed extensions: {sorted(ALLOWED_EXTENSIONS)}"
        )

    # Stem must not be empty (e.g. filename wasn't just '.pdf')
    stem = Path(sanitized).stem.strip()
    if not stem:
        raise ValueError("Filename stem cannot be empty")

    if len(stem) > MAX_STEM_CHARS:
        stem = stem[:MAX_STEM_CHARS].rstrip()
        if not stem:
            raise ValueError("Filename stem cannot be empty")
        sanitized = f"{stem}{ext}"

    return sanitized


def decode_upload_filename(header_value: str | None) -> str:
    """Decode and validate an `X-TR-Filename` header (percent-encoded UTF-8, <= 255 bytes)."""
    if not header_value or not header_value.strip():
        raise ValueError("Filename header is required")
    if len(header_value.encode("utf-8")) > MAX_FILENAME_HEADER_BYTES:
        raise ValueError("Filename header exceeds 255 bytes")
    if "\x00" in header_value or not header_value.isprintable():
        raise SecurityError("Filename header contains disallowed characters")
    decoded = unquote(header_value)
    return sanitize_upload_filename(decoded)


def _dir_size_bytes(directory: Path) -> int:
    """Sum regular file sizes in `directory` without following symlinks."""
    total = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                total += st.st_size
    return total


def _open_upload_dir(upload_dir: Path) -> tuple[Path, int]:
    """Validate `upload_dir` is not a symlink, ensure it exists, and open an O_NOFOLLOW dir_fd."""
    if upload_dir.is_symlink():
        raise SecurityError(f"Upload directory cannot be a symlink: {upload_dir}")
    resolved_dir = upload_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    if upload_dir.is_symlink():
        raise SecurityError(f"Upload directory cannot be a symlink: {upload_dir}")
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    dfd = os.open(resolved_dir, dir_flags)
    return resolved_dir, dfd


def _check_direct_child(resolved_dir: Path, name: str) -> Path:
    dest_path = resolved_dir / name
    try:
        dest_path.relative_to(resolved_dir)
    except ValueError as err:
        raise SecurityError(
            f"Path traversal detected: {dest_path} is outside {resolved_dir}"
        ) from err
    if dest_path == resolved_dir or dest_path.parent != resolved_dir:
        raise SecurityError("Destination path must be a direct child of the upload directory")
    return dest_path


async def save_library_upload_stream(
    raw_filename: str,
    chunks: AsyncIterator[bytes],
    upload_dir: Path,
    *,
    max_bytes: int = MAX_UPLOAD_SIZE_BYTES,
    max_dir_bytes: int = UPLOAD_DIR_MAX_BYTES,
) -> tuple[Path, int]:
    """Stream raw upload bytes safely into `upload_dir` with mode 0o600 (SEC-57, D48).

    Writes to a private temp file via `dir_fd` (`O_CREAT | O_EXCL | O_NOFOLLOW`), enforces size
    and directory quotas while streaming, atomically links to a unique sanitized filename (adding
    ` (2)`, ` (3)` on regular-file collisions while refusing symlinks), and always removes the
    temp file on any error.
    """
    sanitized_name = sanitize_upload_filename(raw_filename)
    resolved_dir, dfd = _open_upload_dir(upload_dir)
    tmp_name = f".upload-{secrets.token_hex(16)}.tmp"
    tmp_created = False
    try:
        existing_bytes = _dir_size_bytes(resolved_dir)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(tmp_name, flags, 0o600, dir_fd=dfd)
        tmp_created = True
        total = 0
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            async for chunk in chunks:
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise UploadTooLargeError("Upload exceeds maximum size limit")
                if existing_bytes + total > max_dir_bytes:
                    raise UploadStorageFullError("Upload folder full")
                handle.write(chunk)

        if total == 0:
            raise ValueError("Upload payload cannot be empty")

        base_path = Path(sanitized_name)
        stem, ext = base_path.stem, base_path.suffix
        for attempt in range(1, MAX_COLLISION_ATTEMPTS + 1):
            candidate = sanitized_name if attempt == 1 else f"{stem} ({attempt}){ext}"
            dest_path = _check_direct_child(resolved_dir, candidate)
            try:
                os.link(tmp_name, candidate, src_dir_fd=dfd, dst_dir_fd=dfd)
                return dest_path, total
            except FileExistsError as err:
                with contextlib.suppress(OSError):
                    st = os.stat(candidate, dir_fd=dfd, follow_symlinks=False)
                    if stat.S_ISLNK(st.st_mode):
                        raise SecurityError(
                            f"Refusing to write through symlink: {dest_path}"
                        ) from err
                continue
            except OSError as err:
                if err.errno == errno.ELOOP:
                    raise SecurityError(f"Refusing to follow symlink: {dest_path}") from err
                raise
        raise FileExistsError("Too many uploads with the same filename")
    finally:
        if tmp_created:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name, dir_fd=dfd)
        os.close(dfd)


def save_library_upload(raw_filename: str, data: bytes, upload_dir: Path) -> Path:
    """Save raw upload bytes securely into upload_dir with permissions 0o600.

    Enforces:
    - Max size <= 300MB
    - Sanitized filename
    - Destination strictly inside upload_dir
    - Mode 0o600
    """
    if len(data) > MAX_UPLOAD_SIZE_BYTES:
        raise ValueError(
            f"Upload payload size ({len(data)} bytes) exceeds 300MB limit "
            f"({MAX_UPLOAD_SIZE_BYTES} bytes)"
        )

    if upload_dir.is_symlink():
        raise SecurityError(f"Upload directory cannot be a symlink: {upload_dir}")

    sanitized_name = sanitize_upload_filename(raw_filename)
    resolved_dir = upload_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)

    dest_path = resolved_dir / sanitized_name

    # Enforce destination stays strictly inside resolved_dir (no path separators or traversal)
    try:
        dest_path.relative_to(resolved_dir)
    except ValueError as err:
        raise SecurityError(
            f"Path traversal detected: {dest_path} is outside {resolved_dir}"
        ) from err

    if dest_path == resolved_dir or dest_path.parent != resolved_dir:
        raise SecurityError("Destination path must be a direct child of the upload directory")

    # Write file exclusively without following symlinks, enforcing exact 0o600 mode on the fd
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    dfd = os.open(resolved_dir, dir_flags)
    try:
        try:
            fd = os.open(sanitized_name, flags, 0o600, dir_fd=dfd)
        except FileExistsError as err:
            with contextlib.suppress(OSError):
                if stat.S_ISLNK(os.stat(sanitized_name, dir_fd=dfd, follow_symlinks=False).st_mode):
                    raise SecurityError(f"Refusing to write through symlink: {dest_path}") from err
            raise
        except OSError as err:
            if err.errno == errno.ELOOP:
                raise SecurityError(f"Refusing to follow symlink: {dest_path}") from err
            raise
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
    finally:
        os.close(dfd)

    return dest_path
