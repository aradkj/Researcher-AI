"""Wave 5.0.3 — Real `OllamaClient` + `httpx.MockTransport` transport integrity tests."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from app.agents.semantic_reasoning import SemanticReasoningEngine
from app.core.exceptions import (
    ExternalServiceError,
    OllamaConnectionError,
    OllamaEmptyResponseError,
    OllamaHTTPError,
    OllamaInvalidResponseError,
    OllamaTimeoutError,
)
from app.integrations.ollama.client import OllamaClient


def _make_client(handler: Any) -> tuple[OllamaClient, httpx.AsyncClient]:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OllamaClient(base_url="http://127.0.0.1:11434", timeout_seconds=5, http_client=http_client), http_client


def _ok_body(semantic_payload: dict[str, Any] | str) -> dict[str, Any]:
    content = semantic_payload if isinstance(semantic_payload, str) else json.dumps(semantic_payload)
    return {"model": "qwen3.5:9b", "message": {"role": "assistant", "content": content}}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "exc_to_raise", "exp_exc_type", "exp_code", "exp_retryable", "exp_reason"),
    [
        ("conn_refused", httpx.ConnectError("Connection refused"), OllamaConnectionError, "connection_error", True, "connection_error"),
        ("conn_reset", httpx.ReadError("Connection reset by peer"), OllamaConnectionError, "connection_error", True, "connection_error"),
        ("connect_timeout", httpx.ConnectTimeout("connect timed out"), OllamaTimeoutError, "connect_timeout", True, "connect_timeout"),
        ("read_timeout", httpx.ReadTimeout("read timed out"), OllamaTimeoutError, "read_timeout", True, "read_timeout"),
        ("write_timeout", httpx.WriteTimeout("write timed out"), OllamaTimeoutError, "write_timeout", True, "write_timeout"),
        ("pool_timeout", httpx.PoolTimeout("pool timed out"), OllamaTimeoutError, "pool_timeout", True, "pool_timeout"),
    ],
)
async def test_ollama_client_transport_exceptions_and_semantic_mapping(
    case_id: str,
    exc_to_raise: Exception,
    exp_exc_type: type[ExternalServiceError],
    exp_code: str,
    exp_retryable: bool,
    exp_reason: str,
) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        raise exc_to_raise

    client, hc = _make_client(_handler)
    try:
        with pytest.raises(exp_exc_type) as ei:
            await client.chat("qwen3.5:9b", [{"role": "user", "content": "hi"}])
        assert isinstance(ei.value, ExternalServiceError)
        assert ei.value.error_code == exp_code
        assert ei.value.retryable is exp_retryable
        assert ei.value.service == "ollama"
        assert ei.value.__cause__ is exc_to_raise

        engine = SemanticReasoningEngine(ollama=client, model_name="qwen3.5:9b")
        ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}
        res = await engine.assess_pair(claim_id=case_id, claim_text="Uses WAL.", evidence_record=ev, use_llm=True)
        assert res.assessment_source == "deterministic_fallback"
        assert res.fallback_reason == exp_reason
    finally:
        await hc.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "exp_code", "exp_retryable", "exp_reason"),
    [
        (400, "http_client_error", False, "http_client_error"),
        (401, "http_client_error", False, "http_client_error"),
        (404, "http_client_error", False, "http_client_error"),
        (429, "http_client_error", True, "http_client_error"),
        (500, "http_server_error", True, "http_server_error"),
        (502, "http_server_error", True, "http_server_error"),
        (503, "http_server_error", True, "http_server_error"),
    ],
)
async def test_ollama_client_http_status_classification(
    status_code: int,
    exp_code: str,
    exp_retryable: bool,
    exp_reason: str,
) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": "simulated"})

    client, hc = _make_client(_handler)
    try:
        with pytest.raises(OllamaHTTPError) as ei:
            await client.chat("qwen3.5:9b", [{"role": "user", "content": "hi"}])
        assert ei.value.http_status == status_code
        assert ei.value.error_code == exp_code
        assert ei.value.retryable is exp_retryable

        engine = SemanticReasoningEngine(ollama=client, model_name="qwen3.5:9b")
        ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}
        res = await engine.assess_pair(claim_id=f"http-{status_code}", claim_text="Uses WAL.", evidence_record=ev, use_llm=True)
        assert res.assessment_source == "deterministic_fallback"
        assert res.fallback_reason == exp_reason
    finally:
        await hc.aclose()


@pytest.mark.asyncio
async def test_ollama_client_invalid_json_and_empty_content() -> None:
    c1, h1 = _make_client(lambda req: httpx.Response(200, text="not json {{{"))
    c2, h2 = _make_client(lambda req: httpx.Response(200, json={"model": "m", "message": {"content": "   "}}))
    try:
        with pytest.raises(OllamaInvalidResponseError):
            await c1.chat("m", [{"role": "user", "content": "hi"}])
        with pytest.raises(OllamaEmptyResponseError):
            await c2.chat("m", [{"role": "user", "content": "hi"}])

        ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}
        r1 = await SemanticReasoningEngine(ollama=c1, model_name="m").assess_pair(
            claim_id="bad-json", claim_text="Uses WAL.", evidence_record=ev, use_llm=True
        )
        r2 = await SemanticReasoningEngine(ollama=c2, model_name="m").assess_pair(
            claim_id="empty", claim_text="Uses WAL.", evidence_record=ev, use_llm=True
        )
        assert r1.fallback_reason == "invalid_json"
        assert r2.fallback_reason == "empty_response"
    finally:
        await h1.aclose()
        await h2.aclose()


@pytest.mark.asyncio
async def test_semantic_json_schema_and_cancellation() -> None:
    ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}

    c_bad_sem, h1 = _make_client(lambda req: httpx.Response(200, json=_ok_body("not-json")))
    c_missing, h2 = _make_client(lambda req: httpx.Response(200, json=_ok_body({"explanation": "missing rel"})))
    c_extra, h3 = _make_client(lambda req: httpx.Response(200, json=_ok_body({"relationship": "supported", "extra_field": 1})))
    c_ok, h4 = _make_client(
        lambda req: httpx.Response(
            200,
            json=_ok_body({"relationship": "supported", "supporting_span": "PostgreSQL 16 uses WAL.", "explanation": "ok"}),
        )
    )

    def _cancel_handler(req: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError("cancelled")

    c_cancel, h5 = _make_client(_cancel_handler)
    try:
        assert (await SemanticReasoningEngine(ollama=c_bad_sem, model_name="m").assess_pair(claim_id="1", claim_text="WAL", evidence_record=ev, use_llm=True)).fallback_reason == "invalid_json"
        assert (await SemanticReasoningEngine(ollama=c_missing, model_name="m").assess_pair(claim_id="2", claim_text="WAL", evidence_record=ev, use_llm=True)).fallback_reason == "invalid_schema"
        assert (await SemanticReasoningEngine(ollama=c_extra, model_name="m").assess_pair(claim_id="3", claim_text="WAL", evidence_record=ev, use_llm=True)).fallback_reason == "invalid_schema"
        ok_res = await SemanticReasoningEngine(ollama=c_ok, model_name="m").assess_pair(claim_id="4", claim_text="WAL", evidence_record=ev, use_llm=True)
        assert ok_res.assessment_source == "hybrid_llm_validated"
        assert ok_res.supporting_span_verified is True
        with pytest.raises(asyncio.CancelledError):
            await SemanticReasoningEngine(ollama=c_cancel, model_name="m").assess_pair(claim_id="5", claim_text="WAL", evidence_record=ev, use_llm=True)
    finally:
        for h in (h1, h2, h3, h4, h5):
            await h.aclose()


@pytest.mark.asyncio
async def test_unexpected_provider_error_classified_honestly() -> None:
    def _boom(req: httpx.Request) -> httpx.Response:
        raise RuntimeError("unexpected internal boom")

    client, hc = _make_client(_boom)
    try:
        ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}
        res = await SemanticReasoningEngine(ollama=client, model_name="m").assess_pair(
            claim_id="boom", claim_text="Uses WAL.", evidence_record=ev, use_llm=True
        )
        assert res.assessment_source == "deterministic_fallback"
        assert res.fallback_reason == "unexpected_provider_error"
    finally:
        await hc.aclose()
