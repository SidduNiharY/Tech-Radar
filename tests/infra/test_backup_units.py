import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_backup_timer_is_persistent() -> None:
    timer = (REPO_ROOT / "infra/backup/techradar-backup.timer").read_text()
    assert "OnCalendar=*-*-* 02:30:00" in timer and "Persistent=true" in timer
    assert "WantedBy=timers.target" in timer


def test_backup_service_unit() -> None:
    service = (REPO_ROOT / "infra/backup/techradar-backup.service").read_text()
    assert "Type=oneshot" in service
    assert "backup.sh" in service


def test_backup_scripts_have_strict_mode() -> None:
    scripts = [
        REPO_ROOT / "infra/backup/backup.sh",
        REPO_ROOT / "infra/backup/restore_test.sh",
    ]
    for script in scripts:
        assert script.exists(), f"Script {script} does not exist"
        content = script.read_text()
        assert content.startswith("#!/bin/bash"), f"{script.name} must start with #!/bin/bash"
        assert "set -euo pipefail" in content, f"{script.name} must contain 'set -euo pipefail'"

        res = subprocess.run(  # noqa: S603
            ["bash", "-n", str(script)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"bash -n failed on {script.name}: {res.stderr}"


def test_host_backup_scripts_default_to_the_repo_data_folder():
    # Both scripts run on the host from the repo (the backup unit sets
    # BACKUP_DIR=<repo>/data/backup). make gate-1 runs restore_test.sh with
    # no BACKUP_DIR, and /data/backup does not exist on the host.
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for name in ["backup.sh", "restore_test.sh"]:
        text = (root / "infra/backup" / name).read_text()
        assert 'BACKUP_DIR="${BACKUP_DIR:-data/backup}"' in text, name


def test_backup_includes_library_without_media() -> None:
    # SEC-43: books and notes are backed up; re-creatable media (audio, video) is not.
    script = (REPO_ROOT / "infra/backup/backup.sh").read_text()
    restic_lines = [
        ln for ln in script.splitlines() if ln.strip().startswith("restic") and " backup " in ln
    ]
    assert len(restic_lines) == 1
    assert '"$LIBRARY_DIR"' in restic_lines[0]
    assert 'LIBRARY_DIR="${LIBRARY_DIR:-data/library}"' in script
    assert "--exclude-file infra/backup/restic-excludes.txt" in restic_lines[0]

    excludes = (REPO_ROOT / "infra/backup/restic-excludes.txt").read_text().splitlines()
    assert "data/library/media" in excludes or "data/library/media/" in excludes
    # Honeytoken decoys stay excluded.
    assert "aws_root_key.txt" in excludes and ".env.production" in excludes


def _run_backup(tmp_path: Path, docker_script: str) -> subprocess.CompletedProcess[str]:
    import os

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    docker = fake_bin / "docker"
    docker.write_text(f"#!/bin/bash\n{docker_script}\n")
    docker.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "BACKUP_DIR": str(tmp_path / "backup"),
        "VAULT_DIR": str(tmp_path / "vault"),
        "LIBRARY_DIR": str(tmp_path / "library"),
        "STATUS_DIR": str(tmp_path / "status"),
        "SECRETS_DIR": str(tmp_path / "secrets"),
        "RESTIC_REPOSITORY": str(tmp_path / "no-restic"),
    }
    return subprocess.run(  # noqa: S603
        ["bash", str(REPO_ROOT / "infra/backup/backup.sh")],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_backup_creates_0600_dump_and_valid_status_json(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from techradar.ops.health import check_health, read_backup_status

    res = _run_backup(tmp_path, 'printf "PGDMP-test-payload"')
    assert res.returncode == 0, res.stderr

    pg_dir = tmp_path / "backup" / "pg"
    dumps = list(pg_dir.glob("techradar-*.dump"))
    assert len(dumps) == 1
    assert dumps[0].read_bytes() == b"PGDMP-test-payload"
    assert (dumps[0].stat().st_mode & 0o777) == 0o600
    assert list(pg_dir.glob("*.tmp*")) == []

    status_path = tmp_path / "status" / "backup.json"
    assert (status_path.stat().st_mode & 0o777) == 0o600
    status = read_backup_status(status_path)
    assert status is not None and status["ok"] is True
    report = check_health(
        disk_free_pct=50.0,
        last_fetch_ok=datetime.now(UTC),
        enabled_sources=1,
        backup_status=status,
        ollama_ok=True,
        now=datetime.now(UTC),
    )
    assert report.problems == []


def test_backup_rejects_empty_or_failed_dump_and_records_failure(tmp_path: Path) -> None:
    from techradar.ops.health import read_backup_status

    # Empty 0-byte dump must fail and leave no dump or temp file behind.
    res_empty = _run_backup(tmp_path, "exit 0")
    assert res_empty.returncode != 0
    pg_dir = tmp_path / "backup" / "pg"
    assert list(pg_dir.iterdir()) == []
    status = read_backup_status(tmp_path / "status" / "backup.json")
    assert status is not None and status["ok"] is False

    # Failed pg_dump writing partial garbage must fail and clean up temp file.
    res_fail = _run_backup(tmp_path, 'printf "partial"; exit 2')
    assert res_fail.returncode != 0
    assert list(pg_dir.iterdir()) == []
    status2 = read_backup_status(tmp_path / "status" / "backup.json")
    assert status2 is not None and status2["ok"] is False
