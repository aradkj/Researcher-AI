"""Research task, execution history, session, source, finding, and report models."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now


class ResearchTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Top-level research task requested by a user."""

    __tablename__ = "research_tasks"
    __table_args__ = (
        Index("ix_research_tasks_status_created", "status", "created_at"),
        Index("ix_research_tasks_agent_id", "agent_id"),
    )

    agent_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_question: Mapped[str] = mapped_column(Text, default="", nullable=False)
    objective: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    current_stage: Mapped[str] = mapped_column(String(64), default="queued", nullable=False)
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    search_provider: Mapped[str] = mapped_column(String(40), default="duckduckgo", nullable=False)
    research_depth: Mapped[str] = mapped_column(String(24), default="standard", nullable=False)
    max_iterations: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    max_searches: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    max_sources: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    iterations_completed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    agent: Mapped[Agent | None] = relationship(back_populates="tasks")  # type: ignore[name-defined]  # noqa: F821
    executions: Mapped[list[TaskExecution]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="desc(TaskExecution.attempt_number)",
    )
    sessions: Mapped[list[ResearchSession]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
    )
    sources: Mapped[list[ResearchSource]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
    )
    findings: Mapped[list[ResearchFinding]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
    )
    reports: Mapped[list[ResearchReport]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
    )

    @property
    def execution_diagnostics(self) -> dict[str, Any]:
        meta = self.metadata_json if isinstance(self.metadata_json, dict) else {}
        diag = meta.get("execution_diagnostics")
        return dict(diag) if isinstance(diag, dict) else {}

    @property
    def stop_reason(self) -> str | None:
        meta = self.metadata_json if isinstance(self.metadata_json, dict) else {}
        val = meta.get("stop_reason")
        return str(val) if val else None

    @property
    def research_outcome(self) -> str | None:
        meta = self.metadata_json if isinstance(self.metadata_json, dict) else {}
        val = meta.get("research_outcome")
        return str(val) if val else None


class TaskExecution(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Per-attempt execution record for a research task."""

    __tablename__ = "task_executions"
    __table_args__ = (
        UniqueConstraint("task_id", "attempt_number", name="uq_task_executions_attempt"),
        Index("ix_task_executions_status", "status"),
    )

    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("research_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    stage_reached: Mapped[str] = mapped_column(String(64), default="queued", nullable=False)
    model_used: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    search_provider_used: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    searches_executed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sources_collected: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    findings_extracted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checkpoint_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    task: Mapped[ResearchTask] = relationship(back_populates="executions")


class ResearchSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persisted LangGraph research session state and plan snapshot."""

    __tablename__ = "research_sessions"
    __table_args__ = (
        UniqueConstraint("thread_id", name="uq_research_sessions_thread_id"),
        Index("ix_research_sessions_task_id", "task_id"),
    )

    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("research_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    thread_id: Mapped[str] = mapped_column(String(80), nullable=False)
    current_node: Mapped[str] = mapped_column(String(64), default="intake", nullable=False)
    subquestions_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    research_plan_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    gaps_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    contradictions_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    state_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    iteration_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    task: Mapped[ResearchTask] = relationship(back_populates="sessions")


class ResearchSource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """External source collected and evaluated during research."""

    __tablename__ = "research_sources"
    __table_args__ = (
        UniqueConstraint("task_id", "url", name="uq_research_sources_task_url"),
        Index("ix_research_sources_domain", "domain"),
        Index("ix_research_sources_status", "status"),
    )

    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("research_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    domain: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    provider: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    query_used: Mapped[str] = mapped_column(Text, default="", nullable=False)
    snippet: Mapped[str] = mapped_column(Text, default="", nullable=False)
    extracted_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evidence_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    quality_score: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="collected", nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    task: Mapped[ResearchTask] = relationship(back_populates="sources")
    findings: Mapped[list[ResearchFinding]] = relationship(
        back_populates="source",
        passive_deletes=True,
    )


class ResearchFinding(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Structured factual finding or claim extracted from a source."""

    __tablename__ = "research_findings"
    __table_args__ = (
        Index("ix_research_findings_task_id", "task_id"),
        Index("ix_research_findings_source_id", "source_id"),
    )

    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("research_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("research_sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    subquestion: Mapped[str] = mapped_column(Text, default="", nullable=False)
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_excerpt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    claim_type: Mapped[str] = mapped_column(String(32), default="fact", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    contradicts_other: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    task: Mapped[ResearchTask] = relationship(back_populates="findings")
    source: Mapped[ResearchSource | None] = relationship(back_populates="findings")


class ResearchReport(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Generated structured research report persisted in DB and safe files."""

    __tablename__ = "research_reports"
    __table_args__ = (
        Index("ix_research_reports_task_id", "task_id"),
        Index("ix_research_reports_created_at", "created_at"),
    )

    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("research_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    executive_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    methodology: Mapped[str] = mapped_column(Text, default="", nullable=False)
    markdown_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    html_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    report_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    confidence_level: Mapped[str] = mapped_column(String(24), default="low", nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    sources_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    findings_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    markdown_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    html_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    json_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    task: Mapped[ResearchTask] = relationship(back_populates="reports")
