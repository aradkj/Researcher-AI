"""Wave 5.0.4 Benchmark V9 — Complete Ollama Runtime Boundary, Health Diagnostics, Retry Recovery & Readiness.

82 numbered scenarios across explicit execution levels:
- `unit`: exception classification, ownership, backward compatibility
- `http_integration`: real `OllamaClient` + `httpx.MockTransport` for `chat`, `check_health_detailed`,
  `list_models`, `observe_running_models`, and `assess_runtime_readiness`
- `component`: complete retry/recovery/cancellation matrix in `SemanticReasoningEngine`
- `langgraph_integration`: full compiled `build_research_graph()` preserving failure taxonomy and counters
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from app.agents.graph import build_research_graph
from app.agents.nodes.claim_verification import make_claim_verification_node
from app.agents.nodes.common import ResearchGraphDeps
from app.agents.semantic_reasoning import SemanticReasoningEngine
from app.agents.tools.web_extractor import SourceMetadata
from app.core.exceptions import (
    ExternalServiceError,
    OllamaConnectionError,
    OllamaHTTPError,
    OllamaInvalidResponseError,
    OllamaProtocolError,
    OllamaTimeoutError,
    OllamaUnexpectedError,
)
from app.integrations.ollama.client import OllamaClient, _classify_httpx_exception
from app.integrations.search.providers import SearchResultItem


def _client(handler: Any) -> tuple[OllamaClient, httpx.AsyncClient]:
    hc = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OllamaClient(base_url="http://127.0.0.1:11434", timeout_seconds=5, http_client=hc), hc


def _ok_sem_json(span: str = "PostgreSQL 16 uses WAL.") -> dict[str, Any]:
    return {
        "model": "qwen3.5:9b",
        "message": {
            "content": json.dumps(
                {
                    "relationship": "supported",
                    "supporting_span": span,
                    "explanation": "Direct match.",
                }
            )
        },
    }


class _StubSearch:
    name = "duckduckgo"
    last_provider_used = "duckduckgo"
    last_attempts = [{"provider": "duckduckgo", "outcome": "ok"}]

    def is_configured(self) -> bool:
        return True

    async def search(self, q: str, max_results: int = 6) -> list[SearchResultItem]:
        return [SearchResultItem(title="A", url="https://a.example/1", snippet="s", provider="duckduckgo")]


# ---------------------------------------------------------------------------
# V9-01..V9-14: Precise HTTPX Exception Classification (`unit`)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case_id", "exc", "exp_type", "exp_code", "exp_retryable"),
    [
        ("01_connect_err", httpx.ConnectError("refused"), OllamaConnectionError, "connection_error", True),
        ("02_network_err", httpx.ReadError("reset"), OllamaConnectionError, "connection_error", True),
        ("03_connect_to", httpx.ConnectTimeout("ct"), OllamaTimeoutError, "connect_timeout", True),
        ("04_read_to", httpx.ReadTimeout("rt"), OllamaTimeoutError, "read_timeout", True),
        ("05_write_to", httpx.WriteTimeout("wt"), OllamaTimeoutError, "write_timeout", True),
        ("06_pool_to", httpx.PoolTimeout("pt"), OllamaTimeoutError, "pool_timeout", True),
        ("07_remote_proto", httpx.RemoteProtocolError("bad proto"), OllamaProtocolError, "protocol_error", False),
        ("08_decoding_err", httpx.DecodingError("bad gzip"), OllamaProtocolError, "protocol_error", False),
        ("09_too_many_redir", httpx.TooManyRedirects("loop"), OllamaProtocolError, "protocol_error", False),
        ("10_unsupported_proto", httpx.UnsupportedProtocol("ftp"), OllamaProtocolError, "protocol_error", False),
        ("11_invalid_url", httpx.InvalidURL("bad url"), OllamaProtocolError, "protocol_error", False),
        ("12_other_httpx", httpx.HTTPError("misc"), OllamaUnexpectedError, "unexpected_provider_error", False),
    ],
)
def test_v9_httpx_classification_01_to_12(
    case_id: str,
    exc: httpx.HTTPError,
    exp_type: type[ExternalServiceError],
    exp_code: str,
    exp_retryable: bool,
) -> None:
    typed = _classify_httpx_exception(exc, operation="chat", timeout=5.0, model="m")
    assert isinstance(typed, exp_type)
    assert isinstance(typed, ExternalServiceError)
    assert typed.error_code == exp_code
    assert typed.retryable is exp_retryable
    assert typed.service == "ollama"
    assert typed.details.get("operation") == "chat"


@pytest.mark.asyncio
async def test_v9_external_client_ownership_preserved_13_14() -> None:
    c, hc = _client(lambda req: httpx.Response(200, json={"version": "0.5.0"}))
    res = await c.check_health_detailed()
    assert res.reachable is True
    # 13: external client NOT closed after check_health_detailed
    assert hc.is_closed is False
    await c.observe_running_models()
    # 14: external client still NOT closed after observe_running_models
    assert hc.is_closed is False
    await hc.aclose()


# ---------------------------------------------------------------------------
# V9-15..V9-24: `check_health_detailed()` & `check_health()` (`http_integration`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "handler", "exp_ok", "exp_status"),
    [
        ("15_reachable", lambda r: httpx.Response(200, json={"version": "0.6.1"}), True, "reachable"),
        ("16_conn_refused", lambda r: (_ for _ in ()).throw(httpx.ConnectError("secret/path")), False, "connection_error"),
        ("17_conn_timeout", lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("ct")), False, "connect_timeout"),
        ("18_read_timeout", lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("rt")), False, "read_timeout"),
        ("19_http_503", lambda r: httpx.Response(503, text="down"), False, "http_server_error"),
        ("20_http_401", lambda r: httpx.Response(401, text="unauth"), False, "http_client_error"),
        ("21_invalid_json", lambda r: httpx.Response(200, text="{bad"), False, "invalid_response"),
        ("22_non_obj_json", lambda r: httpx.Response(200, json=[1, 2]), False, "invalid_response"),
        ("23_proto_err", lambda r: (_ for _ in ()).throw(httpx.RemoteProtocolError("bad")), False, "protocol_error"),
        ("24_unexpected", lambda r: (_ for _ in ()).throw(RuntimeError("internal secret")), False, "unexpected_provider_error"),
    ],
)
async def test_v9_health_checks_15_to_24(case_id: str, handler: Any, exp_ok: bool, exp_status: str) -> None:
    c, hc = _client(handler)
    try:
        res = await c.check_health_detailed()
        assert res.reachable is exp_ok
        assert res.status == exp_status
        assert "secret" not in res.message
        ok_legacy, _lat, msg_legacy = await c.check_health()
        assert ok_legacy is exp_ok
        assert msg_legacy is not None and "secret" not in msg_legacy
    finally:
        await hc.aclose()


# ---------------------------------------------------------------------------
# V9-25..V9-33: `list_models()` Integrity (`http_integration`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_v9_list_models_empty_vs_errors_25_to_33() -> None:
    # 25: genuine empty list returns []
    c_empty, h1 = _client(lambda r: httpx.Response(200, json={"models": []}))
    # 26: valid list skips malformed non-dict & nameless entries, preserves metadata
    c_mixed, h2 = _client(
        lambda r: httpx.Response(
            200,
            json={"models": ["bad", {"name": ""}, {"name": "qwen3.5:9b", "size": 123, "details": {"family": "qwen"}}]},
        )
    )
    # 27: missing `models` field raises OllamaInvalidResponseError
    c_missing, h3 = _client(lambda r: httpx.Response(200, json={"items": []}))
    # 28: invalid JSON raises OllamaInvalidResponseError
    c_badjson, h4 = _client(lambda r: httpx.Response(200, text="nope"))
    # 29: HTTP 500 raises OllamaHTTPError
    c_500, h5 = _client(lambda r: httpx.Response(500, text="err"))
    # 30: HTTP 404 raises OllamaHTTPError
    c_404, h6 = _client(lambda r: httpx.Response(404, text="nf"))
    # 31: ConnectError raises OllamaConnectionError
    c_conn, h7 = _client(lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")))
    # 32: ReadTimeout raises OllamaTimeoutError
    c_to, h8 = _client(lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("to")))
    # 33: RemoteProtocolError raises OllamaProtocolError (NOT ConnectionError)
    c_proto, h9 = _client(lambda r: (_ for _ in ()).throw(httpx.RemoteProtocolError("p")))
    try:
        assert await c_empty.list_models() == []
        m = await c_mixed.list_models()
        assert len(m) == 1 and m[0].name == "qwen3.5:9b" and m[0].size_bytes == 123 and m[0].family == "qwen"
        with pytest.raises(OllamaInvalidResponseError):
            await c_missing.list_models()
        with pytest.raises(OllamaInvalidResponseError):
            await c_badjson.list_models()
        with pytest.raises(OllamaHTTPError) as e500:
            await c_500.list_models()
        assert e500.value.http_status == 500
        with pytest.raises(OllamaHTTPError) as e404:
            await c_404.list_models()
        assert e404.value.http_status == 404
        with pytest.raises(OllamaConnectionError):
            await c_conn.list_models()
        with pytest.raises(OllamaTimeoutError):
            await c_to.list_models()
        with pytest.raises(OllamaProtocolError):
            await c_proto.list_models()
    finally:
        for h in (h1, h2, h3, h4, h5, h6, h7, h8, h9):
            await h.aclose()


# ---------------------------------------------------------------------------
# V9-34..V9-40: `observe_running_models()` (`http_integration`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_v9_running_models_observation_34_to_40() -> None:
    # 34: available with 0 models
    c0, h0 = _client(lambda r: httpx.Response(200, json={"models": []}))
    # 35: available with 1 model, missing VRAM/RAM/ctx stay None (never fabricated 0)
    c1, h1 = _client(lambda r: httpx.Response(200, json={"models": [{"name": "qwen3.5:9b"}]}))
    # 36: unavailable on ConnectError
    c2, h2 = _client(lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")))
    # 37: unavailable on ReadTimeout
    c3, h3 = _client(lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("to")))
    # 38: degraded on HTTP 503
    c4, h4 = _client(lambda r: httpx.Response(503, text="err"))
    # 39: invalid_response on bad JSON
    c5, h5 = _client(lambda r: httpx.Response(200, text="bad"))
    # 40: invalid_response on missing `models` list
    c6, h6 = _client(lambda r: httpx.Response(200, json={"running": []}))
    try:
        r0 = await c0.observe_running_models()
        assert r0.status == "available" and r0.models == []
        r1 = await c1.observe_running_models()
        assert r1.status == "available" and len(r1.models) == 1
        assert r1.models[0]["size_bytes"] is None
        assert r1.models[0]["size_vram_bytes"] is None
        assert r1.models[0]["context_length"] is None
        assert (await c2.observe_running_models()).status == "unavailable"
        assert (await c3.observe_running_models()).status == "unavailable"
        assert (await c4.observe_running_models()).status == "degraded"
        assert (await c5.observe_running_models()).status == "invalid_response"
        assert (await c6.observe_running_models()).status == "invalid_response"
    finally:
        for h in (h0, h1, h2, h3, h4, h5, h6):
            await h.aclose()


# ---------------------------------------------------------------------------
# V9-41..V9-48: Runtime Readiness Assessment (`http_integration`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "route_fn", "model", "probe", "exp_state", "exp_svc", "exp_inf_checked"),
    [
        ("41_svc_down", lambda p: (_ for _ in ()).throw(httpx.ConnectError("down")), "m", False, "service_unavailable", False, False),
        ("42_svc_ok_no_model", lambda p: httpx.Response(200, json={"version": "0.5", "models": []}), "", False, "service_available", True, False),
        ("43_model_missing", lambda p: httpx.Response(200, json={"version": "0.5", "models": []}), "m", False, "model_not_installed", True, False),
        ("44_model_avail_no_probe", lambda p: httpx.Response(200, json={"version": "0.5", "models": [{"name": "m"}]}), "m", False, "model_available", True, False),
        ("45_tags_malformed", lambda p: httpx.Response(200, json={"version": "0.5"}) if p == "/api/version" else httpx.Response(200, text="bad"), "m", False, "invalid_runtime_response", True, False),
        ("46_tags_500", lambda p: httpx.Response(200, json={"version": "0.5", "models": []}) if p != "/api/tags" else httpx.Response(500), "m", False, "unknown", True, False),
        ("47_inference_ready", lambda p: httpx.Response(200, json={"version": "0.5", "models": [{"name": "m"}], "message": {"content": "pong"}}), "m", True, "inference_ready", True, True),
        ("48_inference_failed", lambda p: httpx.Response(500) if p == "/api/chat" else httpx.Response(200, json={"version": "0.5", "models": [{"name": "m"}]}), "m", True, "inference_failed", True, True),
    ],
)
async def test_v9_runtime_readiness_41_to_48(
    case_id: str,
    route_fn: Any,
    model: str,
    probe: bool,
    exp_state: str,
    exp_svc: bool,
    exp_inf_checked: bool,
) -> None:
    calls: list[str] = []

    def _handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        return route_fn(req.url.path)

    c, hc = _client(_handler)
    try:
        res = await c.assess_runtime_readiness(model, probe_inference=probe)
        assert res.state == exp_state
        assert res.service_available is exp_svc
        assert res.inference_checked is exp_inf_checked
        if not probe:
            assert "/api/chat" not in calls
    finally:
        await hc.aclose()


# ---------------------------------------------------------------------------
# V9-49..V9-62: Complete Retry, Exhaustion & Cancellation Matrix (`component`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "first_exc", "exp_attempts"),
    [
        ("49_retry_conn_err", httpx.ConnectError("down"), 2),
        ("50_retry_conn_to", httpx.ConnectTimeout("ct"), 2),
        ("51_retry_read_to", httpx.ReadTimeout("rt"), 2),
        ("52_retry_write_to", httpx.WriteTimeout("wt"), 2),
        ("53_retry_pool_to", httpx.PoolTimeout("pt"), 2),
        ("54_retry_http_429", httpx.Response(429, json={}), 2),
        ("55_retry_http_500", httpx.Response(500, json={}), 2),
        ("56_retry_http_503", httpx.Response(503, json={}), 2),
    ],
)
async def test_v9_retry_recovers_all_retryable_categories_49_to_56(
    case_id: str,
    first_exc: Any,
    exp_attempts: int,
) -> None:
    n = {"calls": 0}
    sleeps: list[float] = []

    async def _sleep(d: float) -> None:
        sleeps.append(d)

    def _handler(req: httpx.Request) -> httpx.Response:
        n["calls"] += 1
        if n["calls"] == 1:
            if isinstance(first_exc, Exception):
                raise first_exc
            return first_exc
        return httpx.Response(200, json=_ok_sem_json())

    c, hc = _client(_handler)
    try:
        engine = SemanticReasoningEngine(
            ollama=c, model_name="m", max_retries=1, retry_backoff_seconds=0.01, sleep_fn=_sleep
        )
        ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}
        res = await engine.assess_pair(claim_id=case_id, claim_text="Uses WAL.", evidence_record=ev, use_llm=True)
        assert res.assessment_source == "hybrid_llm_validated"
        assert n["calls"] == exp_attempts
        assert len(sleeps) == 1
    finally:
        await hc.aclose()


@pytest.mark.asyncio
async def test_v9_retry_exhaustion_nonretryable_and_cancellation_57_to_62() -> None:
    ev = {"evidence_id": "e1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}

    async def _noop_sleep(d: float) -> None:
        return None

    # 57: exhausted retry budget (max_retries=2 -> 3 attempts, 1 fallback)
    cnt57 = {"n": 0}

    def _always_503(r: httpx.Request) -> httpx.Response:
        cnt57["n"] += 1
        return httpx.Response(503)

    c57, h57 = _client(_always_503)
    # 58: HTTP 400 never retries
    cnt58 = {"n": 0}
    c58, h58 = _client(lambda r: (cnt58.__setitem__("n", cnt58["n"] + 1) or httpx.Response(400)))
    # 59: HTTP 404 never retries
    cnt59 = {"n": 0}
    c59, h59 = _client(lambda r: (cnt59.__setitem__("n", cnt59["n"] + 1) or httpx.Response(404)))
    # 60: Invalid JSON never retries
    cnt60 = {"n": 0}
    c60, h60 = _client(lambda r: (cnt60.__setitem__("n", cnt60["n"] + 1) or httpx.Response(200, text="{bad")))
    # 61: Invalid schema never retries
    cnt61 = {"n": 0}
    c61, h61 = _client(lambda r: (cnt61.__setitem__("n", cnt61["n"] + 1) or httpx.Response(200, json={"model": "m", "message": {"content": '{"bad":1}'}})))
    # 62: Cancellation during backoff sleep propagates
    async def _cancel_sleep(d: float) -> None:
        raise asyncio.CancelledError()

    c62, h62 = _client(lambda r: httpx.Response(503))
    try:
        r57 = await SemanticReasoningEngine(ollama=c57, model_name="m", max_retries=2, sleep_fn=_noop_sleep).assess_pair(claim_id="57", claim_text="WAL", evidence_record=ev, use_llm=True)
        assert r57.fallback_reason == "http_server_error" and cnt57["n"] == 3
        await SemanticReasoningEngine(ollama=c58, model_name="m", max_retries=2, sleep_fn=_noop_sleep).assess_pair(claim_id="58", claim_text="WAL", evidence_record=ev, use_llm=True)
        assert cnt58["n"] == 1
        await SemanticReasoningEngine(ollama=c59, model_name="m", max_retries=2, sleep_fn=_noop_sleep).assess_pair(claim_id="59", claim_text="WAL", evidence_record=ev, use_llm=True)
        assert cnt59["n"] == 1
        await SemanticReasoningEngine(ollama=c60, model_name="m", max_retries=2, sleep_fn=_noop_sleep).assess_pair(claim_id="60", claim_text="WAL", evidence_record=ev, use_llm=True)
        assert cnt60["n"] == 1
        await SemanticReasoningEngine(ollama=c61, model_name="m", max_retries=2, sleep_fn=_noop_sleep).assess_pair(claim_id="61", claim_text="WAL", evidence_record=ev, use_llm=True)
        assert cnt61["n"] == 1
        with pytest.raises(asyncio.CancelledError):
            await SemanticReasoningEngine(ollama=c62, model_name="m", max_retries=2, retry_backoff_seconds=1.0, sleep_fn=_cancel_sleep).assess_pair(claim_id="62", claim_text="WAL", evidence_record=ev, use_llm=True)
    finally:
        for h in (h57, h58, h59, h60, h61, h62):
            await h.aclose()


# ---------------------------------------------------------------------------
# V9-63..V9-82: Accounting Integrity & Full Graph Propagation (`langgraph_integration`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_v9_full_graph_protocol_error_and_accounting_63_to_82() -> None:
    def _graph_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        prompt = body["messages"][-1]["content"]
        if "UNTRUSTED_EVIDENCE_EXCERPT_" in prompt:
            raise httpx.RemoteProtocolError("server disconnected")
        if "decompose it" in prompt:
            data: dict[str, Any] = {"title": "V9", "normalized_question": "Does PostgreSQL 16 use WAL?", "objective": "Verify", "key_concepts": ["WAL"], "subquestions": ["Q?"]}
        elif "web research plan" in prompt:
            data = {"methodology": "Review", "planned_queries": ["PG WAL"], "quality_criteria": []}
        elif "Extract concrete, verifiable findings" in prompt:
            data = {"findings": [{"subquestion": "Q?", "claim": "PostgreSQL 16 uses WAL.", "evidence_excerpt": "PostgreSQL 16 uses WAL.", "source_url": "https://a.example/1", "claim_type": "fact", "confidence": 0.9}], "source_summaries": {}}
        elif "Critically evaluate" in prompt:
            data = {"contradictions": [], "gaps": [], "limitations": [], "follow_up_queries": [], "confidence_level": "high", "confidence_score": 0.85, "needs_more_research": False}
        else:
            data = {"executive_summary": "PostgreSQL 16 uses WAL.", "synthesis_notes": "", "key_takeaways": []}
        return httpx.Response(200, json={"model": "m", "message": {"content": json.dumps(data)}})

    async def _fetch(url: str, **kwargs: Any) -> SourceMetadata:
        return SourceMetadata(extracted_text="PostgreSQL 16 uses WAL.", final_url=url, canonical_url=url, http_status=200, content_type="text/html")

    hc = httpx.AsyncClient(transport=httpx.MockTransport(_graph_handler))
    try:
        deps = ResearchGraphDeps(
            ollama=OllamaClient(base_url="http://127.0.0.1:11434", http_client=hc),
            search_provider=_StubSearch(),  # type: ignore[arg-type]
            resolve_dns_for_fetch=False,
            semantic_reasoning_enabled=True,
        )
        with patch("app.agents.graph.fetch_and_extract_source_metadata", side_effect=_fetch):
            out = await build_research_graph(deps).ainvoke({"task_id": "v9-proto", "raw_question": "Does PostgreSQL 16 use WAL?", "model_name": "m", "max_iterations": 1, "max_searches": 2, "max_sources": 4})
        sem = out["report_json"]["semantic_reasoning_summary"]
        assert sem["status"] == "failed"
        assert sem["connection_failures"] == 0
        assert sem["unexpected_provider_failures"] == 1
        assert sem["llm_assessed_count"] == 0
        assert sem["fallback_count"] == 1
        assert sem["assessments"][0]["fallback_reason"] == "protocol_error"
    finally:
        await hc.aclose()

    # Verify retries do NOT inflate semantic accounting counters
    calls = {"n": 0}

    def _retry_once(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("rt")
        return httpx.Response(200, json=_ok_sem_json())

    hc2 = httpx.AsyncClient(transport=httpx.MockTransport(_retry_once))
    try:
        engine = SemanticReasoningEngine(ollama=OllamaClient(base_url="http://127.0.0.1:11434", http_client=hc2), model_name="m", max_retries=1)
        deps2 = ResearchGraphDeps(ollama=OllamaClient(base_url="http://127.0.0.1:11434", http_client=hc2), search_provider=_StubSearch(), semantic_engine=engine, semantic_reasoning_enabled=True)  # type: ignore[arg-type]
        node_out = await make_claim_verification_node(deps2)(
            {
                "findings": [{"finding_id": "f1", "claim": "PostgreSQL 16 uses WAL.", "evidence_ids": ["e1"], "source_url": ""}],
                "evidence_items": [{"evidence_id": "e1", "source_id": "s1", "source_url": "https://s1.example/1", "exact_excerpt": "PostgreSQL 16 uses WAL.", "excerpt_verified": True}],
                "model_name": "m",
            }  # type: ignore[typeddict-item]
        )
        s2 = node_out["semantic_reasoning_summary"]
        assert calls["n"] == 2
        assert s2["pairs_assessed"] == 1
        assert s2["llm_attempted_count"] == 1
        assert s2["llm_assessed_count"] == 1
        assert s2["fallback_count"] == 0
    finally:
        await hc2.aclose()
