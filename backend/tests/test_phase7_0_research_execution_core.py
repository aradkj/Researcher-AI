"""Phase 7.0 — Research Execution & Search Reliability Core Test Suite."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from app.agents.graph import build_research_graph
from app.agents.nodes.common import ResearchGraphDeps
from app.agents.nodes.search import make_search_node
from app.agents.nodes.source_collection import make_source_collection_node
from app.agents.tools.web_extractor import SourceMetadata
from app.integrations.search.providers import (
    BraveSearchProvider,
    DuckDuckGoSearchProvider,
    FallbackSearchProvider,
    ProviderRateLimiter,
    SearchAuthError,
    SearchProvider,
    SearchResultItem,
    SearchTransientError,
    TavilySearchProvider,
    UnconfiguredSearchProvider,
    _parse_retry_after,
    _simplify_query,
)


class _StubProvider(SearchProvider):
    def __init__(self, name: str, result: list[SearchResultItem] | Exception, *, configured: bool = True) -> None:
        self.name = name
        self._result = result
        self._configured = configured
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.calls += 1
        if isinstance(self._result, BaseException):
            raise self._result
        return list(self._result[:max_results])


# ---------------------------------------------------------------------------
# A. Retry-After Parsing & Provider Capabilities
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        ("0", 0.0),
        ("2.5", 2.5),
        ("120", 60.0),
        ("-5", None),
        ("Wed, 21 Oct 2015 07:28:00 GMT", None),
    ],
)
def test_p7_parse_retry_after(raw: str | None, expected: float | None) -> None:
    assert _parse_retry_after(raw) == expected


def test_p7_provider_capabilities_metadata() -> None:
    assert DuckDuckGoSearchProvider().capabilities().configured is True
    assert DuckDuckGoSearchProvider().capabilities().requires_api_key is False
    assert TavilySearchProvider("").capabilities().configured is False
    assert TavilySearchProvider("tvly-test").capabilities().configured is True
    assert BraveSearchProvider("").capabilities().configured is False
    assert BraveSearchProvider("BSA-test").capabilities().configured is True
    assert UnconfiguredSearchProvider().capabilities().configured is False
    fb = FallbackSearchProvider([TavilySearchProvider("k"), DuckDuckGoSearchProvider()])
    assert fb.capabilities().fallback_available is True


# ---------------------------------------------------------------------------
# B. ProviderRateLimiter Concurrency & Cancellation Safety
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p7_rate_limiter_enforces_max_concurrency() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, min_interval_seconds=0.0)
    active = 0
    peak = 0

    async def _worker() -> None:
        nonlocal active, peak
        sem = await limiter.acquire_slot("ddg")
        try:
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
        finally:
            active -= 1
            sem.release()

    await asyncio.gather(_worker(), _worker(), _worker())
    assert peak == 1


@pytest.mark.asyncio
async def test_p7_rate_limiter_releases_slot_on_cancel_during_interval_wait() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, min_interval_seconds=10.0)
    sem1 = await limiter.acquire_slot("p")
    sem1.release()
    task = asyncio.create_task(limiter.acquire_slot("p"))
    await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # Slot must still be acquirable after cancellation
    limiter._min_interval_seconds = 0.0
    sem2 = await limiter.acquire_slot("p")
    sem2.release()


# ---------------------------------------------------------------------------
# C. DuckDuckGo, Tavily, Brave Exact Failure & Retry-After Semantics
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [403, 429, 500, 503])
async def test_p7_ddg_compact_retry_transient_raises_instead_of_false_empty(status_code: int) -> None:
    calls = {"n": 0}

    def _handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, text="<html><body>No results</body></html>")
        return httpx.Response(status_code, headers={"retry-after": "3"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as hc:
        prov = DuckDuckGoSearchProvider(client=hc)
        with pytest.raises(SearchTransientError) as ei:
            await prov.search("verbose query that triggers compact retry for testing")
        assert ei.value.http_status == status_code
        assert ei.value.retry_after_seconds == 3.0
        assert calls["n"] == 2


@pytest.mark.asyncio
async def test_p7_tavily_invalid_json_and_auth_error_preserve_semantics() -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="{bad"))) as hc:
        with pytest.raises(SearchTransientError):
            await TavilySearchProvider("tvly-secret-123456", client=hc).search("test")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(429, headers={"retry-after": "7"}))
    ) as hc:
        with pytest.raises(SearchTransientError) as ei:
            await TavilySearchProvider("tvly-secret-123456", client=hc).search("test")
        assert ei.value.http_status == 429
        assert ei.value.retry_after_seconds == 7.0

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(401))) as hc:
        with pytest.raises(SearchAuthError) as ea:
            await TavilySearchProvider("tvly-secret-123456", client=hc).search("test")
        assert ea.value.http_status == 401
        assert "tvly-secret-123456" not in ea.value.message


@pytest.mark.asyncio
async def test_p7_brave_invalid_json_and_429_retry_after() -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="nope"))) as hc:
        with pytest.raises(SearchTransientError):
            await BraveSearchProvider("BSA-secret-123456", client=hc).search("test")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(429, headers={"retry-after": "12"}))
    ) as hc:
        with pytest.raises(SearchTransientError) as ei:
            await BraveSearchProvider("BSA-secret-123456", client=hc).search("test")
        assert ei.value.http_status == 429
        assert ei.value.retry_after_seconds == 12.0


def test_p7_persian_simplify_preserves_technical_tokens() -> None:
    s = _simplify_query("مزایای استفاده از PostgreSQL 16 و WAL در سیستم‌های توزیع‌شده چیست؟")
    assert "PostgreSQL" in s
    assert "16" in s
    assert "WAL" in s


# ---------------------------------------------------------------------------
# D. FallbackSearchProvider Diagnostics, Precedence & Rate Limiter
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p7_fallback_records_duration_and_uses_rate_limiter() -> None:
    p1 = _StubProvider("tavily", SearchTransientError("503", http_status=503))
    p2 = _StubProvider(
        "duckduckgo",
        [SearchResultItem(title="OK", url="https://postgresql.org/docs/16/", snippet="s", provider="duckduckgo")],
    )
    fb = FallbackSearchProvider([p1, p2], rate_limiter=ProviderRateLimiter(max_concurrency=1))
    res = await fb.search("pg")
    assert len(res) == 1
    assert fb.last_provider_used == "duckduckgo"
    assert [a["outcome"] for a in fb.last_attempts] == ["transient_error", "ok"]
    assert all("duration_ms" in a for a in fb.last_attempt_durations_ms)


@pytest.mark.asyncio
async def test_p7_fallback_empty_then_transient_raises() -> None:
    p1 = _StubProvider("tavily", [])
    p2 = _StubProvider("duckduckgo", SearchTransientError("timeout"))
    fb = FallbackSearchProvider([p1, p2], fallback_on_empty=True)
    with pytest.raises(SearchTransientError):
        await fb.search("q")


@pytest.mark.asyncio
async def test_p7_fallback_auth_error_immediate_no_secondary_call() -> None:
    p1 = _StubProvider("tavily", SearchAuthError("bad key", http_status=401))
    p2 = _StubProvider("duckduckgo", [SearchResultItem(title="x", url="https://a.example/1", snippet="", provider="duckduckgo")])
    fb = FallbackSearchProvider([p1, p2])
    with pytest.raises(SearchAuthError):
        await fb.search("q")
    assert p2.calls == 0


# ---------------------------------------------------------------------------
# E. Search Node Execution Diagnostics & Query Lifecycle
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p7_search_node_diagnostics_budget_and_provenance() -> None:
    p = _StubProvider(
        "duckduckgo",
        [SearchResultItem(title="PG", url="https://postgresql.org/docs/16/wal.html", snippet="wal", provider="duckduckgo")],
    )
    deps = ResearchGraphDeps(ollama=SimpleNamespace(), search_provider=p, resolve_dns_for_fetch=False)  # type: ignore[arg-type]
    out = await make_search_node(deps)(
        {
            "raw_question": "PostgreSQL 16 WAL?",
            "research_plan": {"planned_queries": ["q1", "q2", "q3"]},
            "pending_queries": ["q1", "q2", "q3"],
            "pending_query_metadata": [{"query": "q1", "source_stage": "research_planning"}],
            "max_searches": 2,
        }  # type: ignore[typeddict-item]
    )
    diag = out["execution_diagnostics"]["search"]
    assert diag["planned_count"] == 3
    assert diag["executed_count"] == 2
    assert diag["ok_count"] == 2
    assert diag["skipped_count"] == 1
    assert diag["skipped_queries"] == ["q3"]
    assert diag["duplicate_hits_skipped"] == 1
    assert diag["partial_execution"] is True
    assert diag["coverage_complete"] is False
    assert out["raw_search_results"][0]["matched_queries"] == ["q1", "q2"]


@pytest.mark.asyncio
async def test_p7_search_node_tracks_fallback_used_count() -> None:
    p1 = _StubProvider("tavily", SearchTransientError("503", http_status=503))
    p2 = _StubProvider(
        "duckduckgo",
        [SearchResultItem(title="PG", url="https://postgresql.org/docs/16/", snippet="s", provider="duckduckgo")],
    )
    fb = FallbackSearchProvider([p1, p2])
    deps = ResearchGraphDeps(ollama=SimpleNamespace(), search_provider=fb, resolve_dns_for_fetch=False)  # type: ignore[arg-type]
    out = await make_search_node(deps)(
        {"raw_question": "PG", "pending_queries": ["PG"], "max_searches": 2}  # type: ignore[typeddict-item]
    )
    assert out["execution_diagnostics"]["search"]["fallback_used_count"] == 1
    assert out["executed_query_metadata"][0]["actual_provider"] == "duckduckgo"


@pytest.mark.asyncio
async def test_p7_search_node_records_error_outcome_and_sanitizes_secret() -> None:
    p = _StubProvider("tavily", SearchTransientError("failed with api_key=SECRET123456"))
    deps = ResearchGraphDeps(ollama=SimpleNamespace(), search_provider=p, resolve_dns_for_fetch=False)  # type: ignore[arg-type]
    out = await make_search_node(deps)(
        {"raw_question": "PG", "pending_queries": ["PG"], "max_searches": 2}  # type: ignore[typeddict-item]
    )
    assert out["execution_diagnostics"]["search"]["failed_count"] == 1
    assert "SECRET123456" not in out["search_errors"][0]


# ---------------------------------------------------------------------------
# F. Source Collection Diagnostics, Isolation & Security
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p7_source_collection_diagnostics_ssrf_and_fetcher_error_isolation() -> None:
    async def _fetcher(url: str, **kwargs: Any) -> SourceMetadata:
        if "boom.example" in url:
            raise RuntimeError("boom api_key=MYSECRETKEY")
        return SourceMetadata(
            extracted_text="PostgreSQL 16 uses WAL.",
            final_url=url,
            canonical_url=url,
            http_status=200,
            content_type="text/html",
        )

    deps = ResearchGraphDeps(
        ollama=SimpleNamespace(),  # type: ignore[arg-type]
        search_provider=_StubProvider("duckduckgo", []),
        resolve_dns_for_fetch=False,
    )
    out = await make_source_collection_node(deps, fetch_metadata_fn=_fetcher)(
        {
            "raw_search_results": [
                {"url": "http://127.0.0.1/secret", "title": "SSRF", "snippet": "s", "provider": "duckduckgo"},
                {"url": "https://boom.example/page", "title": "Boom", "snippet": "s", "provider": "duckduckgo"},
                {"url": "https://good.example/1", "title": "Good", "snippet": "s", "provider": "duckduckgo"},
                {"url": "https://good.example/1", "title": "Dup", "snippet": "s", "provider": "duckduckgo"},
                {"url": "https://extra.example/2", "title": "Extra", "snippet": "s", "provider": "duckduckgo"},
            ],
            "max_sources": 4,
        }  # type: ignore[typeddict-item]
    )
    diag = out["execution_diagnostics"]["source_collection"]
    assert diag["blocked_count"] == 1
    assert diag["fetch_failed_count"] == 1
    assert diag["fetched_count"] == 2
    assert diag["duplicate_sources_skipped"] == 1
    assert diag["skipped_budget_count"] == 0
    assert diag["partial_acquisition"] is True
    for src in out["sources"]:
        assert "MYSECRETKEY" not in str(src.get("error_reason") or "")


# ---------------------------------------------------------------------------
# G. Full Compiled LangGraph Integration
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p7_full_graph_propagates_execution_diagnostics() -> None:
    class _StubOllama:
        async def chat(self, model: str, messages: list[dict[str, str]], **kwargs: Any) -> Any:
            p = messages[-1]["content"]
            if "decompose it" in p:
                d: dict[str, Any] = {
                    "title": "P7",
                    "normalized_question": "Does PostgreSQL 16 use WAL?",
                    "objective": "Verify WAL.",
                    "key_concepts": ["PostgreSQL", "WAL"],
                    "subquestions": ["Does PostgreSQL 16 use WAL?"],
                }
            elif "web research plan" in p:
                d = {"methodology": "Review", "planned_queries": ["PostgreSQL 16 WAL"], "quality_criteria": []}
            elif "Extract concrete, verifiable findings" in p:
                d = {
                    "findings": [
                        {
                            "subquestion": "Q",
                            "claim": "PostgreSQL 16 uses WAL.",
                            "evidence_excerpt": "PostgreSQL 16 uses WAL.",
                            "source_url": "https://postgresql.org/docs/16/wal.html",
                            "claim_type": "fact",
                            "confidence": 0.9,
                        }
                    ],
                    "source_summaries": {},
                }
            elif "Critically evaluate" in p:
                d = {
                    "contradictions": [],
                    "gaps": [],
                    "limitations": [],
                    "follow_up_queries": [],
                    "confidence_level": "high",
                    "confidence_score": 0.85,
                    "needs_more_research": False,
                }
            else:
                d = {"executive_summary": "PostgreSQL 16 uses WAL.", "synthesis_notes": "", "key_takeaways": []}
            return SimpleNamespace(model=model, content=json.dumps(d))

    async def _fetch(url: str, **kwargs: Any) -> SourceMetadata:
        return SourceMetadata(
            extracted_text="PostgreSQL 16 uses WAL.",
            final_url=url,
            canonical_url=url,
            http_status=200,
            content_type="text/html",
        )

    p = _StubProvider(
        "duckduckgo",
        [SearchResultItem(title="PG", url="https://postgresql.org/docs/16/wal.html", snippet="wal", provider="duckduckgo")],
    )
    deps = ResearchGraphDeps(ollama=_StubOllama(), search_provider=p, resolve_dns_for_fetch=False)  # type: ignore[arg-type]
    with patch("app.agents.graph.fetch_and_extract_source_metadata", side_effect=_fetch):
        out = await build_research_graph(deps).ainvoke(
            {
                "task_id": "p7-full",
                "raw_question": "Does PostgreSQL 16 use WAL?",
                "model_name": "m",
                "max_iterations": 1,
                "max_searches": 2,
                "max_sources": 4,
            }
        )
    assert out["execution_diagnostics"]["search"]["ok_count"] == 1
    assert out["execution_diagnostics"]["source_collection"]["fetched_count"] == 1
    assert out["stop_reason"] == "sufficient_evidence"
