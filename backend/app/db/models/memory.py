"""Persistent Memory Management ORM model with explicit provenance and lifecycle."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class MemoryRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Scoped, auditable memory record strictly separated from external evidence."""

    __tablename__ = "memory_records"
    __table_args__ = (
        Index("ix_memory_records_category_status", "category", "status"),
        Index("ix_memory_records_content_hash", "content_hash"),
        Index("ix_memory_records_task_id", "task_id"),
        CheckConstraint("importance >= 1 AND importance <= 5", name="importance_range"),
    )

    category: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    provenance: Mapped[str] = mapped_column(String(32), default="user", nullable=False)
    source_ref: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    task_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("research_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    importance: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_accessed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
