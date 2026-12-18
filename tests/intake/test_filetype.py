from pathlib import Path

import pytest
import yaml

from techradar.intake.filetype import (
    check_size,
    check_source,
    check_type,
    detect_mime,
)
from techradar.schemas.pipeline import ParseJob

FIX_DIR = Path(__file__).parent / "fixtures"
LIMITS = yaml.safe_load(Path("infra/intake/limits.yaml").read_text())


def make_job(
    kind: str = "page",
    url: str = "https://pib.gov.in/article",
    origin: str = "fetch",
) -> ParseJob:
    return ParseJob(
        job_id="a" * 32,
        kind=kind,
        raw_name="b" * 64 + (f".{kind}" if kind in ("pdf", "md") else ".html"),
        url=url,
        source_id=1,
        raw_item_id=None,
        origin=origin,
    )


@pytest.mark.parametrize("name", ["renamed_exe.pdf", "polyglot.pdf"])
def test_renamed_or_polyglot_rejected(name: str):
    data = (FIX_DIR / name).read_bytes()
    step = check_type(make_job("pdf"), detect_mime(data[:8192]), data[:1024])
    assert step.outcome == "reject"


def test_oversized_rejected():
    step = check_size(make_job("page"), 5_000_001, LIMITS)
    assert step.outcome == "reject"


def test_not_allowlisted_source_rejected():
    step = check_source(
        make_job("page", url="https://evil.example/a"),
        frozenset({"pib.gov.in"}),
    )
    assert step.outcome == "reject"


def test_allowlisted_source_ok():
    step = check_source(
        make_job("page", url="https://pib.gov.in/a"),
        frozenset({"pib.gov.in"}),
    )
    assert step.outcome == "ok"


def test_telegram_origin_source_id_zero():
    job = make_job("page", origin="telegram")
    job.source_id = 0
    assert check_source(job, frozenset()).outcome == "ok"

    job.source_id = 42
    assert check_source(job, frozenset()).outcome == "reject"


def test_detect_mime_deterministic_guards_and_libmagic_aliases(monkeypatch):
    import sys
    import types

    calls: list[bytes] = []

    def fake_from_buffer(buf: bytes, *, mime: bool = False) -> str:
        assert mime is True
        calls.append(buf)
        if buf.startswith(b"#EXTM3U"):
            return "audio/x-mpegurl"
        if b"ftypM4A " in buf:
            return "audio/x-m4a"
        if buf.startswith(b"RIFF") and buf[8:12] == b"WAVE":
            return "audio/x-wav"
        if buf.startswith(b"OggS"):
            return "application/ogg"
        if buf.startswith(b"ID3"):
            return "application/octet-stream"
        return "application/octet-stream"

    fake_magic = types.ModuleType("magic")
    fake_magic.from_buffer = fake_from_buffer  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "magic", fake_magic)

    # Playlists and executable/ZIP headers never reach libmagic.
    assert detect_mime(b"#EXTM3U\n#EXTINF:10,\nfile:///etc/passwd\n") == (
        "application/vnd.apple.mpegurl"
    )
    assert detect_mime(b"ffconcat version 1.0\nfile '/etc/passwd'\n") == "text/x-ffconcat"
    assert detect_mime(b"PK\x03\x04truncated") == "application/zip"
    assert detect_mime(b"MZ\x90\x00exe") == "application/x-dosexec"
    assert calls == []

    # libmagic aliases normalize to canonical MIME types.
    assert detect_mime(b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00M4A mp42isom") == "audio/mp4"
    assert detect_mime(b"RIFF\x24\x00\x00\x00WAVEfmt ") == "audio/wav"
    assert detect_mime(b"OggS\x00\x02" + b"\x00" * 20) == "audio/ogg"
    # Minimal ID3 header falls through octet-stream to _media_mime; unknown binary stays binary.
    assert detect_mime(b"ID3\x04\x00\x00\x00\x00\x00\x00") == "audio/mpeg"
    assert detect_mime(b"\x00\x01\x02\x03\x04\x05binary") == "application/octet-stream"
