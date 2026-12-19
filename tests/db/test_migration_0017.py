"""Unit tests for least-privilege tr_bot role migration 0017_add_tr_bot_role (SEC-50)."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from techradar.db.models import Base

REPO_ROOT = Path(__file__).resolve().parents[2]
INIT_ROLES_SH = REPO_ROOT / "infra/postgres/init/01-roles.sh"
ENTRYPOINT_SH = REPO_ROOT / "infra/postgres/tr-entrypoint.sh"


def _script_dir() -> ScriptDirectory:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "src/techradar/db/migrations"))
    return ScriptDirectory.from_config(cfg)


def test_single_linear_head_is_0017() -> None:
    scripts = _script_dir()
    assert scripts.get_heads() == ["0017_add_tr_bot_role"]
    rev = scripts.get_revision("0017_add_tr_bot_role")
    assert rev is not None
    assert rev.down_revision == "0016_reconcile_wave3_schema"


def test_migration_0017_privilege_matrix_is_disjoint_valid_and_least_privilege() -> None:
    rev = _script_dir().get_revision("0017_add_tr_bot_role")
    assert rev is not None
    mod = rev.module

    seen: set[str] = set()
    for _privs, tables in mod.PRIVILEGE_GROUPS:
        for table in tables:
            assert table not in seen, f"duplicate table in privilege matrix: {table}"
            seen.add(table)

    orm_tables = {t.name for t in Base.metadata.tables.values()}
    valid_tables = orm_tables | {"procrastinate_jobs", "procrastinate_events"}
    assert seen <= valid_tables, f"unknown tables in 0017: {sorted(seen - valid_tables)}"

    forbidden = {
        "jarvis_turns",
        "jarvis_sessions",
        "jarvis_writes",
        "jarvis_greetings",
        "gpu_lease",
        "audit_log",
        "user_settings",
        "sources",
        "fetch_runs",
        "raw_items",
        "model_registry",
        "model_changes",
        "model_tests",
        "model_requests",
        "mock_jobs",
        "procrastinate_workers",
        "procrastinate_periodic_defers",
        "alembic_version",
    }
    assert not (seen & forbidden), f"forbidden tables granted to tr_bot: {sorted(seen & forbidden)}"


def test_migration_0017_upgrade_sql_is_guarded_idempotent_and_enforces_sec50(monkeypatch) -> None:
    rev = _script_dir().get_revision("0017_add_tr_bot_role")
    assert rev is not None
    mod = rev.module

    executed: list[str] = []
    monkeypatch.setattr(mod.op, "execute", lambda sql, *a, **kw: executed.append(str(sql)))
    mod.upgrade()

    combined = "\n".join(executed)
    upper = combined.upper()

    # Guarded on pg_roles so tr_migrator never fails if tr_bot isn't provisioned yet.
    assert "pg_roles WHERE rolname = 'tr_bot'" in combined
    assert "REVOKE ALL ON ALL TABLES IN SCHEMA techradar FROM tr_bot;" in combined
    assert "REVOKE ALL ON ALL SEQUENCES IN SCHEMA techradar FROM tr_bot;" in combined
    assert "GRANT USAGE ON SCHEMA techradar TO tr_bot;" in combined

    # Spot-check exact minimal grants across every privilege tier.
    assert "GRANT SELECT ON techradar.answers TO tr_bot;" in combined
    assert "GRANT SELECT, INSERT ON techradar.procrastinate_jobs TO tr_bot;" in combined
    assert "GRANT SELECT, INSERT ON techradar.procrastinate_events TO tr_bot;" in combined
    assert "GRANT SELECT, UPDATE ON techradar.quarantine_items TO tr_bot;" in combined
    assert "GRANT SELECT, DELETE ON techradar.library_chapters TO tr_bot;" in combined
    assert "GRANT SELECT, INSERT, UPDATE ON techradar.outbox TO tr_bot;" in combined
    assert "GRANT SELECT, INSERT, UPDATE ON techradar.pending_actions TO tr_bot;" in combined
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON techradar.study_groups TO tr_bot;" in combined
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON techradar.story_drafts TO tr_bot;" in combined

    # Sequence grants ONLY via pg_depend for INSERT tables (never ALL SEQUENCES, and never
    # assuming an 'id' column via pg_get_serial_sequence which crashes on natural-PK tables).
    assert "pg_get_serial_sequence" not in combined
    assert "JOIN pg_depend dep" in combined
    assert "dep.refobjid = tbl.oid AND dep.deptype IN ('a', 'i')" in combined
    assert "seq.relkind = 'S'" in combined
    assert "tbl.relname = ANY(ARRAY[" in combined
    assert "GRANT USAGE, SELECT ON ALL SEQUENCES" not in upper

    # Procrastinate defer function grant.
    assert (
        "GRANT EXECUTE ON FUNCTION "
        "techradar.procrastinate_defer_jobs_v1(techradar.procrastinate_job_to_defer_v1[]) "
        "TO tr_bot;"
    ) in combined

    # Explicit SEC-50 defense-in-depth revocation & zero broadening of tr_ro / DDL / superuser.
    assert "REVOKE ALL ON techradar.jarvis_turns FROM tr_bot;" in combined
    assert "GRANT SELECT ON techradar.jarvis_turns" not in combined
    assert "TO tr_ro" not in combined
    assert "SUPERUSER" not in upper
    assert "CREATEROLE" not in upper
    assert "ALTER DEFAULT PRIVILEGES" not in upper
    assert "GRANT ALL" not in upper


def test_migration_0017_downgrade_revokes_tr_bot_safely(monkeypatch) -> None:
    rev = _script_dir().get_revision("0017_add_tr_bot_role")
    assert rev is not None
    mod = rev.module

    executed: list[str] = []
    monkeypatch.setattr(mod.op, "execute", lambda sql, *a, **kw: executed.append(str(sql)))
    mod.downgrade()

    combined = "\n".join(executed)
    upper = combined.upper()
    assert "pg_roles WHERE rolname = 'tr_bot'" in combined
    assert "REVOKE ALL ON ALL TABLES IN SCHEMA techradar FROM tr_bot;" in combined
    assert "REVOKE ALL ON ALL SEQUENCES IN SCHEMA techradar FROM tr_bot;" in combined
    assert "REVOKE USAGE ON SCHEMA techradar FROM tr_bot;" in combined
    assert "DROP TABLE" not in upper
    assert "GRANT" not in upper
    assert "TR_RO" not in upper


def test_postgres_init_provisions_tr_bot_without_broadening_default_privileges() -> None:
    init_sh = INIT_ROLES_SH.read_text(encoding="utf-8")
    entry_sh = ENTRYPOINT_SH.read_text(encoding="utf-8")

    assert "tr_bot_password" in entry_sh
    assert "CREATE ROLE tr_bot WITH NOLOGIN;" in init_sh
    assert "ALTER ROLE tr_bot WITH LOGIN ENCRYPTED PASSWORD '$TR_BOT_PW';" in init_sh
    assert "GRANT CONNECT ON DATABASE techradar TO tr_migrator, tr_app, tr_ro, tr_bot;" in init_sh
    assert "GRANT USAGE ON SCHEMA techradar TO tr_app, tr_ro, tr_bot;" in init_sh
    assert "ALTER ROLE tr_bot SET search_path = techradar;" in init_sh
    # Never give tr_bot blanket default privileges on future tables or sequences.
    assert "TO tr_bot" not in "\n".join(
        ln for ln in init_sh.splitlines() if "ALTER DEFAULT PRIVILEGES" in ln
    )


def test_migration_0017_handles_insert_tables_without_id_column(monkeypatch) -> None:
    """INSERT_TABLES includes natural-PK tables without an 'id' column; 0017 must not crash."""
    rev = _script_dir().get_revision("0017_add_tr_bot_role")
    assert rev is not None
    mod = rev.module

    orm_by_name = {t.name: t for t in Base.metadata.tables.values()}
    without_id = sorted(
        tbl
        for tbl in mod.INSERT_TABLES
        if tbl in orm_by_name and "id" not in orm_by_name[tbl].columns
    )
    # Caught live on jarvis Postgres: these natural-PK tables have no 'id' column.
    assert {
        "checkins",
        "group_answers",
        "group_members",
        "group_polls",
        "style_profiles",
        "voice_notices",
        "weights",
    } <= set(without_id)

    executed: list[str] = []
    monkeypatch.setattr(mod.op, "execute", lambda sql, *a, **kw: executed.append(str(sql)))
    mod.upgrade()
    mod.downgrade()
    combined = "\n".join(executed)

    # Never call pg_get_serial_sequence(..., 'id') which raises UndefinedColumn on non-id tables.
    assert "pg_get_serial_sequence" not in combined
    for tbl in without_id:
        assert f"'{tbl}'" in combined
