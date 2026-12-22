"""Typed application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Application settings loaded from `.env` and process environment."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Researcher Agent"
    app_env: Literal["development", "test", "production"] = "development"
    app_debug: bool = False
    api_v1_prefix: str = "/api/v1"
    secret_key: str = Field(default="dev-insecure-change-me-in-env")

    # Server binding (loopback only)
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    frontend_host: str = "127.0.0.1"
    frontend_port: int = 5173
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    # Database (PostgreSQL, localhost only)
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "researcher_agent"
    postgres_user: str = "researcher_app"
    postgres_password: str = ""
    database_url: str = ""

    # Ollama (localhost only)
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_default_model: str = "qwen2.5:7b-instruct"
    ollama_request_timeout_seconds: int = Field(default=120, ge=5, le=600)
    ollama_num_ctx: int = Field(default=16384, ge=2048, le=131072)

    # Optional bounded hybrid semantic reasoning (Wave 5.0.1)
    semantic_reasoning_enabled: bool = False
    semantic_reasoning_timeout_seconds: int = Field(default=30, ge=5, le=180)
    semantic_reasoning_max_pairs: int = Field(default=12, ge=1, le=50)

    # Search providers
    search_provider: Literal["duckduckgo", "tavily", "brave", "none"] = "duckduckgo"
    search_timeout_seconds: int = Field(default=20, ge=3, le=120)
    search_max_results_per_query: int = Field(default=6, ge=1, le=20)
    search_fallback_on_empty: bool = False
    tavily_api_key: str = ""
    brave_api_key: str = ""

    # Research workflow limits
    default_research_depth: Literal["quick", "standard", "deep"] = "standard"
    max_research_iterations: int = Field(default=2, ge=1, le=5)
    max_subquestions: int = Field(default=5, ge=1, le=10)
    max_searches_per_task: int = Field(default=12, ge=1, le=30)
    max_sources_per_task: int = Field(default=20, ge=1, le=50)
    task_execution_timeout_seconds: int = Field(default=300, ge=30, le=1800)
    max_concurrent_research_tasks: int = Field(default=1, ge=1, le=4)
    max_concurrent_outbound_fetches: int = Field(default=3, ge=1, le=10)
    outbound_fetch_timeout_seconds: int = Field(default=12, ge=2, le=60)
    outbound_max_bytes: int = Field(default=1_048_576, ge=4096, le=5_242_880)

    # Storage & logging
    reports_dir: str = "./data/reports"
    logs_dir: str = "./data/logs"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    @field_validator("cors_origins")
    @classmethod
    def _reject_wildcard_cors(cls, value: str) -> str:
        parts = [p.strip() for p in value.split(",") if p.strip()]
        if "*" in parts:
            raise ValueError("Wildcard CORS origin '*' is prohibited for security.")
        return ",".join(parts)

    @property
    def cors_origin_list(self) -> list[str]:
        return [p.strip() for p in self.cors_origins.split(",") if p.strip()]

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        if self.postgres_password:
            return (
                f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
                f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
            )
        return (
            f"postgresql+psycopg://{self.postgres_user}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def resolved_reports_dir(self) -> Path:
        path = Path(self.reports_dir)
        if not path.is_absolute():
            path = (PROJECT_ROOT / path).resolve()
        return path

    @property
    def resolved_logs_dir(self) -> Path:
        path = Path(self.logs_dir)
        if not path.is_absolute():
            path = (PROJECT_ROOT / path).resolve()
        return path

    def ensure_directories(self) -> None:
        self.resolved_reports_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_logs_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    settings = Settings()
    return settings


def reset_settings_cache() -> None:
    """Clear settings cache (used in tests and config reloads)."""
    get_settings.cache_clear()
