from __future__ import annotations

import socket
import struct
import tempfile
import threading
from datetime import date, timedelta
from pathlib import Path

import pytest

from techradar.intake.av import AvResult, ClamdScanner, IntakeWait, check_av

TODAY = date(2026, 11, 8)


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return bytes(buf)


def _recv_until_nul(conn: socket.socket, limit: int = 64) -> bytes:
    buf = bytearray()
    while len(buf) < limit:
        b = conn.recv(1)
        if not b:
            break
        buf.extend(b)
        if b == b"\0":
            break
    return bytes(buf)


class _MockClamdServer:
    """Mock clamd Unix socket server that closes the socket after every command.

    Matches real clamd behavior without zIDSESSION: one command per connection.
    """

    def __init__(
        self,
        sock_path: Path,
        *,
        version_reply: bytes = b"ClamAV 1.4.6/28177/Fri Dec 18 09:20:00 2026\0",
        scan_reply: bytes = b"stream: OK\0",
    ) -> None:
        self.sock_path = sock_path
        self.version_reply = version_reply
        self.scan_reply = scan_reply
        self.connections = 0
        self.commands: list[bytes] = []
        self.received_payload = bytearray()
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(sock_path))
        self._sock.listen(5)
        self._sock.settimeout(0.05)
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> _MockClamdServer:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._sock.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            self.connections += 1
            with conn:
                conn.settimeout(2.0)
                cmd = _recv_until_nul(conn)
                self.commands.append(cmd)
                if cmd == b"zVERSION\0":
                    if self.version_reply:
                        conn.sendall(self.version_reply)
                    # Real clamd closes the socket immediately after zVERSION\0.
                    continue
                if cmd == b"zINSTREAM\0":
                    while True:
                        hdr = _recv_exact(conn, 4)
                        if len(hdr) < 4:
                            break
                        (size,) = struct.unpack("!I", hdr)
                        if size == 0:
                            break
                        self.received_payload.extend(_recv_exact(conn, size))
                    if self.scan_reply:
                        conn.sendall(self.scan_reply)
                    continue
                conn.sendall(b"UNKNOWN COMMAND\0")


def test_av_infected_fetched_rejected_my_file_quarantined():
    bad = AvResult(status="infected", signature="Eicar-Signature", db_date=TODAY)
    assert check_av(bad, "fetch", TODAY).outcome == "reject"
    assert check_av(bad, "telegram", TODAY).outcome == "quarantine"


def test_av_down_or_stale_waits():
    with pytest.raises(IntakeWait):
        check_av(AvResult(status="error", signature=None, db_date=None), "fetch", TODAY)

    with pytest.raises(IntakeWait):
        check_av(
            AvResult(status="clean", signature=None, db_date=TODAY - timedelta(days=4)),
            "fetch",
            TODAY,
        )


def test_av_clean_passes():
    clean = AvResult(status="clean", signature=None, db_date=TODAY)
    assert check_av(clean, "fetch", TODAY).outcome == "ok"


def test_clamd_scanner_handles_close_after_version_clean(tmp_path: Path):
    payload = b"hello clamav " * 6000  # > 64 KiB to exercise multi-chunk zINSTREAM
    sample = tmp_path / "sample.txt"
    sample.write_bytes(payload)

    with tempfile.TemporaryDirectory(prefix="tr-av-") as sock_dir:
        sock_path = Path(sock_dir) / "clamd.sock"
        with _MockClamdServer(sock_path) as server:
            res = ClamdScanner(socket_path=sock_path, timeout_s=5.0).scan(sample)

    assert res == AvResult(status="clean", signature=None, db_date=date(2026, 12, 18))
    assert server.connections == 2
    assert server.commands == [b"zVERSION\0", b"zINSTREAM\0"]
    assert bytes(server.received_payload) == payload


def test_clamd_scanner_handles_close_after_version_infected(tmp_path: Path):
    sample = tmp_path / "eicar.txt"
    sample.write_bytes(b"eicar-test-payload")

    with tempfile.TemporaryDirectory(prefix="tr-av-") as sock_dir:
        sock_path = Path(sock_dir) / "clamd.sock"
        with _MockClamdServer(
            sock_path, scan_reply=b"stream: Win.Test.EICAR_HDB-1 FOUND\0"
        ) as server:
            res = ClamdScanner(socket_path=sock_path, timeout_s=5.0).scan(sample)

    assert res == AvResult(
        status="infected",
        signature="Win.Test.EICAR_HDB-1",
        db_date=date(2026, 12, 18),
    )
    assert server.connections == 2


def test_clamd_scanner_parses_single_digit_day_and_fails_closed_when_stale(tmp_path: Path):
    sample = tmp_path / "clean.txt"
    sample.write_bytes(b"ok")

    with tempfile.TemporaryDirectory(prefix="tr-av-") as sock_dir:
        sock_path = Path(sock_dir) / "clamd.sock"
        with _MockClamdServer(
            sock_path, version_reply=b"ClamAV 1.4.6/25000/Mon Jan  5 08:00:00 2020\0"
        ):
            res = ClamdScanner(socket_path=sock_path, timeout_s=5.0).scan(sample)

    assert res == AvResult(status="clean", signature=None, db_date=date(2020, 1, 5))
    with pytest.raises(IntakeWait):
        check_av(res, "fetch", TODAY)


def test_clamd_scanner_returns_error_on_missing_socket_or_protocol_error(tmp_path: Path):
    sample = tmp_path / "sample.txt"
    sample.write_bytes(b"data")

    missing = ClamdScanner(socket_path=tmp_path / "missing.sock", timeout_s=2.0).scan(sample)
    assert missing == AvResult(status="error")

    with tempfile.TemporaryDirectory(prefix="tr-av-") as sock_dir:
        sock_path = Path(sock_dir) / "clamd.sock"
        with _MockClamdServer(
            sock_path, scan_reply=b"stream: INSTREAM size limit exceeded. ERROR\0"
        ):
            err = ClamdScanner(socket_path=sock_path, timeout_s=5.0).scan(sample)
    assert err == AvResult(status="error")

    with tempfile.TemporaryDirectory(prefix="tr-av-") as sock_dir:
        sock_path = Path(sock_dir) / "clamd.sock"
        with _MockClamdServer(sock_path, version_reply=b""):
            empty_ver = ClamdScanner(socket_path=sock_path, timeout_s=5.0).scan(sample)
    assert empty_ver == AvResult(status="error")
