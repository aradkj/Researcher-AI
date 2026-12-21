"""Service managing runtime settings (persisted non-secret overrides + env defaults)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import validate_local_ollama_url
from app.db.repositories.repositories import ConfigRepository
from app.schemas.api import SettingsOut, SettingsUpdateRequest

OVERRIDE_KEYS = (
    "ollama_base_url",
    "ollama_default_model",
    "ollama_request_timeout_seconds",
    "ollama_num_ctx",
    "search_provider",
    "search_timeout_seconds",
    "search_max_results_per_query",
    "search_fallback_on_empty",
    "default_research_depth",
    "max_research_iterations",
    "max_subquestions",
    "max_searches_per_task",
    "max_sources_per_task",
    "task_execution_timeout_seconds",
    "max_concurrent_research_tasks",
    "max_concurrent_outbound_fetches",
    "log_level",
)


def get_effective_runtime_config(db: Session, settings: Settings | None = None) -> dict[str, Any]:
    """Merge environment defaults with persisted non-secret DB overrides."""
    base = settings or get_settings()
    config: dict[str, Any] = {k: getattr(base, k) for k in OVERRIDE_KEYS}
    repo = ConfigRepository(db)
    for row in repo.list_settings():
        if row.is_secret or row.key not in OVERRIDE_KEYS:
            continue
        if isinstance(row.value_json, dict) and "value" in row.value_json:
            config[row.key] = row.value_json["value"]
    return config


def build_settings_out(db: Session, settings: Settings | None = None) -> SettingsOut:
    base = settings or get_settings()
    effective = get_effective_runtime_config(db, base)
    return SettingsOut(
        ollama_base_url=str(effective["ollama_base_url"]),
        ollama_default_model=str(effective["ollama_default_model"]),
        ollama_request_timeout_seconds=int(effective["ollama_request_timeout_seconds"]),
        ollama_num_ctx=int(effective["ollama_num_ctx"]),
        search_provider=str(effective["search_provider"]),
        search_timeout_seconds=int(effective["search_timeout_seconds"]),
        search_max_results_per_query=int(effective["search_max_results_per_query"]),
        search_fallback_on_empty=bool(effective.get("search_fallback_on_empty", False)),
        tavily_configured=bool(base.tavily_api_key.strip()),
        brave_configured=bool(base.brave_api_key.strip()),
        default_research_depth=str(effective["default_research_depth"]),
        max_research_iterations=int(effective["max_research_iterations"]),
        max_subquestions=int(effective["max_subquestions"]),
        max_searches_per_task=int(effective["max_searches_per_task"]),
        max_sources_per_task=int(effective["max_sources_per_task"]),
        task_execution_timeout_seconds=int(effective["task_execution_timeout_seconds"]),
        max_concurrent_research_tasks=int(effective["max_concurrent_research_tasks"]),
        max_concurrent_outbound_fetches=int(effective["max_concurrent_outbound_fetches"]),
        log_level=str(effective["log_level"]),
        log_format=base.log_format,
        cors_origins=base.cors_origin_list,
        backend_bind=f"{base.backend_host}:{base.backend_port}",
    )


def update_runtime_settings(
    db: Session, payload: SettingsUpdateRequest, settings: Settings | None = None
) -> tuple[SettingsOut, list[str]]:
    """Validate and persist updated non-secret runtime settings."""
    repo = ConfigRepository(db)
    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    changed_keys: list[str] = []

    if "ollama_base_url" in updates:
        updates["ollama_base_url"] = validate_local_ollama_url(str(updates["ollama_base_url"]))

    for key, value in updates.items():
        if key not in OVERRIDE_KEYS:
            continue
        category = (
            "ollama"
            if key.startswith("ollama_")
            else ("search" if key.startswith("search_") else "research")
        )
        repo.upsert_setting(
            key,
            {"value": value},
            category=category,
            is_secret=False,
        )
        if key == "ollama_default_model":
            repo.set_default_model(str(value))
        changed_keys.append(key)

    db.commit()
    return build_settings_out(db, settings), changed_keys
