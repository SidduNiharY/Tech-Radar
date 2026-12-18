"""`make security` and the gates must run what the overview's gate table says.

Before, `make security` ran only the three check_* scripts and two test
files, gate-1 skipped the db, egress, restore, host and attack checks, and
gates 3, 4 and 5 did not include the earlier gates.
"""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def dry_run(target: str) -> str:
    r = subprocess.run(["make", "-n", target], cwd=ROOT, capture_output=True, text=True, check=True)
    return r.stdout


@pytest.mark.parametrize(
    "needle",
    [
        "--from semgrep==1.184.0",
        "semgrep --test security/semgrep",
        "semgrep scan --error --config security/semgrep/rules.yaml",
        "gitleaks",
        "osv-scanner",
        "trivy config",
        "hadolint",
        "shellcheck",
        "check_deps.py",
        "check_mcp.py",
        "check_skills.py",
        "test_compose_policy.py",
    ],
)
def test_security_runs_every_scanner(needle: str):
    assert needle in dry_run("security")


@pytest.mark.parametrize(
    "needle",
    [
        "ruff check",
        "-m db",
        "-m egress",
        "tests/hostsec",
        "restore_test.sh",
        "check_host.sh",
        "security/simulate/phase1.sh",
        "trivy image",
    ],
)
def test_gate1_runs_the_plan_checks(needle: str):
    assert needle in dry_run("gate-1")


@pytest.mark.parametrize(
    ("gate", "earlier_marker"),
    [
        ("gate-3", "tests/library"),
        ("gate-4", "tests/briefing"),
        ("gate-5", "tests/api"),
        ("gate-6", "tests/planner"),
        ("gate-7", "tests/voice"),
        ("gate-8", "tests/world"),
        ("gate-9", "tests/exams"),
        ("gate-10", "tests/group"),
        ("gate-11", "tests/models"),
        ("gate-12", "tests/feedback"),
    ],
)
def test_later_gates_include_the_earlier_ones(gate: str, earlier_marker: str):
    assert earlier_marker in dry_run(gate)


@pytest.mark.parametrize(
    ("gate", "required_markers"),
    [
        (
            "gate-3",
            [
                "tests/briefing",
                "tests/practice",
                "tests/exams/test_watcher.py",
                "tests/bot",
                "WAITING:",
                "Sign docs/security/gates.md only when every WAITING item above has passed.",
            ],
        ),
        (
            "gate-4",
            [
                "tests/api",
                "tests/test_tickets.py",
                "Playwright",
                "OWASP ZAP",
                "axe",
                "WAITING:",
            ],
        ),
        (
            "gate-5",
            [
                "tests/planner",
                "tests/ops",
                "tests/e2e/test_catch_up.py",
                "30-hour catch-up",
                "WAITING:",
            ],
        ),
        (
            "gate-6",
            [
                "tests/voice",
                "tests/english",
                "check_model_files.py",
                "WAITING:",
            ],
        ),
        (
            "gate-7",
            [
                "tests/world",
                "tests/night",
                "SearXNG",
                "WAITING:",
            ],
        ),
        (
            "gate-8",
            [
                "lint-imports",
                "tests/exams",
                "WAITING:",
            ],
        ),
        (
            "gate-9",
            [
                "tests/group",
                "tests/voice_live",
                "nmap -sU",
                "WAITING:",
            ],
        ),
        (
            "gate-10",
            [
                "tests/models",
                "tests/mcp",
                "tests/digest",
                "WAITING:",
            ],
        ),
        (
            "gate-11",
            [
                "tests/feedback",
                "tests/profile",
                "WAITING:",
            ],
        ),
        (
            "gate-12",
            [
                "lint-imports",
                "tests/jarvis",
                "68 security controls",
                "WAITING:",
            ],
        ),
    ],
)
def test_gates_3_to_12_run_phase_checks_and_honest_waiting(gate: str, required_markers: list[str]):
    out = dry_run(gate)
    for marker in required_markers:
        assert marker in out, f"{gate} missing '{marker}'"


@pytest.mark.parametrize(
    "mac_gate",
    [
        "gate-1-mac",
        "gate-2-mac",
        "gate-2b-mac",
        "gate-2c-mac",
        "gate-3-mac",
        "gate-4-mac",
        "gate-5-mac",
        "gate-6-mac",
        "gate-7-mac",
        "gate-8-mac",
        "gate-9-mac",
        "gate-10-mac",
        "gate-11-mac",
        "gate-12-mac",
    ],
)
def test_mac_gates_run_only_portable_checks(mac_gate: str):
    out = dry_run(mac_gate)
    assert "ruff check" in out
    server_only_commands = [
        "-m db",
        "-m egress",
        "sudo OWNER",
        "bash infra/backup/restore_test.sh",
        "bash security/simulate",
        "trivy image",
    ]
    for server_only in server_only_commands:
        assert server_only not in out, f"{mac_gate} leaked server-only command: {server_only}"


def test_makefile_has_no_mac_only_paths():
    assert "/opt/homebrew" not in (ROOT / "Makefile").read_text(encoding="utf-8")


def test_security_images_scans_all_six_repo_images():
    out = dry_run("security-images")
    for img in (
        "techradar-bot",
        "techradar-migrate",
        "techradar-postgres",
        "techradar-fetcher",
        "techradar-parser",
        "techradar-worker",
    ):
        assert img in out, img


def test_gate1_mac_runs_only_portable_checks():
    # gate-1-mac runs anywhere; it must not stand in for gate-1, which needs
    # the server (db, egress, images, host checks, simulated attacks).
    mac = dry_run("gate-1-mac")
    assert "ruff check" in mac and "semgrep" in mac
    # Commands, not file names: `security` shellchecks every script by name.
    server_only_commands = [
        "-m db",
        "-m egress",
        "sudo OWNER",
        "bash infra/backup/restore_test.sh",
        "bash security/simulate",
        "trivy image",
    ]
    for server_only in server_only_commands:
        assert server_only not in mac, server_only
