"""Tests verifying verification gates in Makefile."""

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MAKEFILE_PATH = REPO_ROOT / "Makefile"

DEFINED_GATES = [
    "gate-1",
    "gate-2",
    "gate-2b",
    "gate-2c",
    "gate-3",
    "gate-4",
    "gate-5",
    "gate-6",
    "gate-7",
    "gate-8",
    "gate-9",
    "gate-10",
    "gate-11",
    "gate-12",
]

GATE_CHAIN = list(zip(DEFINED_GATES[:-1], DEFINED_GATES[1:], strict=True))


def _phony_targets(content: str) -> set[str]:
    targets: set[str] = set()
    for line in content.splitlines():
        if line.startswith(".PHONY:"):
            targets.update(line.removeprefix(".PHONY:").split())
    return targets


def _target_prereqs(content: str, target: str) -> list[str]:
    pattern = re.compile(rf"^{re.escape(target)}:[ \t]*(.*)$", re.MULTILINE)
    match = pattern.search(content)
    assert match is not None, f"Makefile is missing target definition for '{target}:'"
    return match.group(1).split()


@pytest.mark.parametrize("gate", DEFINED_GATES)
def test_makefile_contains_gate_target(gate: str) -> None:
    content = MAKEFILE_PATH.read_text(encoding="utf-8")
    assert re.search(rf"^{re.escape(gate)}:", content, re.MULTILINE), (
        f"Makefile is missing target definition for '{gate}:'"
    )


@pytest.mark.parametrize("gate", DEFINED_GATES)
def test_makefile_declares_gate_phony(gate: str) -> None:
    content = MAKEFILE_PATH.read_text(encoding="utf-8")
    assert gate in _phony_targets(content), f"Makefile .PHONY is missing '{gate}'"


def test_makefile_contains_all_defined_gates() -> None:
    content = MAKEFILE_PATH.read_text(encoding="utf-8")
    for gate in DEFINED_GATES:
        assert gate in content, f"Makefile is missing '{gate}'"


@pytest.mark.parametrize(("prev_gate", "next_gate"), GATE_CHAIN)
def test_gates_form_strict_linear_chain(prev_gate: str, next_gate: str) -> None:
    content = MAKEFILE_PATH.read_text(encoding="utf-8")
    prereqs = _target_prereqs(content, next_gate)
    assert prev_gate in prereqs, f"{next_gate} must depend directly on {prev_gate}, got {prereqs}"


def test_makefile_test_paths_exist_on_disk() -> None:
    content = MAKEFILE_PATH.read_text(encoding="utf-8")
    test_paths = sorted(set(re.findall(r"(?<![\w/])tests/[\w./-]*\w", content)))
    missing = [p for p in test_paths if "*" not in p and not (REPO_ROOT / p).exists()]
    assert not missing, f"Makefile references missing test paths: {missing}"


@pytest.mark.parametrize("gate", DEFINED_GATES[3:])
def test_gate_dry_run_exits_zero(gate: str) -> None:
    result = subprocess.run(
        ["make", "-n", gate],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"make -n {gate} failed (exit code {result.returncode}):\n{result.stderr}"
    )
