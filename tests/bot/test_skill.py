"""`/skill <name> <status>` through the bot handler (Phase 5 Task 5).

The bot validates arguments and defers `set_skill_status_job` to the worker `io` queue so the
internet-adjacent bot container never needs `data/vault` mounted (SEC-26).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from techradar.bot import planner_commands
from techradar.bot.planner_commands import (
    NOT_AVAILABLE,
    SKILL_USAGE,
    handle_planner_command,
    split_skill_arg,
)
from techradar.worker.names import SET_SKILL_STATUS

NOW = datetime(2026, 11, 8, 10, 0, tzinfo=UTC)


class FakeProcrastinateApp:
    def __init__(self) -> None:
        self.deferred: list[tuple[str, dict[str, Any]]] = []

    def configure_task(self, *, name: str) -> Any:
        outer = self

        class _Task:
            async def defer_async(self, **kwargs: Any) -> int:
                outer.deferred.append((name, kwargs))
                return len(outer.deferred)

        return _Task()


def test_split_skill_arg():
    assert split_skill_arg("FastAPI learning") == ("FastAPI", "learning")
    assert split_skill_arg("Machine Learning Built") == ("Machine Learning", "built")
    assert split_skill_arg("FastAPI") is None
    assert split_skill_arg("") is None


def test_bot_planner_commands_does_not_import_vault():
    assert not hasattr(planner_commands, "set_skill_status")


async def test_bad_status_and_usage_do_not_defer():
    proc = FakeProcrastinateApp()
    bot_data = {"procrastinate_app": proc}
    assert await handle_planner_command("skill", "FastAPI", bot_data, NOW) == SKILL_USAGE
    assert await handle_planner_command("skill", "", bot_data, NOW) == SKILL_USAGE
    assert (
        await handle_planner_command("skill", "FastAPI expert", bot_data, NOW)
        == "Status must be not_started, learning or built."
    )
    assert proc.deferred == []


async def test_skill_requires_procrastinate_app_and_never_touches_vault(tmp_path: Path):
    (tmp_path / "skills").mkdir()
    page = tmp_path / "skills" / "fastapi.md"
    original = "---\nkind: skill\nstatus: not_started\n---\n# FastAPI\nmy notes\n"
    page.write_text(original)
    # Even if vault_root were present, without procrastinate_app the bot refuses and never writes.
    reply = await handle_planner_command("skill", "FastAPI learning", {"vault_root": tmp_path}, NOW)
    assert reply == NOT_AVAILABLE
    assert page.read_text() == original


async def test_skill_defers_worker_job_without_touching_filesystem(tmp_path: Path):
    proc = FakeProcrastinateApp()
    (tmp_path / "skills").mkdir()
    page = tmp_path / "skills" / "fastapi.md"
    original = "---\nkind: skill\nstatus: not_started\n---\n# FastAPI\nmy notes\n"
    page.write_text(original)

    reply = await handle_planner_command(
        "skill", "FastAPI learning", {"procrastinate_app": proc}, NOW
    )
    assert reply == "Updating FastAPI: learning."
    assert proc.deferred == [
        (
            SET_SKILL_STATUS,
            {"name": "FastAPI", "status": "learning", "today_iso": "2026-11-08"},
        )
    ]
    # Bot never modifies the vault directly
    assert page.read_text() == original


async def test_skill_defers_multiword_name_with_lowercased_status():
    proc = FakeProcrastinateApp()
    reply = await handle_planner_command(
        "skill", "Machine Learning Built", {"procrastinate_app": proc}, NOW
    )
    assert reply == "Updating Machine Learning: built."
    assert proc.deferred == [
        (
            SET_SKILL_STATUS,
            {"name": "Machine Learning", "status": "built", "today_iso": "2026-11-08"},
        )
    ]
