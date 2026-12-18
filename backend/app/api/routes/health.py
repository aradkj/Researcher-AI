"""Health and readiness endpoints."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Response

from app import __version__
from app.core.config import get_settings
from app.db.session import check_database_health, db_session
from app.integrations.ollama.client import OllamaClient
from app.integrations.search.providers import describe_search_provider
from app.schemas.api import ComponentHealth, HealthResponse
from app.services.settings_service import get_effective_runtime_config

router = APIRouter(tags=["health"])


def _read_health_db_snapshot() -> dict[str, Any]:
    """Read health metadata in a worker thread using its own DB session."""
    settings = get_settings()
    db_ok, db_err = check_database_health()
    effective: dict[str, Any] = {
        "ollama_base_url": settings.ollama_base_url,
        "ollama_default_model": settings.ollama_default_model,
        "ollama_request_timeout_seconds": settings.ollama_request_timeout_seconds,
        "ollama_num_ctx": settings.ollama_num_ctx,
        "search_provider": settings.search_provider,
    }
    if db_ok:
        try:
            with db_session() as db:
                effective = get_effective_runtime_config(db, settings)
        except Exception:
            pass
    return {
        "db_ok": db_ok,
        "db_err": db_err,
        "effective": effective,
    }


async def compute_health() -> tuple[HealthResponse, bool]:
    """Compute live component health without blocking the asyncio event loop on sync DB I/O."""
    settings = get_settings()
    snap = await asyncio.to_thread(_read_health_db_snapshot)
    db_ok = bool(snap["db_ok"])
    db_err = snap["db_err"]
    effective = dict(snap["effective"])

    db_health = ComponentHealth(
        status="healthy" if db_ok else "unhealthy",
        message="PostgreSQL connected" if db_ok else f"Database unavailable: {db_err}",
    )

    ollama_client = OllamaClient(
        base_url=str(effective["ollama_base_url"]),
        timeout_seconds=int(effective["ollama_request_timeout_seconds"]),
        num_ctx=int(effective["ollama_num_ctx"]),
    )
    active_model = str(effective["ollama_default_model"])
    ollama_ok, ollama_latency, ollama_msg = await ollama_client.check_health()
    models_count = 0
    if ollama_ok:
        try:
            models = await ollama_client.list_models()
            models_count = len(models)
        except Exception:
            models_count = 0
    ollama_health = ComponentHealth(
        status="healthy" if (ollama_ok and models_count > 0) else ("degraded" if ollama_ok else "unhealthy"),
        message=(
            f"{ollama_msg} ({models_count} model(s))"
            if ollama_ok
            else ollama_msg
        ),
        latency_ms=ollama_latency,
        details={"base_url": ollama_client.base_url, "active_model": active_model, "models_count": models_count},
    )

    search_desc = describe_search_provider(
        str(effective["search_provider"]),
        tavily_api_key=settings.tavily_api_key,
        brave_api_key=settings.brave_api_key,
    )
    search_health = ComponentHealth(
        status="healthy" if search_desc["configured"] else "unconfigured",
        message=str(search_desc["message"]),
        details=search_desc,
    )

    backend_health = ComponentHealth(status="healthy", message="FastAPI service running")

    if not db_ok:
        overall = "unhealthy"
    elif not ollama_ok or models_count == 0 or not search_desc["configured"]:
        overall = "degraded"
    else:
        overall = "healthy"

    resp = HealthResponse(
        status=overall,  # type: ignore[arg-type]
        app_name=settings.app_name,
        version=__version__,
        timestamp=datetime.now(UTC),
        components={
            "backend": backend_health,
            "database": db_health,
            "ollama": ollama_health,
            "search": search_health,
        },
    )
    return resp, db_ok


@router.get("/health", response_model=HealthResponse)
async def get_health() -> HealthResponse:
    """Detailed health check across backend, database, Ollama, and search provider."""
    resp, _ = await compute_health()
    return resp


@router.get("/ready")
def get_readiness(response: Response) -> dict[str, object]:
    """Readiness probe (sync threadpool route) checking backend + database availability."""
    db_ok, db_err = check_database_health()
    if not db_ok:
        response.status_code = 503
        return {"ready": False, "database": db_err}
    return {"ready": True}
