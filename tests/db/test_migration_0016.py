"""Unit tests for idempotent reconciliation migration 0016_reconcile_wave3_schema."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

REPO_ROOT = Path(__file__).resolve().parents[2]


def _script_dir() -> ScriptDirectory:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "src/techradar/db/migrations"))
    return ScriptDirectory.from_config(cfg)


def test_single_linear_head_is_0016() -> None:
    scripts = _script_dir()
    assert scripts.get_heads() == ["0016_reconcile_wave3_schema"]
    rev = scripts.get_revision("0016_reconcile_wave3_schema")
    assert rev is not None
    assert rev.down_revision == "0015_mock_jobs"


def test_migration_0016_upgrade_sql_is_idempotent_and_revokes_jarvis_turns(monkeypatch) -> None:
    scripts = _script_dir()
    rev = scripts.get_revision("0016_reconcile_wave3_schema")
    assert rev is not None
    mod = rev.module

    executed: list[str] = []
    monkeypatch.setattr(mod.op, "execute", lambda sql, *a, **kw: executed.append(str(sql)))
    mod.upgrade()

    combined = "\n".join(executed)
    # 1. SEC-50: guarded REVOKE on jarvis_turns for tr_ro
    assert "pg_roles WHERE rolname = 'tr_ro'" in combined
    assert "REVOKE ALL ON techradar.jarvis_turns FROM tr_ro" in combined

    # 2. fact_checks columns & guarded check constraints (from 0009_world)
    for col in ("chat_id", "flags", "nonce", "approved_at"):
        assert col in combined, col
    for ck in (
        "ck_fact_checks_text_len",
        "ck_fact_checks_nonce",
        "ck_fact_checks_saved_needs_approval",
    ):
        assert ck in combined, ck
    assert "pg_constraint" in combined

    # 3. study_groups table, index & grants (from 0011_live_group)
    assert "CREATE TABLE IF NOT EXISTS techradar.study_groups" in combined
    assert "ck_study_groups_status" in combined
    assert "ck_study_groups_group_chat" in combined
    assert "uq_study_groups_chat_id" in combined
    assert "CREATE INDEX IF NOT EXISTS ix_group_polls_group_sent" in combined
    for tbl in ("study_groups", "group_members", "group_polls", "group_answers", "live_sessions"):
        assert f"GRANT SELECT, INSERT, UPDATE, DELETE ON techradar.{tbl} TO tr_app;" in combined
        assert f"GRANT SELECT ON techradar.{tbl} TO tr_ro;" in combined

    # 4. 0013_feedback model parity (Edit hashes -> TEXT; ImprovementLog before/after nullable)
    assert "techradar.edits" in combined
    assert "before_hash TYPE TEXT" in combined
    assert "after_hash TYPE TEXT" in combined
    assert "techradar.improvement_log" in combined
    assert "before DROP NOT NULL" in combined
    assert "after DROP NOT NULL" in combined


def test_migration_0016_downgrade_is_safe_and_preserves_sec50(monkeypatch) -> None:
    scripts = _script_dir()
    rev = scripts.get_revision("0016_reconcile_wave3_schema")
    assert rev is not None
    mod = rev.module

    executed: list[str] = []
    monkeypatch.setattr(mod.op, "execute", lambda sql, *a, **kw: executed.append(str(sql)))
    mod.downgrade()

    combined = "\n".join(executed).upper()
    assert "DROP TABLE" not in combined
    assert "GRANT" not in combined
    assert "JARVIS_TURNS" not in combined
