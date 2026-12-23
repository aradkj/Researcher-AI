"""Phase 7.0.2 — Search execution integrity, task-scoped limiter metrics & diagnostics schema tests."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from app.agents.graph import ResearchGraphDeps, build_research_graph
from app.agents.nodes.report_generation import make_completion_node
from app.agents.nodes.search import make_search_node
from app.agents.nodes.source_collection import make_source_collection_node
from app.agents.tools.web_extractor import SourceMetadata
from app.core.exceptions import SecurityViolationError
from app.core.security import canonicalize_url, validate_external_url
from app.db.models import ResearchSession, ResearchTask
from app.db.session import db_session
from app.integrations.search.providers import (
    FallbackSearchProvider,
    ProviderRateLimiter,
    SearchProvider,
    SearchResultItem,
    SearchTransientError,
    build_search_provider,
)
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskDetailOut
from app.services.research_service import (
    _persist_terminal_state,
    create_research_task,
)


class _FakeProvider(SearchProvider):
    def __init__(
        self,
        name: str,
        outcomes: list[list[SearchResultItem] | Exception],
        *,
        configured: bool = True,
    ) -> None:
        self.name = name
        self._outcomes = list(outcomes)
        self._configured = configured
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.calls += 1
        idx = min(self.calls - 1, len(self._outcomes) - 1)
        out = self._outcomes[idx]
        if isinstance(out, Exception):
            raise out
        return out


class _StubOllama:
    async def chat(self, *args: Any, **kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(content="{}", model="stub", duration_ms=1)


def _item(url: str, provider: str = "fake", title: str = "Title") -> SearchResultItem:
    return SearchResultItem(title=title, url=url, snippet="snip", provider=provider)


async def _ok_fetch(url: str, **_: Any) -> SourceMetadata:
    return SourceMetadata(
        extracted_text=f"Body for {url}",
        final_url=url,
        canonical_url=url,
        http_status=200,
        content_type="text/html",
    )


# ---------------------------------------------------------------------------
# Workstream A — P7.1-AUD-01: Duplicate Detection After Budget Exhaustion
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p702_duplicate_after_budget_exhaustion_not_double_counted() -> None:
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=_FakeProvider("duckduckgo", [[]]),
        resolve_dns_for_fetch=False,
    )
    node = make_source_collection_node(deps, fetch_metadata_fn=_ok_fetch)
    out = await node(
        {
            "max_sources": 1,
            "raw_search_results": [
                {"url": "https://example.com/a", "title": "A"},
                {"url": "https://example.com/over", "title": "Over 1"},
                {"url": "https://example.com/over", "title": "Over 2 (dup)"},
                {"url": "https://EXAMPLE.COM/over/?utm_source=x#frag", "title": "Over 3 (canon dup)"},
            ],
        }
    )
    sc = out["execution_diagnostics"]["source_collection"]
    assert sc["raw_results_count"] == 4
    assert sc["active_sources_count"] == 1
    assert sc["skipped_budget_count"] == 1
    assert sc["duplicate_sources_skipped"] == 2
    assert sc["unique_candidates_count"] == 2
    assert sc["partial_acquisition"] is True


@pytest.mark.asyncio
async def test_p702_ssrf_blocked_after_budget_exhaustion_classified_as_blocked_not_budget() -> None:
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=_FakeProvider("duckduckgo", [[]]),
        resolve_dns_for_fetch=False,
    )
    node = make_source_collection_node(deps, fetch_metadata_fn=_ok_fetch)
    out = await node(
        {
            "max_sources": 1,
            "raw_search_results": [
                {"url": "https://example.com/ok", "title": "OK"},
                {"url": "http://127.0.0.1/admin", "title": "Loopback"},
                {"url": "http://127.0.0.1/admin", "title": "Loopback dup"},
                {"url": "https://example.com/second", "title": "Second"},
            ],
        }
    )
    sc = out["execution_diagnostics"]["source_collection"]
    assert sc["active_sources_count"] == 1
    assert sc["blocked_count"] == 1
    assert sc["skipped_budget_count"] == 1
    assert sc["duplicate_sources_skipped"] == 1


@pytest.mark.asyncio
async def test_p702_source_collection_extraction_succeeded_count_reconciles() -> None:
    async def mixed_fetch(url: str, **_: Any) -> SourceMetadata:
        if "fail" in url:
            raise RuntimeError("boom")
        if "empty" in url:
            return SourceMetadata(
                extracted_text="",
                final_url=url,
                canonical_url=url,
                http_status=200,
                content_type="text/html",
            )
        return await _ok_fetch(url)

    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=_FakeProvider("duckduckgo", [[]]),
        resolve_dns_for_fetch=False,
    )
    node = make_source_collection_node(deps, fetch_metadata_fn=mixed_fetch)
    out = await node(
        {
            "max_sources": 5,
            "raw_search_results": [
                {"url": "https://example.com/good", "title": "Good"},
                {"url": "https://example.com/fail", "title": "Fail"},
                {"url": "https://example.com/empty", "title": "Empty"},
            ],
        }
    )
    sc = out["execution_diagnostics"]["source_collection"]
    assert sc["retrieval_attempts"] == 3
    assert sc["fetched_count"] == 1
    assert sc["extraction_succeeded_count"] == 1
    assert sc["fetch_failed_count"] == 1
    assert sc["active_sources_count"] == 3


@pytest.mark.asyncio
async def test_p702_multi_provider_attribution_preserved_on_canonical_dedup() -> None:
    p1 = _FakeProvider("tavily", [[_item("https://example.com/shared?utm_campaign=1", "tavily")]])
    p2 = _FakeProvider("duckduckgo", [[_item("https://EXAMPLE.COM/shared/#top", "duckduckgo")]])
    deps1 = ResearchGraphDeps(ollama=_StubOllama(), search_provider=p1)  # type: ignore[arg-type]
    out1 = await make_search_node(deps1)(
        {
            "raw_question": "Q",
            "research_plan": {"planned_queries": ["q1"]},
            "pending_queries": ["q1"],
            "max_searches": 5,
        }
    )
    deps2 = ResearchGraphDeps(ollama=_StubOllama(), search_provider=p2)  # type: ignore[arg-type]
    out2 = await make_search_node(deps2)(
        {
            **out1,
            "raw_question": "Q",
            "research_plan": {"planned_queries": ["q1"]},
            "pending_queries": ["q2"],
            "pending_query_metadata": [{"query": "q2", "source_stage": "evidence_evaluation"}],
            "max_searches": 5,
        }
    )
    assert len(out2["raw_search_results"]) == 1
    rec = out2["raw_search_results"][0]
    assert set(rec["matched_queries"]) == {"q1", "q2"}
    assert set(rec["matched_providers"]) == {"tavily", "duckduckgo"}
    assert out2["execution_diagnostics"]["search"]["duplicate_hits_skipped"] == 1


# ---------------------------------------------------------------------------
# Workstream E — P7.1-AUD-04: Invalid vs Blocked URL Classification
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p702_invalid_url_never_increments_blocked_count() -> None:
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=_FakeProvider("duckduckgo", [[]]),
        resolve_dns_for_fetch=False,
    )
    node = make_source_collection_node(deps, fetch_metadata_fn=_ok_fetch)
    out = await node(
        {
            "max_sources": 5,
            "raw_search_results": [
                {"url": "", "title": "Empty"},
                {"url": "   ", "title": "Whitespace"},
                {"url": "ftp://example.com/file", "title": "Bad scheme"},
                {"url": "javascript:alert(1)", "title": "JS scheme"},
                {"url": "https://user:pass@example.com/secret", "title": "Creds"},
                {"url": "http://127.0.0.1/private", "title": "SSRF IPv4"},
                {"url": "http://[::1]/private", "title": "SSRF IPv6"},
                {"url": "https://example.com/valid", "title": "Valid"},
            ],
        }
    )
    sc = out["execution_diagnostics"]["source_collection"]
    # 5 invalid (empty, whitespace, ftp, javascript, creds)
    assert sc["invalid_candidates_count"] == 5
    # 2 blocked (IPv4 loopback, IPv6 loopback)
    assert sc["blocked_count"] == 2
    assert sc["active_sources_count"] == 1
    assert sc["fetched_count"] == 1
    assert sc["invalid_candidates_count"] + sc["blocked_count"] + sc["active_sources_count"] == 8


def test_p702_canonicalize_hostname_casing_default_port_and_fragment() -> None:
    a = canonicalize_url("HTTPS://Example.COM:443/path/#section")
    b = canonicalize_url("https://example.com/path/")
    assert a == b


def test_p702_canonicalize_strips_tracking_preserves_meaningful_params() -> None:
    a = canonicalize_url("https://example.com/page?utm_source=x&id=42&fbclid=abc")
    b = canonicalize_url("https://example.com/page?id=42")
    assert a == b


def test_p702_canonicalize_preserves_distinct_repeated_query_params() -> None:
    a = canonicalize_url("https://example.com/search?tag=a&tag=b")
    b = canonicalize_url("https://example.com/search?tag=a")
    assert a != b


def test_p702_canonicalize_idn_domain() -> None:
    res = canonicalize_url("https://مثال.إختبار/page")
    assert "xn--" in res


def test_p702_canonicalize_ipv6_literal() -> None:
    assert "[::1]" in canonicalize_url("http://[::1]:8080/test")


def test_p702_canonicalize_rejects_control_chars() -> None:
    with pytest.raises(SecurityViolationError):
        canonicalize_url("https://example.com/\nfoo")


def test_p702_canonicalize_rejects_invalid_scheme() -> None:
    with pytest.raises(SecurityViolationError):
        canonicalize_url("file:///etc/passwd")


def test_p702_validate_external_url_blocks_ipv4_mapped_ipv6() -> None:
    with pytest.raises(SecurityViolationError):
        validate_external_url("http://[::ffff:127.0.0.1]/secret", resolve_dns=False)


# ---------------------------------------------------------------------------
# Workstream B — P7.1-AUD-03: Task-Scoped Rate Limiter Metrics
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p702_task_scoped_metrics_isolated_across_concurrent_same_provider() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, max_wait_seconds=2.0)

    async def run_task(tid: str, count: int) -> dict[str, Any]:
        for _ in range(count):
            s = await limiter.acquire_slot("duckduckgo", task_id=tid)
            try:
                await asyncio.sleep(0.01)
            finally:
                limiter.release_slot("duckduckgo", s, task_id=tid)
        return limiter.finalize_task_metrics(tid)

    m1, m2 = await asyncio.gather(run_task("task-1", 2), run_task("task-2", 3))
    assert m1["scope"] == "task"
    assert m1["task_id"] == "task-1"
    assert m1["providers"]["duckduckgo"]["acquired_count"] == 2
    assert m1["providers"]["duckduckgo"]["released_count"] == 2
    assert m2["providers"]["duckduckgo"]["acquired_count"] == 3
    assert m2["providers"]["duckduckgo"]["released_count"] == 3
    # Shared global state reflects combined 5 acquisitions, while task metrics are cleaned up
    assert limiter.diagnostics()["providers"]["duckduckgo"]["acquired_count"] == 5
    assert limiter.diagnostics()["tracked_tasks"] == 0


@pytest.mark.asyncio
async def test_p702_task_scoped_metrics_isolated_across_different_providers() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, max_wait_seconds=2.0)
    sa = await limiter.acquire_slot("tavily", task_id="ta")
    sb = await limiter.acquire_slot("brave", task_id="tb")
    limiter.release_slot("tavily", sa, task_id="ta")
    limiter.release_slot("brave", sb, task_id="tb")

    da = limiter.task_diagnostics("ta")
    db = limiter.task_diagnostics("tb")
    assert list(da["providers"].keys()) == ["tavily"]
    assert list(db["providers"].keys()) == ["brave"]


@pytest.mark.asyncio
async def test_p702_task_scoped_cancel_counted_only_on_cancelled_task() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, max_wait_seconds=2.0)
    s_holder = await limiter.acquire_slot("tavily", task_id="holder")
    waiter = asyncio.create_task(limiter.acquire_slot("tavily", task_id="victim"))
    await asyncio.sleep(0.01)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    limiter.release_slot("tavily", s_holder, task_id="holder")

    dh = limiter.finalize_task_metrics("holder")
    dv = limiter.finalize_task_metrics("victim")
    assert dh["providers"]["tavily"]["cancelled_count"] == 0
    assert dv["providers"]["tavily"]["cancelled_count"] == 1
    assert dv["providers"]["tavily"]["acquired_count"] == 0


@pytest.mark.asyncio
async def test_p702_retry_wait_kept_separate_from_limiter_wait() -> None:
    fake_now = [100.0]

    def clock() -> float:
        return fake_now[0]

    async def fake_sleep(d: float) -> None:
        fake_now[0] += d

    limiter = ProviderRateLimiter(
        max_concurrency=2,
        min_interval_seconds=0.0,
        clock_fn=clock,
        sleep_fn=fake_sleep,
    )
    p1 = _FakeProvider(
        "tavily",
        [
            SearchTransientError("429", http_status=429, retry_after_seconds=1.25),
            [_item("https://example.com/ok", "tavily")],
        ],
    )
    fb = FallbackSearchProvider(
        providers=[p1],
        max_retries_per_provider=1,
        rate_limiter=limiter,
        task_id="task-sep",
        sleep_fn=fake_sleep,
    )
    res = await fb.search("q")
    assert len(res) == 1
    assert fb.last_retry_count == 1
    assert fb.last_retry_wait_ms == 1250.0
    assert fb.last_max_retry_wait_ms == 1250.0
    tm = limiter.task_diagnostics("task-sep")["providers"]["tavily"]
    assert tm["acquired_count"] == 2
    assert tm["released_count"] == 2
    assert tm["wait_count"] == 0
    assert tm["total_wait_ms"] == 0.0


@pytest.mark.asyncio
async def test_p702_limiter_max_tracked_tasks_evicts_oldest() -> None:
    limiter = ProviderRateLimiter(max_concurrency=2, max_tracked_tasks=8)
    for i in range(12):
        tid = f"t-{i}"
        s = await limiter.acquire_slot("duckduckgo", task_id=tid)
        limiter.release_slot("duckduckgo", s, task_id=tid)
    assert limiter.diagnostics()["tracked_tasks"] == 8
    assert limiter.task_diagnostics("t-0")["providers"] == {}
    assert limiter.task_diagnostics("t-11")["providers"]["duckduckgo"]["acquired_count"] == 1


@pytest.mark.asyncio
async def test_p702_repeated_executions_same_process_do_not_contaminate() -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)
    p = _FakeProvider("duckduckgo", [[_item("https://example.com/1", "duckduckgo")]])
    fb1 = build_search_provider("duckduckgo", rate_limiter=limiter, task_id="run-1")
    assert isinstance(fb1, FallbackSearchProvider)
    fb1.providers = [p]
    await fb1.search("q1")
    snap1 = limiter.finalize_task_metrics("run-1")

    fb2 = build_search_provider("duckduckgo", rate_limiter=limiter, task_id="run-2")
    assert isinstance(fb2, FallbackSearchProvider)
    fb2.providers = [p]
    await fb2.search("q2")
    await fb2.search("q3")
    snap2 = limiter.finalize_task_metrics("run-2")

    assert snap1["providers"]["duckduckgo"]["acquired_count"] == 1
    assert snap2["providers"]["duckduckgo"]["acquired_count"] == 2


# ---------------------------------------------------------------------------
# Workstream C & D — P7.1-AUD-02: Diagnostics Schema & SSE Contract
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p702_search_node_emits_versioned_namespaced_sse_envelope() -> None:
    captured: list[tuple[str, dict[str, Any]]] = []

    async def capture_event(stage: str, _sev: str, _msg: str, _prog: int, payload: dict[str, Any]) -> None:
        captured.append((stage, payload))

    limiter = ProviderRateLimiter(max_concurrency=2)
    p1 = _FakeProvider(
        "tavily",
        [
            SearchTransientError("429", http_status=429, retry_after_seconds=0.0),
            [_item("https://example.com/a", "tavily")],
        ],
    )
    fb = FallbackSearchProvider(providers=[p1], max_retries_per_provider=1, rate_limiter=limiter, task_id="t-sse")
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=fb,
        emit_event=capture_event,
    )
    out = await make_search_node(deps)(
        {
            "task_id": "t-sse",
            "raw_question": "Q",
            "research_plan": {"planned_queries": ["q1"]},
            "pending_queries": ["q1"],
            "max_searches": 5,
        }
    )
    assert out["execution_diagnostics"]["schema_version"] == "1.0"
    assert "retry" in out["execution_diagnostics"]
    assert out["execution_diagnostics"]["rate_limiter"]["scope"] == "task"
    assert len(captured) == 1
    sse_diag = captured[0][1]["execution_diagnostics"]
    assert sse_diag["schema_version"] == "1.0"
    assert "search" in sse_diag
    assert "retry" in sse_diag
    assert "rate_limiter" in sse_diag
    assert "execution" in sse_diag
    assert "executed_count" not in sse_diag  # Must NOT be flat at top level!


@pytest.mark.asyncio
async def test_p702_source_collection_emits_versioned_namespaced_sse_envelope() -> None:
    captured: list[tuple[str, dict[str, Any]]] = []

    async def capture_event(stage: str, _sev: str, _msg: str, _prog: int, payload: dict[str, Any]) -> None:
        captured.append((stage, payload))

    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=_FakeProvider("duckduckgo", [[]]),
        resolve_dns_for_fetch=False,
        emit_event=capture_event,
    )
    out = await make_source_collection_node(deps, fetch_metadata_fn=_ok_fetch)(
        {
            "max_sources": 3,
            "raw_search_results": [{"url": "https://example.com/a", "title": "A"}],
        }
    )
    assert out["execution_diagnostics"]["schema_version"] == "1.0"
    sse_diag = captured[0][1]["execution_diagnostics"]
    assert sse_diag["schema_version"] == "1.0"
    assert "source_collection" in sse_diag
    assert "execution" in sse_diag
    assert "raw_results_count" not in sse_diag  # Must NOT be flat at top level!


@pytest.mark.asyncio
async def test_p702_multiple_search_iterations_aggregate_without_overwriting() -> None:
    p1 = _FakeProvider(
        "tavily",
        [
            [_item("https://example.com/1", "tavily")],
            SearchTransientError("503", http_status=503, retry_after_seconds=0.5),
            [_item("https://example.com/2", "tavily")],
        ],
    )
    fb = FallbackSearchProvider(
        providers=[p1],
        max_retries_per_provider=1,
        sleep_fn=lambda _: asyncio.sleep(0),
    )
    deps = ResearchGraphDeps(ollama=_StubOllama(), search_provider=fb)  # type: ignore[arg-type]
    node = make_search_node(deps)
    out1 = await node(
        {
            "raw_question": "Q",
            "research_plan": {"planned_queries": ["q1"]},
            "pending_queries": ["q1"],
            "max_searches": 5,
        }
    )
    out2 = await node(
        {
            **out1,
            "raw_question": "Q",
            "research_plan": {"planned_queries": ["q1"]},
            "pending_queries": ["q2"],
            "pending_query_metadata": [{"query": "q2", "source_stage": "evidence_evaluation"}],
            "max_searches": 5,
        }
    )
    diag = out2["execution_diagnostics"]
    assert diag["search"]["initial_planned_count"] == 1
    assert diag["search"]["follow_up_count"] == 1
    assert diag["search"]["executed_count"] == 2
    assert diag["retry"]["retry_count"] == 1
    assert diag["retry"]["max_retry_wait_ms"] == 500.0


@pytest.mark.asyncio
async def test_p702_completion_node_preserves_prior_diagnostics_sections() -> None:
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=_FakeProvider("duckduckgo", [[]]),
    )
    out = await make_completion_node(deps)(
        {
            "findings": [],
            "gaps": ["gap"],
            "confidence_level": "insufficient",
            "execution_diagnostics": {
                "schema_version": "1.0",
                "search": {"executed_count": 2},
                "source_collection": {"fetched_count": 1},
            },
        }
    )
    diag = out["execution_diagnostics"]
    assert diag["schema_version"] == "1.0"
    assert diag["search"]["executed_count"] == 2
    assert diag["source_collection"]["fetched_count"] == 1
    assert diag["terminal"]["execution_status"] == "completed"
    assert diag["terminal"]["research_outcome"] == "insufficient"


# ---------------------------------------------------------------------------
# End-to-End Integrated Lifecycle (Limiter -> Graph -> Diagnostics -> DB -> API)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p702_full_integrated_lifecycle_with_task_scoped_metrics_cleanup(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Full P702 integrated lifecycle test", auto_start=False),
        )
        tid = task.id

    limiter = ProviderRateLimiter(max_concurrency=2)
    other_limiter_sem = await limiter.acquire_slot("duckduckgo", task_id="unrelated-task")
    limiter.release_slot("duckduckgo", other_limiter_sem, task_id="unrelated-task")

    provider = build_search_provider(
        "duckduckgo",
        rate_limiter=limiter,
        task_id=tid,
        max_retries_per_provider=1,
    )
    assert isinstance(provider, FallbackSearchProvider)
    provider.providers = [
        _FakeProvider(
            "duckduckgo",
            [
                SearchTransientError("429", http_status=429, retry_after_seconds=0.0),
                [_item("https://example.com/e2e-702", "duckduckgo", "E2E 702")],
            ],
        )
    ]

    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=provider,
        resolve_dns_for_fetch=False,
    )
    graph = build_research_graph(deps)
    result = dict(
        await graph.ainvoke(
            {
                "task_id": tid,
                "raw_question": "Full P702 integrated lifecycle test",
                "title": "E2E 702",
                "model_name": "stub",
                "search_provider_name": "duckduckgo",
                "max_iterations": 1,
                "max_searches": 3,
                "max_sources": 3,
            }
        )
    )
    final_rl = limiter.finalize_task_metrics(tid)
    result["execution_diagnostics"]["rate_limiter"] = final_rl

    _persist_terminal_state(
        task_id=tid,
        execution_id=None,
        thread_id=f"thread-{tid}",
        provider_name="duckduckgo",
        final_status=str(result.get("status", "completed")),
        failure_msg=None,
        duration_ms=250,
        final_state=result,
    )

    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        detail = ResearchTaskDetailOut.model_validate(reloaded)
        d = detail.execution_diagnostics
        assert d["schema_version"] == "1.0"
        assert d["rate_limiter"]["scope"] == "task"
        assert d["rate_limiter"]["task_id"] == tid
        # Task metrics must NOT include the unrelated-task acquisition
        assert d["rate_limiter"]["providers"]["duckduckgo"]["acquired_count"] >= 2
        assert "unrelated-task" not in str(d)
        assert d["retry"]["retry_count"] >= 1
        assert "terminal" in d
        sess = db.query(ResearchSession).filter(ResearchSession.task_id == tid).one()
        assert sess.state_snapshot_json["execution_diagnostics"]["schema_version"] == "1.0"

    # Confirm task-scoped metrics were released from limiter memory
    assert limiter.task_diagnostics(tid)["providers"] == {}
    # Confirm unrelated task metrics were NOT touched
    assert limiter.task_diagnostics("unrelated-task")["providers"]["duckduckgo"]["acquired_count"] == 1
