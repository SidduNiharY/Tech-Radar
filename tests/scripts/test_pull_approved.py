"""`make pull-approved` (scripts/pull_approved.py, Phase 10 Task 2). SEC-23, D10, D29.

No docker runs here: the queue and the command runner are fakes that record what they get.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from scripts.pull_approved import pull_approved
from techradar.models.approved import APPROVED_PATH


class Queue:
    def __init__(self, pending: list[tuple[int, str]]) -> None:
        self.pending = pending
        self.marked: list[tuple[int, str, str]] = []

    def list(self) -> list[tuple[int, str]]:
        return list(self.pending)

    def mark(self, request_id: int, status: str, note: str) -> None:
        self.marked.append((request_id, status, note))


class Runner:
    def __init__(self, fail_on: str | None = None) -> None:
        self.calls: list[list[str]] = []
        self.fail_on = fail_on

    def __call__(self, cmd: Sequence[str]) -> int:
        self.calls.append(list(cmd))
        return 1 if self.fail_on and any(self.fail_on in c for c in cmd) else 0


def _run(queue: Queue, runner: Runner, answers: list[str], *, dry_run: bool = False):
    out: list[str] = []
    it = iter(answers)
    code = pull_approved(
        queue,
        runner,
        ask=lambda _prompt: next(it),
        out=out.append,
        approved_path=APPROVED_PATH,
        dry_run=dry_run,
    )
    return code, out


def test_pull_script_dry_run(tmp_path: Path) -> None:
    queue, runner = Queue([(1, "qwen3.5:9b"), (2, "gemma4:e4b-it-qat")]), Runner()
    code, out = _run(queue, runner, [], dry_run=True)
    assert code == 0
    assert any("qwen3.5:9b" in line for line in out)
    assert any("gemma4:e4b-it-qat" in line for line in out)
    assert runner.calls == [] and queue.marked == []


def test_only_yes_pulls_and_marks() -> None:
    queue, runner = Queue([(1, "qwen3.5:9b"), (2, "gemma4:e4b-it-qat")]), Runner()
    code, _ = _run(queue, runner, ["y", "n"])
    assert code == 0
    pulls = [c for c in runner.calls if "ollama-pull" in c]
    assert pulls == [
        ["docker", "compose", "--profile", "pull", "run", "--rm", "-e", "MODEL=qwen3.5:9b",
         "ollama-pull"]
    ]  # fmt: skip
    assert queue.marked == [(1, "pulled", "")]
    # Ollama is stopped before the pull and started again after it.
    assert runner.calls[0] == ["docker", "compose", "stop", "ollama"]
    assert runner.calls[-1] == ["docker", "compose", "start", "ollama"]


def test_anything_but_y_is_no() -> None:
    for answer in ("", "n", "yes please", "Y es", "\x1b[A"):
        queue, runner = Queue([(1, "qwen3.5:9b")]), Runner()
        _run(queue, runner, [answer])
        assert runner.calls == [] and queue.marked == [], repr(answer)


def test_unapproved_or_bad_tags_are_rejected_never_pulled() -> None:
    """A tampered queue row cannot make the host pull anything off the list."""
    bad = [
        (1, "evil/model:latest"),
        (2, "qwen3.5:9b; rm -rf /"),
        (3, "$(reboot)"),
        (4, "QWEN3.5:9B"),
        (5, "-e MODEL=x"),
    ]
    queue, runner = Queue(bad), Runner()
    code, _ = _run(queue, runner, ["y"] * 10)
    assert code == 0
    assert runner.calls == []
    assert [(i, s) for i, s, _ in queue.marked] == [(i, "rejected") for i, _ in bad]


def test_failed_pull_stays_pending_and_ollama_restarts() -> None:
    queue, runner = Queue([(1, "qwen3.5:9b")]), Runner(fail_on="MODEL=qwen3.5:9b")
    code, _ = _run(queue, runner, ["y"])
    assert code == 1
    assert queue.marked == []
    assert runner.calls[-1] == ["docker", "compose", "start", "ollama"]


def test_nothing_pending() -> None:
    queue, runner = Queue([]), Runner()
    code, out = _run(queue, runner, [])
    assert code == 0 and runner.calls == [] and any("Nothing" in line for line in out)
