"""Add langgraph checkpoint tables and persistent memory_records table.

Revision ID: a1c4e9f2b801
Revises: 6002eabf88ba
Create Date: 2026-12-18 22:18:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c4e9f2b801"
down_revision: str | None = "6002eabf88ba"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "langgraph_checkpoints",
        sa.Column("thread_id", sa.String(length=120), nullable=False),
        sa.Column("checkpoint_ns", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("checkpoint_id", sa.String(length=120), nullable=False),
        sa.Column("parent_checkpoint_id", sa.String(length=120), nullable=True),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column("checkpoint_type", sa.String(length=40), nullable=False),
        sa.Column("checkpoint_blob", sa.LargeBinary(), nullable=False),
        sa.Column("metadata_type", sa.String(length=40), nullable=False),
        sa.Column("metadata_blob", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["research_tasks.id"],
            name=op.f("fk_langgraph_checkpoints_task_id_research_tasks"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint(
            "thread_id",
            "checkpoint_ns",
            "checkpoint_id",
            name="pk_langgraph_checkpoints",
        ),
    )
    op.create_index(
        "ix_lg_checkpoints_task_created",
        "langgraph_checkpoints",
        ["task_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_lg_checkpoints_thread_created",
        "langgraph_checkpoints",
        ["thread_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "langgraph_checkpoint_writes",
        sa.Column("thread_id", sa.String(length=120), nullable=False),
        sa.Column("checkpoint_ns", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("checkpoint_id", sa.String(length=120), nullable=False),
        sa.Column("lg_task_id", sa.String(length=120), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(length=160), nullable=False),
        sa.Column("write_type", sa.String(length=40), nullable=False),
        sa.Column("write_blob", sa.LargeBinary(), nullable=False),
        sa.Column("task_path", sa.String(length=300), nullable=False, server_default=""),
        sa.PrimaryKeyConstraint(
            "thread_id",
            "checkpoint_ns",
            "checkpoint_id",
            "lg_task_id",
            "idx",
            name="pk_langgraph_checkpoint_writes",
        ),
    )

    op.create_table(
        "memory_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("provenance", sa.String(length=32), nullable=False, server_default="user"),
        sa.Column("source_ref", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column("importance", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_accessed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "importance >= 1 AND importance <= 5",
            name=op.f("ck_memory_records_importance_range"),
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["research_tasks.id"],
            name=op.f("fk_memory_records_task_id_research_tasks"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memory_records")),
    )
    op.create_index(
        "ix_memory_records_category_status",
        "memory_records",
        ["category", "status"],
        unique=False,
    )
    op.create_index(
        "ix_memory_records_content_hash",
        "memory_records",
        ["content_hash"],
        unique=False,
    )
    op.create_index(
        "ix_memory_records_task_id",
        "memory_records",
        ["task_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_memory_records_task_id", table_name="memory_records")
    op.drop_index("ix_memory_records_content_hash", table_name="memory_records")
    op.drop_index("ix_memory_records_category_status", table_name="memory_records")
    op.drop_table("memory_records")
    op.drop_table("langgraph_checkpoint_writes")
    op.drop_index("ix_lg_checkpoints_thread_created", table_name="langgraph_checkpoints")
    op.drop_index("ix_lg_checkpoints_task_created", table_name="langgraph_checkpoints")
    op.drop_table("langgraph_checkpoints")
