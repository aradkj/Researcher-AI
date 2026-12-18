"""Ollama model discovery, selection, connection check, and inference test endpoints."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter

from app.core.config import get_settings
from app.db.repositories.repositories import ConfigRepository
from app.db.session import db_session
from app.integrations.ollama.client import OllamaClient
from app.schemas.api import (
    ModelSelectRequest,
    ModelsStatusResponse,
    ModelTestRequest,
    ModelTestResponse,
)
from app.services.event_service import record_audit
from app.services.ollama_service import (
    sync_and_get_models_status_async,
    test_model_inference_async,
)
from app.services.settings_service import get_effective_runtime_config

router = APIRouter(prefix="/models", tags=["models"])


def _persist_selected_model(name: str) -> None:
    with db_session() as db:
        repo = ConfigRepository(db)
        repo.upsert_setting("ollama_default_model", {"value": name}, category="ollama", is_secret=False)
        repo.set_default_model(name)


def _read_ollama_client_params() -> dict[str, Any]:
    with db_session() as db:
        effective = get_effective_runtime_config(db, get_settings())
        return {
            "base_url": str(effective["ollama_base_url"]),
            "timeout_seconds": int(effective["ollama_request_timeout_seconds"]),
            "num_ctx": int(effective["ollama_num_ctx"]),
        }


@router.get("", response_model=ModelsStatusResponse)
async def get_models() -> ModelsStatusResponse:
    """Return actual Ollama connection status, available models, and active default."""
    return await sync_and_get_models_status_async()


@router.post("/select", response_model=ModelsStatusResponse)
async def select_default_model(payload: ModelSelectRequest) -> ModelsStatusResponse:
    """Set the active default Ollama model persisted in application settings."""
    name = payload.model_name.strip()
    await asyncio.to_thread(_persist_selected_model, name)
    await asyncio.to_thread(
        record_audit,
        action="model.select",
        resource_type="model_configuration",
        resource_id=name,
    )
    return await sync_and_get_models_status_async()


@router.post("/test-connection")
async def test_ollama_connection() -> dict[str, object]:
    """Check live reachability of the configured loopback Ollama server."""
    params = await asyncio.to_thread(_read_ollama_client_params)
    client = OllamaClient(
        base_url=str(params["base_url"]),
        timeout_seconds=int(params["timeout_seconds"]),
        num_ctx=int(params["num_ctx"]),
    )
    ok, latency, message = await client.check_health()
    return {
        "connected": ok,
        "base_url": client.base_url,
        "latency_ms": latency,
        "message": message,
    }


@router.post("/test-inference", response_model=ModelTestResponse)
async def run_model_inference_test(payload: ModelTestRequest) -> ModelTestResponse:
    """Execute a live single-turn inference check against Ollama."""
    return await test_model_inference_async(model_name=payload.model_name, prompt=payload.prompt)
