"""Model configuration and non-secret application settings models."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ModelConfiguration(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Observed/configured local LLM metadata synchronized with Ollama."""

    __tablename__ = "model_configurations"
    __table_args__ = (UniqueConstraint("name", name="uq_model_configurations_name"),)

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), default="ollama", nullable=False)
    family: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    parameter_size: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    quantization: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    num_ctx: Mapped[int] = mapped_column(Integer, default=16384, nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class ApplicationSetting(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Non-secret runtime settings editable from the admin dashboard."""

    __tablename__ = "application_settings"
    __table_args__ = (UniqueConstraint("key", name="uq_application_settings_key"),)

    key: Mapped[str] = mapped_column(String(120), nullable=False)
    value_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    category: Mapped[str] = mapped_column(String(48), default="general", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
