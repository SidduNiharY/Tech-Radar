"""Grant least-privilege PostgreSQL permissions to tr_bot (SEC-50).

Audited across every query, mutation, and Procrastinate defer path reachable from
``src/techradar/bot/**``. Grants ONLY the exact minimal per-table DML privileges,
per-INSERT-table sequence USAGE/SELECT, and Procrastinate defer function EXECUTE
needed by the Telegram bot:

- NEVER grants access to ``techradar.jarvis_turns`` (or other Jarvis/admin/audit tables)
- NEVER grants DDL, SUPERUSER, CREATEROLE, or blanket DEFAULT PRIVILEGES
- NEVER broadens ``tr_ro``

Because ``tr_migrator`` does not hold CREATEROLE, role creation happens in
``infra/postgres/init/01-roles.sh`` (fresh DBs) or via the superuser bootstrap
documented in ``secrets.example/README.md`` (existing DBs). Every statement is
guarded by ``pg_roles`` and resets prior drift so re-running is idempotent.

Revision ID: 0017_add_tr_bot_role
Revises: 0016_reconcile_wave3_schema
Create Date: 2026-12-19

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017_add_tr_bot_role"
down_revision: str | None = "0016_reconcile_wave3_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "techradar"

# Exact minimal privileges audited across src/techradar/bot/** and its callees.
SELECT_TABLES: tuple[str, ...] = (
    "answers",
    "facts",
    "grammar_items",
    "mcqs",
    "starter_pack_items",
    "starter_packs",
)

SELECT_INSERT_TABLES: tuple[str, ...] = (
    "action_log",
    "drill_attempts",
    "feedback",
    "group_answers",
    "group_polls",
    "mistakes",
    "procrastinate_events",
    "procrastinate_jobs",
    "quiz_attempts",
    "review_decisions",
    "revisions",
    "stories",
    "voice_notices",
)

SELECT_UPDATE_TABLES: tuple[str, ...] = (
    "chunks",
    "fact_checks",
    "items",
    "library_docs",
    "preference_pairs",
    "quarantine_items",
    "topic_sources",
)

SELECT_DELETE_TABLES: tuple[str, ...] = (
    "library_chapters",
    "library_parts",
)

SELECT_INSERT_UPDATE_TABLES: tuple[str, ...] = (
    "checkins",
    "econ_series",
    "flashcards",
    "group_members",
    "improvement_log",
    "outbox",
    "pending_actions",
    "predictions",
    "preference_rules",
    "regression_cases",
    "study_sessions",
    "style_profiles",
    "voice_sessions",
    "weights",
)

SELECT_INSERT_UPDATE_DELETE_TABLES: tuple[str, ...] = (
    "story_drafts",
    "study_groups",
)

PRIVILEGE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("SELECT", SELECT_TABLES),
    ("SELECT, INSERT", SELECT_INSERT_TABLES),
    ("SELECT, UPDATE", SELECT_UPDATE_TABLES),
    ("SELECT, DELETE", SELECT_DELETE_TABLES),
    ("SELECT, INSERT, UPDATE", SELECT_INSERT_UPDATE_TABLES),
    ("SELECT, INSERT, UPDATE, DELETE", SELECT_INSERT_UPDATE_DELETE_TABLES),
)

INSERT_TABLES: tuple[str, ...] = tuple(
    sorted(
        (
            *SELECT_INSERT_TABLES,
            *SELECT_INSERT_UPDATE_TABLES,
            *SELECT_INSERT_UPDATE_DELETE_TABLES,
        )
    )
)

_DEFER_FN = f"{SCHEMA}.procrastinate_defer_jobs_v1({SCHEMA}.procrastinate_job_to_defer_v1[])"


def upgrade() -> None:
    lines: list[str] = [
        "DO $$",
        "DECLARE",
        "    seq_name text;",
        "BEGIN",
        "    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tr_bot') THEN",
        f"        REVOKE ALL ON ALL TABLES IN SCHEMA {SCHEMA} FROM tr_bot;",
        f"        REVOKE ALL ON ALL SEQUENCES IN SCHEMA {SCHEMA} FROM tr_bot;",
        f"        GRANT USAGE ON SCHEMA {SCHEMA} TO tr_bot;",
    ]
    for privs, tables in PRIVILEGE_GROUPS:
        for table in tables:
            lines.append(f"        GRANT {privs} ON {SCHEMA}.{table} TO tr_bot;")

    # Grant sequence privileges ONLY for sequences owned by tables where tr_bot holds INSERT.
    # Enumerate via pg_depend (both SERIAL 'a' and IDENTITY 'i') so tables with natural PKs
    # and no 'id' column (e.g. checkins, weights, style_profiles) are skipped without error.
    quoted_insert_tables = ", ".join(f"'{t}'" for t in INSERT_TABLES)
    lines.extend(
        [
            "        FOR seq_name IN",
            "            SELECT DISTINCT",
            "                quote_ident(ns.nspname) || '.' || quote_ident(seq.relname)",
            "            FROM pg_class tbl",
            "            JOIN pg_namespace tns ON tns.oid = tbl.relnamespace",
            "            JOIN pg_depend dep",
            "                ON dep.refobjid = tbl.oid AND dep.deptype IN ('a', 'i')",
            "            JOIN pg_class seq ON seq.oid = dep.objid AND seq.relkind = 'S'",
            "            JOIN pg_namespace ns ON ns.oid = seq.relnamespace",
            f"            WHERE tns.nspname = '{SCHEMA}'",
            f"              AND tbl.relname = ANY(ARRAY[{quoted_insert_tables}])",
            "        LOOP",
            "            EXECUTE format(",
            "                'GRANT USAGE, SELECT ON SEQUENCE %s TO tr_bot', seq_name",
            "            );",
            "        END LOOP;",
            f"        IF to_regprocedure('{_DEFER_FN}') IS NOT NULL THEN",
            f"            GRANT EXECUTE ON FUNCTION {_DEFER_FN} TO tr_bot;",
            "        END IF;",
            # SEC-50 defense-in-depth: conversation turns remain strictly inaccessible to tr_bot.
            f"        REVOKE ALL ON {SCHEMA}.jarvis_turns FROM tr_bot;",
            "    END IF;",
            "END $$;",
        ]
    )
    op.execute("\n".join(lines))


def downgrade() -> None:
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tr_bot') THEN
                REVOKE ALL ON ALL TABLES IN SCHEMA techradar FROM tr_bot;
                REVOKE ALL ON ALL SEQUENCES IN SCHEMA techradar FROM tr_bot;
                IF to_regprocedure(
                    'techradar.procrastinate_defer_jobs_v1(techradar.procrastinate_job_to_defer_v1[])'
                ) IS NOT NULL THEN
                    REVOKE EXECUTE ON FUNCTION techradar.procrastinate_defer_jobs_v1(
                        techradar.procrastinate_job_to_defer_v1[]
                    ) FROM tr_bot;
                END IF;
                REVOKE USAGE ON SCHEMA techradar FROM tr_bot;
            END IF;
        END $$;
        """
    )
