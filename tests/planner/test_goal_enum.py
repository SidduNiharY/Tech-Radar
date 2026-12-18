"""Guard tests ensuring a single canonical `Goal` enum matches stored DB values.

Historically two enums (`StudyGoal` vs `GoalType`) existed before commit `85a2bfe` unified them
into `techradar.planner.sessions.Goal`. These tests prevent regressions or drift against the
values stored in `study_sessions.goal` and `revisions.goal`.
"""

from __future__ import annotations

import ast
from enum import StrEnum
from pathlib import Path

from techradar.planner import Goal as PlannerGoal
from techradar.planner.plan import DEFAULT_EXAM_PRIORITY, DEFAULT_WEEKLY_TARGETS
from techradar.planner.sessions import Goal, parse_study_command

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "techradar"
EXPECTED_DB_VALUES = {"dev", "gate", "gov", "current", "english"}
ENUM_BASE_NAMES = {"Enum", "StrEnum", "IntEnum"}


def _base_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def test_goal_values_match_db_contract() -> None:
    assert issubclass(Goal, StrEnum)
    assert PlannerGoal is Goal
    assert {g.value for g in Goal} == EXPECTED_DB_VALUES
    for value in EXPECTED_DB_VALUES:
        assert Goal(value).value == value


def test_planner_defaults_and_parser_cover_every_goal() -> None:
    assert set(DEFAULT_WEEKLY_TARGETS) == set(Goal)
    assert all(isinstance(g, Goal) for g in DEFAULT_EXAM_PRIORITY)
    parsed_goals = set()
    for keyword in ("dev", "gate", "gov", "ssc", "bank", "current", "news", "english"):
        result = parse_study_command(f"{keyword} topic")
        assert result is not None
        assert isinstance(result[0], Goal)
        parsed_goals.add(result[0])
    assert parsed_goals == set(Goal)


def test_only_one_goal_enum_exists_in_codebase() -> None:
    found: list[tuple[str, str]] = []
    forbidden: list[tuple[str, str]] = []

    for py_file in sorted(SRC_ROOT.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel = py_file.relative_to(SRC_ROOT).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if node.name in {"StudyGoal", "GoalType"}:
                forbidden.append((rel, node.name))
            bases = {_base_name(b) for b in node.bases}
            if bases & ENUM_BASE_NAMES and (
                node.name.endswith("Goal") or node.name.endswith("GoalType")
            ):
                found.append((rel, node.name))

    assert forbidden == [], f"Legacy duplicate goal enums reintroduced: {forbidden}"
    assert found == [("planner/sessions.py", "Goal")], (
        f"Expected single Goal enum in planner/sessions.py, found: {found}"
    )
