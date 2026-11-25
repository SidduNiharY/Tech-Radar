"""The approved model list (Phase 10 Task 2). SEC-23, D10, D29. No database, no network."""

from __future__ import annotations

from pathlib import Path

import pytest

from techradar.llm.roles import Role
from techradar.models.approved import (
    APPROVED_PATH,
    ApprovedListError,
    is_approved,
    load_approved,
)

APPROVED = load_approved(APPROVED_PATH)


def test_unapproved_refused() -> None:
    assert is_approved("random/model:latest", Role.WORKER, APPROVED) is None
    assert is_approved("qwen3.5:400b", Role.WORKER, APPROVED) is None


def test_role_must_match() -> None:
    assert is_approved("bge-m3", Role.WORKER, APPROVED) is None
    entry = is_approved("bge-m3", Role.EMBED, APPROVED)
    assert entry is not None and entry.family == "bge"


def test_initial_list_is_the_plans() -> None:
    tags = {e.tag for e in APPROVED}
    assert tags == {
        "qwen3.5:4b",
        "qwen3.5:9b",
        "gemma4:e2b-it-qat",
        "gemma4:e4b-it-qat",
        "gemma4:12b-it-qat",
        "bge-m3",
        "gemma4:26b-a4b-it-qat",
    }
    big = next(e for e in APPROVED if e.tag == "gemma4:26b-a4b-it-qat")
    assert "32 GB" in big.note


def test_seed_roles_are_all_approved() -> None:
    """Every model roles.yaml starts with is on the list for its role."""
    from techradar.llm.roles import load_roles

    for role, model in load_roles(Path("infra/models/roles.yaml")).items():
        assert is_approved(model.ollama_tag, role, APPROVED) is not None, role


def test_exact_match_only() -> None:
    """No prefix, case or whitespace games: `qwen3.5:4b ` or `QWEN3.5:4B` are not approved."""
    for tag in ("qwen3.5:4b ", "QWEN3.5:4B", "qwen3.5", "qwen3.5:4b-evil", "qwen3.5:4b\n"):
        assert is_approved(tag, Role.WORKER, APPROVED) is None, repr(tag)


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "approved.yaml"
    p.write_text(text, encoding="utf-8")
    return p


@pytest.mark.parametrize(
    "text",
    [
        "",  # empty
        "- just a list\n",  # not a mapping
        "models: nope\n",  # not a list
        "models:\n  - {tag: 'Bad Tag', family: x, roles: [worker]}\n",  # bad tag
        "models:\n  - {tag: 'a:b', family: x, roles: [boss]}\n",  # unknown role
        "models:\n  - {tag: 'a:b', family: x, roles: []}\n",  # no role
        "models:\n  - {tag: 'a:b', family: x, roles: [worker], extra: 1}\n",  # unknown key
        "models:\n  - {tag: 'a:b', family: x, roles: [worker]}\n"
        "  - {tag: 'a:b', family: y, roles: [checker]}\n",  # duplicate tag
        "models:\n  - !!python/object/apply:os.system ['true']\n",  # unsafe yaml
    ],
)
def test_malformed_list_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(ApprovedListError):
        load_approved(_write(tmp_path, text))


def test_oversized_list_refused(tmp_path: Path) -> None:
    with pytest.raises(ApprovedListError):
        load_approved(_write(tmp_path, "#" * 70_000 + "\nmodels: []\n"))


def test_missing_list_refused(tmp_path: Path) -> None:
    with pytest.raises(ApprovedListError):
        load_approved(tmp_path / "nope.yaml")
