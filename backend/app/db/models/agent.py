"""Agent and agent configuration models."""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Agent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Registered autonomous agent definition."""

    __tablename__ = "agents"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_agents_slug"),
        Index("ix_agents_status_enabled", "status", "enabled"),
    )

    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    agent_type: Mapped[str] = mapped_column(String(50), default="researcher", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="idle", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    default_model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    version: Mapped[str] = mapped_column(String(32), default="1.0.0", nullable=False)

    configurations: Mapped[list[AgentConfiguration]] = relationship(
        back_populates="agent",
        cascade="all, delete-orphan",
        order_by="desc(AgentConfiguration.config_version)",
    )
    tasks: Mapped[list[ResearchTask]] = relationship(  # type: ignore[name-defined]  # noqa: F821
        back_populates="agent",
        passive_deletes=True,
    )


class AgentConfiguration(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Versioned non-secret configuration snapshot for an agent."""

    __tablename__ = "agent_configurations"
    __table_args__ = (
        UniqueConstraint("agent_id", "config_version", name="uq_agent_configurations_version"),
        Index("ix_agent_configurations_agent_active", "agent_id", "is_active"),
    )

    agent_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
    )
    config_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    max_iterations: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    max_subquestions: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    max_searches: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    max_sources: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    temperature: Mapped[str] = mapped_column(String(16), default="0.2", nullable=False)
    parameters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    agent: Mapped[Agent] = relationship(back_populates="configurations")
