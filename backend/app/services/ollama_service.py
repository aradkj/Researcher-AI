"""Service wrapping Ollama discovery, sync to DB, and live inference testing."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import ExternalServiceError
from app.db.models import ModelConfiguration
from app.db.repositories.repositories import ConfigRepository
from app.db.session import db_session
from app.integrations.ollama.client import OllamaClient, OllamaModelInfo
from app.schemas.api import ModelOut, ModelsStatusResponse, ModelTestResponse
from app.services.settings_service import get_effective_runtime_config


def make_ollama_client(db: Session) -> tuple[OllamaClient, str]:
    effective = get_effective_runtime_config(db, get_settings())
    client = OllamaClient(
        base_url=str(effective["ollama_base_url"]),
        timeout_seconds=int(effective["ollama_request_timeout_seconds"]),
        num_ctx=int(effective["ollama_num_ctx"]),
    )
    return client, str(effective["ollama_default_model"])


def _load_ollama_config_and_models() -> tuple[dict[str, Any], list[ModelOut]]:
    with db_session() as db:
        effective = get_effective_runtime_config(db, get_settings())
        rows = ConfigRepository(db).list_models()
        return effective, [ModelOut.model_validate(r) for r in rows]


def _persist_discovered_models(
    discovered: list[OllamaModelInfo],
    *,
    default_model: str,
    num_ctx: int,
    inventory_complete: bool = True,
) -> list[ModelOut]:
    discovered_names = {m.name for m in discovered}
    now = datetime.now(UTC)
    with db_session() as db:
        repo = ConfigRepository(db)
        if inventory_complete:
            for row in repo.list_models():
                if row.name not in discovered_names:
                    row.is_available = False
        for info in discovered:
            existing = repo.get_model(info.name)
            if existing is None:
                existing = ModelConfiguration(
                    name=info.name,
                    provider="ollama",
                    family=info.family,
                    parameter_size=info.parameter_size,
                    quantization=info.quantization,
                    size_bytes=info.size_bytes,
                    is_available=True,
                    is_default=(info.name == default_model),
                    num_ctx=num_ctx,
                    last_verified_at=now if inventory_complete else None,
                    metadata_json=info.details,
                )
                db.add(existing)
            elif inventory_complete:
                existing.family = info.family
                existing.parameter_size = info.parameter_size
                existing.quantization = info.quantization
                existing.size_bytes = info.size_bytes
                existing.is_available = True
                existing.num_ctx = num_ctx
                existing.last_verified_at = now
                existing.metadata_json = info.details
                existing.is_default = info.name == default_model
            else:
                # Partial inventory: confirm presence only; preserve trusted metadata & verification timestamp.
                existing.is_available = True
        db.flush()
        return [ModelOut.model_validate(r) for r in repo.list_models()]


async def sync_and_get_models_status_async() -> ModelsStatusResponse:
    """Query Ollama asynchronously and perform sync DB reads/writes in worker threads."""
    effective, models_out = await asyncio.to_thread(_load_ollama_config_and_models)
    client = OllamaClient(
        base_url=str(effective["ollama_base_url"]),
        timeout_seconds=int(effective["ollama_request_timeout_seconds"]),
        num_ctx=int(effective["ollama_num_ctx"]),
    )
    default_model = str(effective["ollama_default_model"])
    health = await client.check_health_detailed()
    connected = health.reachable
    running_models: list[dict[str, Any]] = []
    error: str | None = None

    if connected:
        running_obs = await client.observe_running_models()
        running_models = (
            running_obs.models if running_obs.status in {"available", "degraded"} else []
        )
        installed_obs = await client.observe_installed_models()
        if installed_obs.trustworthy_for_persistence:
            models_out = await asyncio.to_thread(
                _persist_discovered_models,
                installed_obs.models,
                default_model=default_model,
                num_ctx=client.num_ctx,
                inventory_complete=True,
            )
            if running_obs.status != "available":
                error = running_obs.message
        elif installed_obs.status == "degraded" and installed_obs.models:
            # Partial inventory: never mark absent models unavailable or overwrite trusted metadata.
            models_out = await asyncio.to_thread(
                _persist_discovered_models,
                installed_obs.models,
                default_model=default_model,
                num_ctx=client.num_ctx,
                inventory_complete=False,
            )
            error = installed_obs.message
        else:
            # Failed/invalid inventory: preserve existing DB state untouched.
            error = installed_obs.message or "Failed to discover installed Ollama models."
    else:
        error = health.message or "Ollama server is unreachable."

    return ModelsStatusResponse(
        ollama_connected=connected,
        ollama_base_url=client.base_url,
        active_model=default_model,
        error=error,
        models=models_out,
        running_models=running_models,
    )


async def test_model_inference_async(
    *,
    model_name: str | None,
    prompt: str,
) -> ModelTestResponse:
    """Execute a live inference test without blocking the event loop on DB reads."""
    effective, _ = await asyncio.to_thread(_load_ollama_config_and_models)
    client = OllamaClient(
        base_url=str(effective["ollama_base_url"]),
        timeout_seconds=int(effective["ollama_request_timeout_seconds"]),
        num_ctx=int(effective["ollama_num_ctx"]),
    )
    default_model = str(effective["ollama_default_model"])
    target = (model_name or default_model).strip()
    start = time.perf_counter()
    try:
        result = await client.chat(
            target,
            [{"role": "user", "content": prompt}],
            temperature=0.1,
            timeout_seconds=min(60, client.timeout_seconds),
        )
        return ModelTestResponse(
            success=True,
            model_name=result.model,
            response_text=result.content,
            latency_ms=result.latency_ms,
        )
    except ExternalServiceError as exc:
        elapsed = int((time.perf_counter() - start) * 1000)
        return ModelTestResponse(
            success=False,
            model_name=target,
            latency_ms=elapsed,
            error=exc.message,
        )
    except Exception:
        elapsed = int((time.perf_counter() - start) * 1000)
        return ModelTestResponse(
            success=False,
            model_name=target,
            latency_ms=elapsed,
            error="Unexpected error during model inference test.",
        )
