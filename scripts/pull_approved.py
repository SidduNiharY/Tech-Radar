#!/usr/bin/env python3
"""`make pull-approved`: the owner pulls requested, approved models (Phase 10 Task 2).

SEC-23, D10, D29. Owner-run only, on the server, by hand. The app never pulls: the Models
screen only queues a request. This script:

1. reads the pending requests through the worker image
   (`docker compose run --rm --no-deps worker python -m techradar.models.pull_queue list`);
2. checks every tag again against `infra/models/approved.yaml` and the tag shape (a tampered
   queue row is marked `rejected` and never reaches docker);
3. asks y/N for each approved tag (the default is No);
4. stops Ollama, runs the `ollama-pull` service (profile `pull`) once per yes, starts Ollama
   again even when a pull fails, and marks each successful pull `pulled`.

Commands are argument lists, never a shell string. `--dry-run` only lists.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from techradar.models.approved import APPROVED_PATH, load_approved

TAG = re.compile(r"[a-z0-9][a-z0-9._-]*(:[a-z0-9._-]+)?")
QUEUE_CMD = ["docker", "compose", "run", "--rm", "--no-deps", "-T", "worker", "python", "-m",
             "techradar.models.pull_queue"]  # fmt: skip

Runner = Callable[[Sequence[str]], int]


class Queue(Protocol):
    def list(self) -> list[tuple[int, str]]: ...
    def mark(self, request_id: int, status: str, note: str) -> None: ...


class DockerQueue:
    """The request queue, read and closed through the worker image (it has the DB secret)."""

    def list(self) -> list[tuple[int, str]]:
        done = subprocess.run(  # noqa: S603 (fixed argument list)
            [*QUEUE_CMD, "list"], check=True, capture_output=True, text=True, timeout=300
        )
        lines = [line for line in done.stdout.splitlines() if line.startswith("[")]
        rows = json.loads(lines[-1]) if lines else []
        return [(int(i), str(t)) for i, t in rows]

    def mark(self, request_id: int, status: str, note: str) -> None:
        subprocess.run(  # noqa: S603 (fixed argument list)
            [*QUEUE_CMD, "mark", str(request_id), status, note], check=True, timeout=300
        )


def run_command(cmd: Sequence[str]) -> int:
    return subprocess.run(list(cmd), check=False).returncode  # noqa: S603 (argument list)


def pull_approved(
    queue: Queue,
    runner: Runner,
    *,
    ask: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
    approved_path: Path = APPROVED_PATH,
    dry_run: bool = False,
) -> int:
    approved = {e.tag: e for e in load_approved(approved_path)}
    pending = queue.list()
    if not pending:
        out("Nothing is waiting to be pulled.")
        return 0

    wanted: list[tuple[int, str]] = []
    for request_id, tag in pending:
        entry = approved.get(tag) if TAG.fullmatch(tag) else None
        if entry is None:
            out(f"#{request_id}: not on the approved list, rejected")
            if not dry_run:
                queue.mark(request_id, "rejected", "not on the approved list")
            continue
        note = f" ({entry.note})" if entry.note else ""
        out(f"#{request_id}: {tag}{note}")
        wanted.append((request_id, tag))

    if dry_run or not wanted:
        return 0
    chosen = [(i, t) for i, t in wanted if ask(f"Pull {t}? [y/N] ").strip().lower() == "y"]
    if not chosen:
        out("Nothing pulled.")
        return 0

    failed = False
    runner(["docker", "compose", "stop", "ollama"])
    try:
        for request_id, tag in chosen:
            cmd = ["docker", "compose", "--profile", "pull", "run", "--rm", "-e",
                   f"MODEL={tag}", "ollama-pull"]  # fmt: skip
            if runner(cmd) == 0:
                queue.mark(request_id, "pulled", "")
                out(f"Pulled {tag}.")
            else:
                failed = True
                out(f"Pull of {tag} failed; it stays pending.")
    finally:
        runner(["docker", "compose", "start", "ollama"])
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="only list what would be pulled")
    args = parser.parse_args(argv)
    return pull_approved(DockerQueue(), run_command, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
