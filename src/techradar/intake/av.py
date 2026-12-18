from __future__ import annotations

import re
import socket
from datetime import date
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel

from techradar.schemas.pipeline import IntakeStep, Origin

_MONTHS: dict[str, int] = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}
_CTIME_DATE_RE = re.compile(
    r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+"
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+"
    r"(\d{1,2})\s+\d{2}:\d{2}:\d{2}\s+(\d{4})$"
)


def _parse_version_date(version: str) -> date | None:
    """Parse signature DB date from clamd VERSION reply.

    Example: ``ClamAV 1.4.6/28177/Fri Dec 18 09:20:00 2026`` -> ``date(2026, 12, 18)``.
    Returns ``None`` if no valid date is present so ``check_av`` fails closed.
    """
    parts = version.split("/")
    if len(parts) < 3:
        return None
    match = _CTIME_DATE_RE.match(parts[2].strip())
    if not match:
        return None
    month_name, day_s, year_s = match.groups()
    try:
        return date(int(year_s), _MONTHS[month_name], int(day_s))
    except ValueError:
        return None


def _recv_response(sock: socket.socket, limit: int = 4096) -> str:
    """Read a single NUL- or EOF-terminated reply from clamd."""
    buf = bytearray()
    while len(buf) < limit:
        chunk = sock.recv(min(1024, limit - len(buf)))
        if not chunk:
            break
        nul = chunk.find(b"\0")
        if nul != -1:
            buf.extend(chunk[:nul])
            break
        buf.extend(chunk)
    return buf.decode("utf-8", errors="replace").strip(" \t\r\n\x00")


class AvResult(BaseModel):
    status: Literal["clean", "infected", "error"]
    signature: str | None = None
    db_date: date | None = None


class AvScanner(Protocol):
    def scan(self, path: Path) -> AvResult: ...


class IntakeWait(Exception):
    """Raised when antivirus scanner is down, unreachable, or signatures are outdated."""


class ClamdScanner:
    """Antivirus client communicating with clamd over Unix domain socket."""

    def __init__(
        self,
        socket_path: Path = Path("/run/clamav/clamd.sock"),
        timeout_s: float = 60.0,
    ) -> None:
        self.socket_path = socket_path
        self.timeout_s = timeout_s

    def _connect(self) -> socket.socket:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout_s)
        try:
            sock.connect(str(self.socket_path))
        except Exception:
            sock.close()
            raise
        return sock

    def scan(self, path: Path) -> AvResult:
        if not self.socket_path.exists():
            return AvResult(status="error")

        try:
            # Real clamd closes the connection after each single command unless
            # zIDSESSION is used, so query zVERSION and stream zINSTREAM on
            # separate Unix socket connections.
            with self._connect() as version_sock:
                version_sock.sendall(b"zVERSION\0")
                version = _recv_response(version_sock, limit=1024)
            if not version:
                return AvResult(status="error")
            db_date = _parse_version_date(version)

            with self._connect() as scan_sock:
                scan_sock.sendall(b"zINSTREAM\0")
                with path.open("rb") as f:
                    while chunk := f.read(65536):
                        length = len(chunk).to_bytes(4, byteorder="big")
                        scan_sock.sendall(length + chunk)
                scan_sock.sendall((0).to_bytes(4, byteorder="big"))
                resp = _recv_response(scan_sock, limit=4096)

            if resp.endswith(" FOUND"):
                payload = resp.partition(":")[2] if ":" in resp else resp
                sig = payload.removesuffix("FOUND").strip() or None
                return AvResult(status="infected", signature=sig, db_date=db_date)
            if resp.endswith(": OK") or resp == "OK":
                return AvResult(status="clean", db_date=db_date)
            return AvResult(status="error")
        except Exception:
            return AvResult(status="error")


def check_av(
    r: AvResult,
    origin: Origin,
    today: date,
    max_age_days: int = 3,
) -> IntakeStep:
    """Validate antivirus scan outcome, failing closed with IntakeWait if stale or errored."""
    if r.status == "error" or r.db_date is None or (today - r.db_date).days > max_age_days:
        raise IntakeWait("Antivirus scanner unavailable or signature database stale")

    if r.status == "infected":
        if origin in ("fetch", "pack"):
            return IntakeStep(
                name="antivirus",
                outcome="reject",
                detail=f"infected: {r.signature or 'unknown'}",
            )
        return IntakeStep(
            name="antivirus",
            outcome="quarantine",
            detail=f"infected: {r.signature or 'unknown'}",
        )

    return IntakeStep(name="antivirus", outcome="ok", detail="clean")
