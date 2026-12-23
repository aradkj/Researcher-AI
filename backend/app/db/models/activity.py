"""Execution event log and security audit record models."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin, utc_now


class ExecutionEvent(UUIDPrimaryKeyMixin, Base):
    """Structured event emitted during agent/task execution and streamed via SSE."""

    __tablename__ = "execution_events"
    __table_args__ = (
        Index("ix_execution_events_task_created", "task_id", "created_at"),
        Index("ix_execution_events_agent_severity", "agent_id", "severity"),
        Index("ix_execution_events_event_type", "event_type"),
    )

    task_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("research_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    agent_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    stage: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="info", nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )


class AuditRecord(UUIDPrimaryKeyMixin, Base):
    """Audit trail for administrative actions (settings updates, cancellations, exports)."""

    __tablename__ = "audit_records"
    __table_args__ = (Index("ix_audit_records_action_created", "action", "created_at"),)

    actor: Mapped[str] = mapped_column(String(80), default="local-admin", nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    outcome: Mapped[str] = mapped_column(String(24), default="success", nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class TaskEventSequence(Base):
    """Database-coordinated monotonic per-task event sequence counter."""

    __tablename__ = "task_event_sequences"

    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("research_tasks.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    last_seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
