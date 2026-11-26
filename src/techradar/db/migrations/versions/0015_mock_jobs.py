"""Mock jobs: the worker's record of each `mock` scorecard parse job (Phase 8 Task 5)

The mock collector answers only a parse result whose job id, purpose and kind match an open
row here, so a compromised parser cannot forge or replay a mock result.

Revision ID: 0015_mock_jobs
Revises: 0014_jarvis
Create Date: 2026-11-26

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_mock_jobs"
down_revision: str | None = "0014_jarvis"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "techradar"
NEW_TABLES = ["mock_jobs"]


def upgrade() -> None:
    op.create_table(
        "mock_jobs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("job_id", sa.String(length=32), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("raw_name", sa.Text(), nullable=False),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", name="uq_mock_jobs_job_id"),
        sa.CheckConstraint("job_id ~ '^[0-9a-f]{32}$'", name="ck_mock_jobs_job_id"),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="ck_mock_jobs_sha256"),
        sa.CheckConstraint("purpose = 'mock'", name="ck_mock_jobs_purpose"),
        sa.CheckConstraint("kind IN ('image','pdf')", name="ck_mock_jobs_kind"),
        schema=SCHEMA,
    )
    # Permissions: the same as the other phases (tr_app reads and writes, tr_ro reads).
    stmts = ["DO $$ BEGIN", "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tr_app') THEN"]
    stmts += [
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON {SCHEMA}.{t} TO tr_app;" for t in NEW_TABLES
    ]
    stmts += [
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {SCHEMA} TO tr_app;",
        "END IF;",
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tr_ro') THEN",
    ]
    stmts += [f"GRANT SELECT ON {SCHEMA}.{t} TO tr_ro;" for t in NEW_TABLES]
    stmts += ["END IF;", "END $$;"]
    op.execute("\n".join(stmts))


def downgrade() -> None:
    for table in reversed(NEW_TABLES):
        op.drop_table(table, schema=SCHEMA)
