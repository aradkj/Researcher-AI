"""SQLAlchemy ORM models for durable LangGraph checkpoint storage."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    PrimaryKeyConstraint,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utc_now


class LangGraphCheckpoint(Base):
    """Persisted LangGraph checkpoint snapshot bound to a thread and optional research task."""

    __tablename__ = "langgraph_checkpoints"
    __table_args__ = (
        PrimaryKeyConstraint(
            "thread_id",
            "checkpoint_ns",
            "checkpoint_id",
            name="pk_langgraph_checkpoints",
        ),
        Index("ix_lg_checkpoints_task_created", "task_id", "created_at"),
        Index("ix_lg_checkpoints_thread_created", "thread_id", "created_at"),
    )

    thread_id: Mapped[str] = mapped_column(String(120), nullable=False)
    checkpoint_ns: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    checkpoint_id: Mapped[str] = mapped_column(String(120), nullable=False)
    parent_checkpoint_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    task_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("research_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    checkpoint_type: Mapped[str] = mapped_column(String(40), nullable=False)
    checkpoint_blob: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    metadata_type: Mapped[str] = mapped_column(String(40), nullable=False)
    metadata_blob: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class LangGraphCheckpointWrite(Base):
    """Pending channel writes associated with a persisted LangGraph checkpoint."""

    __tablename__ = "langgraph_checkpoint_writes"
    __table_args__ = (
        PrimaryKeyConstraint(
            "thread_id",
            "checkpoint_ns",
            "checkpoint_id",
            "lg_task_id",
            "idx",
            name="pk_langgraph_checkpoint_writes",
        ),
    )

    thread_id: Mapped[str] = mapped_column(String(120), nullable=False)
    checkpoint_ns: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    checkpoint_id: Mapped[str] = mapped_column(String(120), nullable=False)
    lg_task_id: Mapped[str] = mapped_column(String(120), nullable=False)
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = mapped_column(String(160), nullable=False)
    write_type: Mapped[str] = mapped_column(String(40), nullable=False)
    write_blob: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    task_path: Mapped[str] = mapped_column(String(300), default="", nullable=False)
