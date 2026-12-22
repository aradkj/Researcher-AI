"""Phase 6.0.1 — Ollama Runtime Integrity, Fail-Closed Discovery & DB State Protection Tests."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from app.core.exceptions import (
    OllamaConnectionError,
    OllamaHTTPError,
    OllamaInvalidResponseError,
    OllamaTimeoutError,
)
from app.db.base import Base
from app.db.models import ModelConfiguration
from app.integrations.ollama.client import (
    OllamaClient,
    OllamaModelInfo,
)
from app.services import ollama_service
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture
def isolated_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    @contextmanager
    def _ctx() -> Iterator[Session]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    yield engine, factory, _ctx
    engine.dispose()


def _client(handler: Any) -> tuple[OllamaClient, httpx.AsyncClient]:
    hc = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OllamaClient(base_url="http://127.0.0.1:11434", timeout_seconds=5, http_client=hc), hc


def _seed_models(ctx: Any) -> datetime:
    ts = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    with ctx() as db:
        db.add(
            ModelConfiguration(
                name="qwen3.5:9b",
                provider="ollama",
                family="qwen3",
                parameter_size="9B",
                quantization="Q4_K_M",
                size_bytes=5_000_000_000,
                is_available=True,
                is_default=True,
                num_ctx=16384,
                last_verified_at=ts,
                metadata_json={"trusted": True},
            )
        )
        db.add(
            ModelConfiguration(
                name="llama3.1:8b",
                provider="ollama",
                family="llama",
                parameter_size="8B",
                quantization="Q4_K_M",
                size_bytes=4_000_000_000,
                is_available=True,
                is_default=False,
                num_ctx=16384,
                last_verified_at=ts,
                metadata_json={"trusted": True},
            )
        )
    return ts


# ---------------------------------------------------------------------------
# A. Installed-Model Discovery Contract (`observe_installed_models`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p601_complete_inventory_is_trustworthy() -> None:
    c, hc = _client(
        lambda r: httpx.Response(200, json={"models": [{"name": "a"}, {"name": "b"}]})
    )
    try:
        res = await c.observe_installed_models()
        assert res.status == "available"
        assert res.inventory_complete is True
        assert res.trustworthy_for_persistence is True
        assert res.malformed_entries_count == 0
        assert [m.name for m in res.models] == ["a", "b"]
    finally:
        await hc.aclose()


@pytest.mark.asyncio
async def test_p601_valid_empty_inventory_is_complete_and_trustworthy() -> None:
    c, hc = _client(lambda r: httpx.Response(200, json={"models": []}))
    try:
        res = await c.observe_installed_models()
        assert res.status == "available"
        assert res.models == []
        assert res.inventory_complete is True
        assert res.trustworthy_for_persistence is True
    finally:
        await hc.aclose()


@pytest.mark.asyncio
async def test_p601_partial_malformed_inventory_is_not_trustworthy() -> None:
    c, hc = _client(
        lambda r: httpx.Response(200, json={"models": ["bad", {"name": "qwen3.5:9b"}]})
    )
    try:
        res = await c.observe_installed_models()
        assert res.status == "degraded"
        assert res.error_code == "partial_malformed_response"
        assert res.malformed_entries_count == 1
        assert res.inventory_complete is False
        assert res.trustworthy_for_persistence is False
        assert [m.name for m in res.models] == ["qwen3.5:9b"]
    finally:
        await hc.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler", "exp_status"),
    [
        (lambda r: httpx.Response(200, text="{bad"), "invalid_response"),
        (lambda r: httpx.Response(200, json={"wrong": []}), "invalid_response"),
        (lambda r: httpx.Response(200, json={"models": "nope"}), "invalid_response"),
        (lambda r: httpx.Response(200, json={"models": ["x", {}]}), "invalid_response"),
        (lambda r: httpx.Response(429, json={}), "degraded"),
        (lambda r: httpx.Response(500, json={}), "degraded"),
        (lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")), "unavailable"),
        (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), "unavailable"),
    ],
)
async def test_p601_unsuccessful_installed_discovery_is_never_trustworthy(
    handler: Any, exp_status: str
) -> None:
    c, hc = _client(handler)
    try:
        res = await c.observe_installed_models()
        assert res.status == exp_status
        assert res.inventory_complete is False
        assert res.trustworthy_for_persistence is False
    finally:
        await hc.aclose()


# ---------------------------------------------------------------------------
# B. Strict Running-Model API Contract (`list_running_models`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler", "exp_exc"),
    [
        (lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")), OllamaConnectionError),
        (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), OllamaTimeoutError),
        (lambda r: httpx.Response(200, text="{bad"), OllamaInvalidResponseError),
        (lambda r: httpx.Response(200, json={"models": ["bad", {"name": "a"}]}), OllamaInvalidResponseError),
        (lambda r: httpx.Response(404, json={}), OllamaHTTPError),
        (lambda r: httpx.Response(503, json={}), OllamaHTTPError),
    ],
)
async def test_p601_list_running_models_strict_raises_for_all_non_available(
    handler: Any, exp_exc: type[Exception]
) -> None:
    c, hc = _client(handler)
    try:
        with pytest.raises(exp_exc):
            await c.list_running_models(strict=True)
    finally:
        await hc.aclose()


# ---------------------------------------------------------------------------
# C. Fail-Closed Runtime Readiness (`assess_runtime_readiness`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p601_readiness_absent_from_partial_inventory_is_unknown() -> None:
    def _route(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": ["bad-entry", {"name": "other:1b"}]})
        return httpx.Response(404)

    c, hc = _client(_route)
    try:
        res = await c.assess_runtime_readiness("qwen3.5:9b", probe_inference=False)
        assert res.state == "unknown"
        assert res.service_available is True
        assert res.model_installed is None
        assert res.model_metadata_valid is False
        assert res.malformed_entries_count == 1
        assert res.inference_checked is False
    finally:
        await hc.aclose()


@pytest.mark.asyncio
async def test_p601_readiness_present_in_partial_inventory_is_available_degraded() -> None:
    def _route(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": ["bad-entry", {"name": "qwen3.5:9b"}]})
        return httpx.Response(404)

    c, hc = _client(_route)
    try:
        res = await c.assess_runtime_readiness("qwen3.5:9b", probe_inference=False)
        assert res.state == "model_available"
        assert res.model_installed is True
        assert res.model_metadata_valid is False
        assert res.error_code == "partial_malformed_response"
    finally:
        await hc.aclose()


# ---------------------------------------------------------------------------
# D. Database Persistence Safety (`_persist_discovered_models` & service)
# ---------------------------------------------------------------------------


def test_p601_complete_inventory_marks_absent_models_unavailable(isolated_db: Any) -> None:
    _eng, _fac, ctx = isolated_db
    _seed_models(ctx)
    with patch("app.services.ollama_service.db_session", side_effect=ctx):
        out = ollama_service._persist_discovered_models(
            [OllamaModelInfo(name="qwen3.5:9b", family="qwen3")],
            default_model="qwen3.5:9b",
            num_ctx=16384,
            inventory_complete=True,
        )
    by_name = {m.name: m for m in out}
    assert by_name["qwen3.5:9b"].is_available is True
    assert by_name["llama3.1:8b"].is_available is False


def test_p601_partial_inventory_preserves_absent_models_and_trusted_metadata(isolated_db: Any) -> None:
    _eng, _fac, ctx = isolated_db
    ts = _seed_models(ctx)
    with patch("app.services.ollama_service.db_session", side_effect=ctx):
        out = ollama_service._persist_discovered_models(
            [OllamaModelInfo(name="qwen3.5:9b", family="corrupted", details={"trusted": False})],
            default_model="qwen3.5:9b",
            num_ctx=16384,
            inventory_complete=False,
        )
    by_name = {m.name: m for m in out}
    # Absent model NOT marked unavailable
    assert by_name["llama3.1:8b"].is_available is True
    # Observed model keeps trusted metadata & original verification timestamp
    assert by_name["qwen3.5:9b"].family == "qwen3"
    assert by_name["qwen3.5:9b"].metadata_json == {"trusted": True}
    assert by_name["qwen3.5:9b"].last_verified_at.replace(tzinfo=UTC) == ts


def test_p601_valid_empty_inventory_marks_all_previously_known_unavailable(isolated_db: Any) -> None:
    _eng, _fac, ctx = isolated_db
    _seed_models(ctx)
    with patch("app.services.ollama_service.db_session", side_effect=ctx):
        out = ollama_service._persist_discovered_models(
            [],
            default_model="qwen3.5:9b",
            num_ctx=16384,
            inventory_complete=True,
        )
    assert all(m.is_available is False for m in out)
