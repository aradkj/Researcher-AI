"""Wave 5.0.3 Benchmark V8 — Retry, Recovery, Exception Taxonomy & Counter Reconciliation."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from app.agents.nodes.claim_verification import make_claim_verification_node
from app.agents.nodes.common import ResearchGraphDeps
from app.agents.semantic_reasoning import SemanticReasoningEngine, classify_semantic_exception
from app.core.exceptions import (
    OllamaConnectionError,
    OllamaEmptyResponseError,
    OllamaHTTPError,
    OllamaInvalidResponseError,
    OllamaTimeoutError,
)
from app.integrations.ollama.client import OllamaClient
from app.integrations.search.providers import SearchResultItem


class _StubSearch:
    name = "duckduckgo"
    last_provider_used = "duckduckgo"
    last_attempts = [{"provider": "duckduckgo", "outcome": "ok"}]

    def is_configured(self) -> bool:
        return True

    async def search(self, q: str, max_results: int = 6) -> list[SearchResultItem]:
        return []


def _ok_json() -> dict[str, Any]:
    return {
        "model": "m",
        "message": {
            "content": json.dumps(
                {
                    "relationship": "supported",
                    "supporting_span": "PostgreSQL 16 uses WAL.",
                    "explanation": "Recovered.",
                }
            )
        },
    }


@pytest.mark.parametrize(
    ("exc", "exp_reason", "exp_retry"),
    [
        (OllamaConnectionError("down"), "connection_error", True),
        (OllamaTimeoutError("t", timeout_type="connect"), "connect_timeout", True),
        (OllamaTimeoutError("t", timeout_type="read"), "read_timeout", True),
        (OllamaTimeoutError("t", timeout_type="write"), "write_timeout", True),
        (OllamaTimeoutError("t", timeout_type="pool"), "pool_timeout", True),
        (OllamaHTTPError("400", http_status=400), "http_client_error", False),
        (OllamaHTTPError("401", http_status=401), "http_client_error", False),
        (OllamaHTTPError("404", http_status=404), "http_client_error", False),
        (OllamaHTTPError("429", http_status=429), "http_client_error", True),
        (OllamaHTTPError("500", http_status=500), "http_server_error", True),
        (OllamaHTTPError("503", http_status=503), "http_server_error", True),
        (OllamaEmptyResponseError("empty"), "empty_response", False),
        (OllamaInvalidResponseError("bad"), "invalid_json", False),
        (ValueError("bad"), "invalid_json", False),
        (RuntimeError("boom"), "unexpected_provider_error", False),
    ],
)
def test_v8_classify_semantic_exception_matrix(exc: BaseException, exp_reason: str, exp_retry: bool) -> None:
    reason, retryable = classify_semantic_exception(exc)
    assert reason == exp_reason
    assert retryable is exp_retry


@pytest.mark.asyncio
async def test_v8_retry_recovers_on_second_attempt_for_429_and_500() -> None:
    for status in (429, 500):
        attempts = {"n": 0}
        sleeps: list[float] = []

        async def _sleep(d: float, _s: list[float] = sleeps) -> None:
            _s.append(d)

        def _handler(req: httpx.Request, _a: dict[str, int] = attempts, _st: int = status) -> httpx.Response:
            _a["n"] += 1
            if _a["n"] == 1:
                return httpx.Response(_st, json={"error": "transient"})
            return httpx.Response(200, json=_ok_json())

        hc = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
        try:
            client = OllamaClient(base_url="http://127.0.0.1:11434", http_client=hc)
            engine = SemanticReasoningEngine(
                ollama=client,
                model_name="m",
                max_retries=1,
                retry_backoff_seconds=0.05,
                sleep_fn=_sleep,
            )
            ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}
            res = await engine.assess_pair(claim_id="r", claim_text="Uses WAL.", evidence_record=ev, use_llm=True)
            assert res.assessment_source == "hybrid_llm_validated"
            assert attempts["n"] == 2
            assert len(sleeps) == 1
        finally:
            await hc.aclose()


@pytest.mark.asyncio
async def test_v8_no_retry_on_404_and_cancellation_during_sleep() -> None:
    attempts = {"n": 0}

    def _404(req: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        return httpx.Response(404, json={"error": "not found"})

    hc = httpx.AsyncClient(transport=httpx.MockTransport(_404))
    try:
        engine = SemanticReasoningEngine(
            ollama=OllamaClient(base_url="http://127.0.0.1:11434", http_client=hc),
            model_name="m",
            max_retries=2,
        )
        ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}
        res = await engine.assess_pair(claim_id="404", claim_text="Uses WAL.", evidence_record=ev, use_llm=True)
        assert res.fallback_reason == "http_client_error"
        assert attempts["n"] == 1
    finally:
        await hc.aclose()

    # Cancellation during retry sleep propagates immediately
    async def _cancel_sleep(d: float) -> None:
        raise asyncio.CancelledError()

    hc2 = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(503, json={})))
    try:
        engine2 = SemanticReasoningEngine(
            ollama=OllamaClient(base_url="http://127.0.0.1:11434", http_client=hc2),
            model_name="m",
            max_retries=2,
            retry_backoff_seconds=1.0,
            sleep_fn=_cancel_sleep,
        )
        ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}
        with pytest.raises(asyncio.CancelledError):
            await engine2.assess_pair(claim_id="cs", claim_text="Uses WAL.", evidence_record=ev, use_llm=True)
    finally:
        await hc2.aclose()


@pytest.mark.asyncio
async def test_v8_mixed_failure_counter_reconciliation() -> None:
    calls = {"n": 0}

    def _mixed(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=_ok_json())

    hc = httpx.AsyncClient(transport=httpx.MockTransport(_mixed))
    try:
        deps = ResearchGraphDeps(
            ollama=OllamaClient(base_url="http://127.0.0.1:11434", http_client=hc),
            search_provider=_StubSearch(),  # type: ignore[arg-type]
            semantic_reasoning_enabled=True,
        )
        out = await make_claim_verification_node(deps)(
            {
                "findings": [{"finding_id": "f1", "claim": "PostgreSQL 16 uses WAL.", "evidence_ids": ["e1", "e2"], "source_url": ""}],
                "evidence_items": [
                    {"evidence_id": "e1", "source_id": "s1", "source_url": "https://s1.example/1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True},
                    {"evidence_id": "e2", "source_id": "s2", "source_url": "https://s2.example/2", "exact_excerpt": "PostgreSQL 16 uses WAL. Details.", "excerpt_verified": True},
                ],
                "model_name": "m",
            }  # type: ignore[typeddict-item]
        )
        sem = out["semantic_reasoning_summary"]
        assert sem["status"] == "completed_with_fallbacks"
        assert sem["connection_failures"] == 1
        assert sem["llm_assessed_count"] == 1
        assert sem["fallback_count"] == 1
        assert sem["pairs_assessed"] == 2
        assert sem["llm_assessed_count"] + sem["fallback_count"] == sem["pairs_assessed"]
    finally:
        await hc.aclose()
