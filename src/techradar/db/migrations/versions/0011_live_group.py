"""Study group mode and live voice session tracking

Revision ID: 0011_live_group
Revises: 0010_exams
Create Date: 2026-11-15

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_live_group"
down_revision: str | None = "0010_exams"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "techradar"
NEW_TABLES = [
    "study_groups",
    "group_members",
    "group_polls",
    "group_answers",
    "live_sessions",
]


def upgrade() -> None:
    # 0. study_groups: the allowlist. A row is added only when the owner adds the bot to a
    # group (pending) and becomes `approved` only by the owner's own tap (Phase 9 Task 2).
    op.create_table(
        "study_groups",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.String(length=64), server_default="", nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('pending','approved')", name="ck_study_groups_status"),
        sa.CheckConstraint("chat_id < 0", name="ck_study_groups_group_chat"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chat_id", name="uq_study_groups_chat_id"),
        schema=SCHEMA,
    )

    # 1. group_members
    op.create_table(
        "group_members",
        sa.Column("member_hash", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("member_hash"),
        schema=SCHEMA,
    )

    # 2. group_polls
    op.create_table(
        "group_polls",
        sa.Column("poll_id", sa.Text(), nullable=False),
        sa.Column("mcq_id", sa.BigInteger(), nullable=False),
        sa.Column("group_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "sent_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("poll_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_group_polls_group_sent", "group_polls", ["group_id", "sent_at"], schema=SCHEMA
    )

    # 3. group_answers
    op.create_table(
        "group_answers",
        sa.Column("poll_id", sa.Text(), nullable=False),
        sa.Column("member_hash", sa.String(length=64), nullable=False),
        sa.Column("correct", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("poll_id", "member_hash"),
        schema=SCHEMA,
    )

    # 4. live_sessions
    op.create_table(
        "live_sessions",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("dir", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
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
    op.drop_index("ix_group_polls_group_sent", table_name="group_polls", schema=SCHEMA)
    for table in reversed(NEW_TABLES):
        op.drop_table(table, schema=SCHEMA)
