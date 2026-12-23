"""Add task_event_sequences table for multi-process monotonic event ordering.

Revision ID: b2d5f8a1c309
Revises: a1c4e9f2b801
Create Date: 2026-12-23 20:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2d5f8a1c309"
down_revision: str | None = "a1c4e9f2b801"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_event_sequences",
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("last_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["research_tasks.id"],
            name=op.f("fk_task_event_sequences_task_id_research_tasks"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("task_id", name=op.f("pk_task_event_sequences")),
    )


def downgrade() -> None:
    op.drop_table("task_event_sequences")
