"""Phase 6.0.2 — Exact HTTP Error Preservation & End-to-End Service-to-Database Integration Tests.

Note: DB integration tests use an isolated in-memory SQLAlchemy SQLite fixture (NOT live PostgreSQL 16).
"""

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
from app.integrations.ollama.client import OllamaClient
from app.services import ollama_service
from sqlalchemy import create_engine, select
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


def _seed_two_models(ctx: Any) -> datetime:
    ts = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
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


def _fake_cfg() -> dict[str, Any]:
    return {
        "ollama_base_url": "http://127.0.0.1:11434",
        "ollama_default_model": "qwen3.5:9b",
        "ollama_request_timeout_seconds": 30,
        "ollama_num_ctx": 16384,
    }


def _client_with(handler: Any) -> tuple[OllamaClient, httpx.AsyncClient]:
    hc = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OllamaClient(base_url="http://127.0.0.1:11434", timeout_seconds=5, http_client=hc), hc


# ---------------------------------------------------------------------------
# A. Exact HTTP Status & Retryability Preservation (14 independent cases)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "exp_code", "exp_retryable"),
    [
        (400, "http_client_error", False),
        (401, "http_client_error", False),
        (404, "http_client_error", False),
        (429, "http_client_error", True),
        (500, "http_server_error", True),
        (503, "http_server_error", True),
    ],
)
async def test_p602_running_models_preserves_exact_http_status_and_retryable(
    status_code: int, exp_code: str, exp_retryable: bool
) -> None:
    c, hc = _client_with(lambda r: httpx.Response(status_code, json={}))
    try:
        obs = await c.observe_running_models()
        assert obs.status == "degraded"
        assert obs.http_status == status_code
        assert obs.error_code == exp_code
        assert obs.retryable is exp_retryable

        with pytest.raises(OllamaHTTPError) as ei:
            await c.list_running_models(strict=True)
        assert ei.value.http_status == status_code
        assert ei.value.error_code == exp_code
        assert ei.value.retryable is exp_retryable
    finally:
        await hc.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "exp_code", "exp_retryable"),
    [
        (404, "http_client_error", False),
        (429, "http_client_error", True),
        (500, "http_server_error", True),
        (503, "http_server_error", True),
    ],
)
async def test_p602_installed_models_preserves_exact_http_status_and_retryable(
    status_code: int, exp_code: str, exp_retryable: bool
) -> None:
    c, hc = _client_with(lambda r: httpx.Response(status_code, json={}))
    try:
        obs = await c.observe_installed_models()
        assert obs.status == "degraded"
        assert obs.http_status == status_code
        assert obs.error_code == exp_code
        assert obs.retryable is exp_retryable
    finally:
        await hc.aclose()


@pytest.mark.asyncio
async def test_p602_health_preserves_exact_http_status_and_retryable() -> None:
    c429, h1 = _client_with(lambda r: httpx.Response(429, json={}))
    c503, h2 = _client_with(lambda r: httpx.Response(503, json={}))
    try:
        r429 = await c429.check_health_detailed()
        assert r429.http_status == 429 and r429.retryable is True
        r503 = await c503.check_health_detailed()
        assert r503.http_status == 503 and r503.retryable is True
    finally:
        await h1.aclose()
        await h2.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exc", "exp_strict_exc"),
    [
        (httpx.ConnectError("refused"), OllamaConnectionError),
        (httpx.ReadTimeout("timeout"), OllamaTimeoutError),
    ],
)
async def test_p602_transport_errors_never_fabricate_http_status(
    exc: Exception, exp_strict_exc: type[Exception]
) -> None:
    c, hc = _client_with(lambda r: (_ for _ in ()).throw(exc))
    try:
        obs = await c.observe_running_models()
        assert obs.http_status is None
        with pytest.raises(exp_strict_exc):
            await c.list_running_models(strict=True)
    finally:
        await hc.aclose()


@pytest.mark.asyncio
async def test_p602_partial_malformed_has_no_http_status_and_raises_invalid() -> None:
    c, hc = _client_with(lambda r: httpx.Response(200, json={"models": ["bad", {"name": "a"}]}))
    try:
        obs = await c.observe_running_models()
        assert obs.status == "degraded"
        assert obs.http_status is None
        assert obs.error_code == "partial_malformed_response"
        with pytest.raises(OllamaInvalidResponseError):
            await c.list_running_models(strict=True)
        # Non-strict mode still returns observed valid entries
        assert len(await c.list_running_models(strict=False)) == 1
    finally:
        await hc.aclose()


# ---------------------------------------------------------------------------
# B. Real Service-to-Database Integration (`sync_and_get_models_status_async`)
# ---------------------------------------------------------------------------


async def _run_sync_with_transport(ctx: Any, handler: Any) -> Any:
    hc = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with (
            patch("app.services.ollama_service.db_session", side_effect=ctx),
            patch("app.services.ollama_service.get_effective_runtime_config", return_value=_fake_cfg()),
            patch(
                "app.services.ollama_service.OllamaClient",
                side_effect=lambda **kw: OllamaClient(http_client=hc, **kw),
            ),
        ):
            return await ollama_service.sync_and_get_models_status_async()
    finally:
        await hc.aclose()


@pytest.mark.asyncio
async def test_p602_svc_complete_inventory_reconciles_db(isolated_db: Any) -> None:
    _eng, _fac, ctx = isolated_db
    ts = _seed_two_models(ctx)

    def _route(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen3.5:9b", "size": 99, "details": {"family": "qwen3-new"}}]},
            )
        return httpx.Response(404)

    res = await _run_sync_with_transport(ctx, _route)
    assert res.ollama_connected is True
    assert res.error is None
    by_name = {m.name: m for m in res.models}
    assert by_name["qwen3.5:9b"].is_available is True
    assert by_name["qwen3.5:9b"].family == "qwen3-new"
    assert by_name["qwen3.5:9b"].last_verified_at.replace(tzinfo=UTC) > ts
    assert by_name["llama3.1:8b"].is_available is False


@pytest.mark.asyncio
async def test_p602_svc_partial_inventory_preserves_trusted_db_and_adds_new(isolated_db: Any) -> None:
    _eng, _fac, ctx = isolated_db
    ts = _seed_two_models(ctx)

    def _route(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        "malformed-entry",
                        {"name": "qwen3.5:9b", "details": {"family": "corrupted"}},
                        {"name": "new-model:1b", "details": {"family": "newfam"}},
                    ]
                },
            )
        return httpx.Response(404)

    res = await _run_sync_with_transport(ctx, _route)
    assert res.ollama_connected is True
    assert res.error is not None and "malformed" in res.error.lower()
    by_name = {m.name: m for m in res.models}
    # Absent model NOT marked unavailable
    assert by_name["llama3.1:8b"].is_available is True
    # Existing trusted model metadata & timestamp NOT overwritten
    assert by_name["qwen3.5:9b"].family == "qwen3"
    assert by_name["qwen3.5:9b"].metadata_json == {"trusted": True}
    assert by_name["qwen3.5:9b"].last_verified_at.replace(tzinfo=UTC) == ts
    # New observed model added safely without claiming verified timestamp
    assert "new-model:1b" in by_name
    assert by_name["new-model:1b"].last_verified_at is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tags_resp",
    [
        httpx.Response(200, text="{bad json"),
        httpx.Response(200, json={"wrong": []}),
        httpx.Response(200, json={"models": ["bad1", {}]}),
        httpx.Response(500, json={}),
    ],
)
async def test_p602_svc_invalid_or_failed_inventory_leaves_db_untouched(
    isolated_db: Any, tags_resp: httpx.Response
) -> None:
    _eng, _fac, ctx = isolated_db
    ts = _seed_two_models(ctx)

    def _route(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if req.url.path == "/api/tags":
            return tags_resp
        return httpx.Response(404)

    res = await _run_sync_with_transport(ctx, _route)
    assert res.error is not None
    with ctx() as db:
        rows = {r.name: r for r in db.scalars(select(ModelConfiguration)).all()}
        assert rows["qwen3.5:9b"].is_available is True
        assert rows["llama3.1:8b"].is_available is True
        assert rows["qwen3.5:9b"].last_verified_at.replace(tzinfo=UTC) == ts


@pytest.mark.asyncio
async def test_p602_svc_valid_empty_inventory_marks_all_unavailable(isolated_db: Any) -> None:
    _eng, _fac, ctx = isolated_db
    _seed_two_models(ctx)

    def _route(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(404)

    res = await _run_sync_with_transport(ctx, _route)
    assert res.ollama_connected is True
    assert res.error is None
    assert all(m.is_available is False for m in res.models)


@pytest.mark.asyncio
async def test_p602_svc_health_failure_skips_tags_and_persistence(isolated_db: Any) -> None:
    _eng, _fac, ctx = isolated_db
    _seed_two_models(ctx)
    calls: list[str] = []

    def _route(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        return httpx.Response(503, json={})

    res = await _run_sync_with_transport(ctx, _route)
    assert res.ollama_connected is False
    assert res.error is not None
    assert "/api/tags" not in calls
    assert all(m.is_available is True for m in res.models)


@pytest.mark.asyncio
async def test_p602_svc_running_models_failure_still_syncs_installed_and_reports_error(isolated_db: Any) -> None:
    _eng, _fac, ctx = isolated_db
    _seed_two_models(ctx)

    def _route(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if req.url.path == "/api/ps":
            return httpx.Response(503, json={})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:9b"}]})
        return httpx.Response(404)

    res = await _run_sync_with_transport(ctx, _route)
    assert res.ollama_connected is True
    assert res.error is not None and "503" in res.error
    by_name = {m.name: m for m in res.models}
    assert by_name["qwen3.5:9b"].is_available is True
    assert by_name["llama3.1:8b"].is_available is False


@pytest.mark.asyncio
async def test_p602_svc_persistence_transaction_failure_rolls_back(isolated_db: Any) -> None:
    _eng, _fac, ctx = isolated_db
    _seed_two_models(ctx)

    @contextmanager
    def _failing_ctx() -> Iterator[Session]:
        with ctx() as db:
            orig_flush = db.flush

            def _boom() -> None:
                raise RuntimeError("simulated DB flush failure")

            db.flush = _boom  # type: ignore[method-assign]
            try:
                yield db
            finally:
                db.flush = orig_flush  # type: ignore[method-assign]

    def _route(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:9b"}]})
        return httpx.Response(404)

    hc = httpx.AsyncClient(transport=httpx.MockTransport(_route))
    try:
        with (
            patch("app.services.ollama_service.db_session", side_effect=[ctx(), _failing_ctx()]),
            patch("app.services.ollama_service.get_effective_runtime_config", return_value=_fake_cfg()),
            patch(
                "app.services.ollama_service.OllamaClient",
                side_effect=lambda **kw: OllamaClient(http_client=hc, **kw),
            ),
            pytest.raises(RuntimeError, match="simulated DB flush failure"),
        ):
            await ollama_service.sync_and_get_models_status_async()
    finally:
        await hc.aclose()

    # Verify DB rolled back cleanly: llama3.1:8b MUST still be available
    with ctx() as db:
        rows = {r.name: r for r in db.scalars(select(ModelConfiguration)).all()}
        assert rows["llama3.1:8b"].is_available is True
        assert rows["qwen3.5:9b"].is_available is True
