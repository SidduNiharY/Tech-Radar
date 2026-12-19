"""queue_job in phase2.sh must deliver the piped attack payload intact.

Caught live on the TUF: queue_job ran its Python as a `python3 -` heredoc,
which replaced fd 0, so every queued raw file was the empty payload.
"""

import json
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PHASE2 = REPO_ROOT / "security/simulate/phase2.sh"


def _queue_job_fn() -> str:
    sh = PHASE2.read_text()
    match = re.search(r"^queue_job\(\)\s*\{.*?\n\}\n", sh, re.DOTALL | re.MULTILINE)
    assert match, "queue_job not found"
    return match.group(0)


def _run_queue_job(tmp_path: Path, payload: bytes) -> subprocess.CompletedProcess:
    raw = tmp_path / "raw"
    jobs = tmp_path / "jobs"
    raw.mkdir()
    jobs.mkdir()
    script = (
        f"set -euo pipefail\n{_queue_job_fn()}\n"
        f'RAW_DIR="{raw}"\nJOBS_DIR="{jobs}"\n'
        'queue_job "pdf" "pdf" "https://pib.gov.in/x.pdf"\n'
    )
    return subprocess.run(  # noqa: S603
        ["bash", "-c", script],  # noqa: S607
        input=payload,
        capture_output=True,
        check=False,
    )


def test_queue_job_never_reads_stdin_from_a_heredoc_script():
    fn = _queue_job_fn()
    code = "\n".join(line for line in fn.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"python3\s+-\s", code), "python3 - shadows the piped payload"
    assert "<<" not in code, "a heredoc in queue_job replaces stdin"
    assert "python3 -c" in code
    assert 'assert data, "empty payload"' in code


def test_queue_job_writes_the_piped_bytes(tmp_path):
    payload = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff\x00\x00"
    r = _run_queue_job(tmp_path, payload)
    assert r.returncode == 0, r.stderr.decode()
    job_id, raw_name = r.stdout.decode().strip().split(":")
    assert (tmp_path / "raw" / raw_name).read_bytes() == payload
    job = json.loads((tmp_path / "jobs" / f"{job_id}.job.json").read_text())
    assert job["raw_name"] == raw_name
    assert job["kind"] == "pdf"


def test_queue_job_fails_closed_on_empty_payload(tmp_path):
    r = _run_queue_job(tmp_path, b"")
    assert r.returncode != 0
    assert b"empty payload" in r.stderr
    assert not any((tmp_path / "raw").iterdir())
    assert not any((tmp_path / "jobs").iterdir())
