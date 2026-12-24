"""Phase 7.0.1 — Integration, rate limiting, Retry-After, diagnostics, budget & lifecycle tests."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from app.agents.graph import ResearchGraphDeps, build_research_graph
from app.agents.nodes.report_generation import make_completion_node
from app.agents.nodes.search import make_search_node
from app.agents.nodes.source_collection import make_source_collection_node
from app.agents.tools.web_extractor import SourceMetadata
from app.core.config import get_settings
from app.db.models import ExecutionEvent, ResearchSession, ResearchTask
from app.db.session import db_session
from app.integrations.search.providers import (
    BraveSearchProvider,
    DuckDuckGoSearchProvider,
    FallbackSearchProvider,
    ProviderRateLimiter,
    ProviderRateLimitError,
    SearchAuthError,
    SearchProvider,
    SearchResultItem,
    SearchTransientError,
    TavilySearchProvider,
    _parse_retry_after,
    build_search_provider,
)
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskDetailOut
from app.services.event_service import event_broker
from app.services.research_service import (
    _persist_terminal_state,
    create_research_task,
    execution_manager,
    request_task_cancellation_with_event,
)

# ---------------------------------------------------------------------------
# Helpers / Stubs
# ---------------------------------------------------------------------------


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
        self.calls: int = 0
        self.queries: list[str] = []

    def is_configured(self) -> bool:
        return self._configured

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.calls += 1
        self.queries.append(query)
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


# ---------------------------------------------------------------------------
# Workstream B — _parse_retry_after (HTTP-date + delta-seconds)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("0", 0.0),
        ("1.5", 1.5),
        ("999", 60.0),
        ("-1", None),
        ("nan", None),
        ("inf", None),
        ("not-a-date", None),
    ],
)
def test_p701_parse_retry_after_delta_and_invalid(header: str | None, expected: float | None) -> None:
    assert _parse_retry_after(header, max_seconds=60.0) == expected


def test_p701_parse_retry_after_http_date_future() -> None:
    ref = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)
    target = ref + timedelta(seconds=12)
    header = target.strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert _parse_retry_after(header, now_dt=ref, max_seconds=60.0) == pytest.approx(12.0, abs=1.0)


def test_p701_parse_retry_after_http_date_past_clamps_to_zero() -> None:
    ref = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)
    target = ref - timedelta(seconds=30)
    header = target.strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert _parse_retry_after(header, now_dt=ref, max_seconds=60.0) == 0.0


def test_p701_parse_retry_after_http_date_capped() -> None:
    ref = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)
    target = ref + timedelta(seconds=300)
    header = target.strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert _parse_retry_after(header, now_dt=ref, max_seconds=45.0) == 45.0


# ---------------------------------------------------------------------------
# Workstream A — ProviderRateLimiter & build_search_provider wiring
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("provider_name", ["duckduckgo", "tavily", "brave"])
def test_p701_build_search_provider_wraps_with_rate_limiter(provider_name: str) -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)
    provider = build_search_provider(
        provider_name,
        tavily_api_key="tvly-test-key-123456",
        brave_api_key="BSA-test-key-123456",
        enable_fallback=False,
        rate_limiter=limiter,
    )
    assert isinstance(provider, FallbackSearchProvider)
    assert provider.rate_limiter is limiter


def test_p701_build_search_provider_backwards_compatible_without_limiter() -> None:
    ddg = build_search_provider("duckduckgo")
    assert isinstance(ddg, DuckDuckGoSearchProvider)


def test_p701_build_search_provider_with_retries_wraps_single_provider() -> None:
    provider = build_search_provider("duckduckgo", max_retries_per_provider=2)
    assert isinstance(provider, FallbackSearchProvider)
    assert provider.max_retries_per_provider == 2


@pytest.mark.asyncio
async def test_p701_rate_limiter_isolates_unrelated_providers() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, min_interval_seconds=0.0, max_wait_seconds=2.0)
    sem_a = await limiter.acquire_slot("tavily")
    try:
        # Different provider must acquire immediately without blocking
        sem_b = await asyncio.wait_for(limiter.acquire_slot("duckduckgo"), timeout=0.2)
        limiter.release_slot("duckduckgo", sem_b)
    finally:
        limiter.release_slot("tavily", sem_a)

    diag = limiter.diagnostics()
    assert diag["providers"]["tavily"]["acquired_count"] == 1
    assert diag["providers"]["duckduckgo"]["acquired_count"] == 1


@pytest.mark.asyncio
async def test_p701_rate_limiter_enforces_same_provider_concurrency_and_tracks_waits() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, max_wait_seconds=2.0)
    active = 0
    peak = 0

    async def worker() -> None:
        nonlocal active, peak
        sem = await limiter.acquire_slot("duckduckgo")
        try:
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.03)
        finally:
            active -= 1
            limiter.release_slot("duckduckgo", sem)

    await asyncio.gather(worker(), worker(), worker())
    assert peak == 1
    stats = limiter.diagnostics()["providers"]["duckduckgo"]
    assert stats["acquired_count"] == 3
    assert stats["wait_count"] >= 1


@pytest.mark.asyncio
async def test_p701_rate_limiter_rejects_when_queue_full() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, max_waiters=1, max_wait_seconds=2.0)
    sem = await limiter.acquire_slot("tavily")
    waiter = asyncio.create_task(limiter.acquire_slot("tavily"))
    await asyncio.sleep(0.01)
    try:
        with pytest.raises(ProviderRateLimitError) as exc_info:
            await limiter.acquire_slot("tavily")
        assert exc_info.value.reason == "queue_full"
        assert limiter.diagnostics()["providers"]["tavily"]["rejected_count"] == 1
    finally:
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        limiter.release_slot("tavily", sem)


@pytest.mark.asyncio
async def test_p701_rate_limiter_wait_timeout_raises_typed_error() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, max_wait_seconds=0.05)
    sem = await limiter.acquire_slot("brave")
    try:
        with pytest.raises(ProviderRateLimitError) as exc_info:
            await limiter.acquire_slot("brave")
        assert exc_info.value.reason == "wait_timeout"
        assert limiter.diagnostics()["providers"]["brave"]["timeout_count"] == 1
    finally:
        limiter.release_slot("brave", sem)


@pytest.mark.asyncio
async def test_p701_rate_limiter_cancel_during_wait_keeps_slot_healthy() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, max_wait_seconds=2.0)
    sem = await limiter.acquire_slot("duckduckgo")
    waiter = asyncio.create_task(limiter.acquire_slot("duckduckgo"))
    await asyncio.sleep(0.01)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    limiter.release_slot("duckduckgo", sem)
    sem2 = await asyncio.wait_for(limiter.acquire_slot("duckduckgo"), timeout=0.2)
    limiter.release_slot("duckduckgo", sem2)
    assert limiter.diagnostics()["providers"]["duckduckgo"]["waiting_count"] == 0


@pytest.mark.asyncio
async def test_p701_execution_manager_owns_and_resets_shared_rate_limiter() -> None:
    limiter_a = execution_manager.get_rate_limiter()
    limiter_b = execution_manager.get_rate_limiter()
    assert limiter_a is limiter_b
    sem = await limiter_a.acquire_slot("duckduckgo")
    limiter_a.release_slot("duckduckgo", sem)
    assert limiter_a.diagnostics()["providers"]["duckduckgo"]["acquired_count"] == 1
    await execution_manager.shutdown()
    assert limiter_a.diagnostics()["providers"] == {}


# ---------------------------------------------------------------------------
# Workstream B — HTTP 408, backoff, jitter, Retry-After & fallback semantics
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p701_tavily_408_raises_transient_error() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(408, headers={"retry-after": "3"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        p = TavilySearchProvider("tvly-test-key-123456", client=client)
        with pytest.raises(SearchTransientError) as exc_info:
            await p.search("test")
        assert exc_info.value.http_status == 408
        assert exc_info.value.retry_after_seconds == 3.0


@pytest.mark.asyncio
async def test_p701_brave_408_raises_transient_error() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(408, headers={"retry-after": "2.5"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        p = BraveSearchProvider("BSA-test-key-123456", client=client)
        with pytest.raises(SearchTransientError) as exc_info:
            await p.search("test")
        assert exc_info.value.http_status == 408
        assert exc_info.value.retry_after_seconds == 2.5


@pytest.mark.asyncio
async def test_p701_ddg_408_raises_transient_error() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(408)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        p = DuckDuckGoSearchProvider(client=client)
        with pytest.raises(SearchTransientError) as exc_info:
            await p.search("test")
        assert exc_info.value.http_status == 408


@pytest.mark.asyncio
async def test_p701_fallback_retries_same_provider_respecting_retry_after() -> None:
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    p1 = _FakeProvider(
        "tavily",
        [
            SearchTransientError("rate limited", http_status=429, retry_after_seconds=4.0),
            [_item("https://example.com/a", "tavily")],
        ],
    )
    p2 = _FakeProvider("duckduckgo", [[_item("https://example.com/b", "duckduckgo")]])
    fb = FallbackSearchProvider(
        providers=[p1, p2],
        max_retries_per_provider=1,
        max_backoff_seconds=10.0,
        sleep_fn=fake_sleep,
    )
    res = await fb.search("query")
    assert len(res) == 1
    assert res[0].provider == "tavily"
    assert p1.calls == 2
    assert p2.calls == 0
    assert sleeps == [4.0]
    assert fb.last_retry_count == 1
    assert fb.last_retry_wait_ms == 4000.0
    assert fb.last_attempts == [{"provider": "tavily", "outcome": "ok"}]


@pytest.mark.asyncio
async def test_p701_fallback_exponential_backoff_capped_with_deterministic_jitter() -> None:
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(round(d, 4))

    p1 = _FakeProvider(
        "tavily",
        [
            SearchTransientError("503", http_status=503),
            SearchTransientError("503", http_status=503),
            SearchTransientError("503", http_status=503),
        ],
    )
    fb = FallbackSearchProvider(
        providers=[p1],
        max_retries_per_provider=2,
        base_backoff_seconds=1.0,
        max_backoff_seconds=1.5,
        jitter_ratio=0.2,
        jitter_fn=lambda bound: bound / 2,
        sleep_fn=fake_sleep,
    )
    with pytest.raises(SearchTransientError):
        await fb.search("q")
    # retry 0: min(1.5, 1.0) + 0.1 = 1.1; retry 1: min(1.5, 2.0) = 1.5 (capped)
    assert sleeps == [1.1, 1.5]
    assert fb.last_retry_count == 2


@pytest.mark.asyncio
async def test_p701_fallback_auth_error_never_retried() -> None:
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    p1 = _FakeProvider("tavily", [SearchAuthError("bad key", http_status=401)])
    p2 = _FakeProvider("duckduckgo", [[_item("https://example.com/b", "duckduckgo")]])
    fb = FallbackSearchProvider(providers=[p1, p2], max_retries_per_provider=3, sleep_fn=fake_sleep)
    with pytest.raises(SearchAuthError) as exc_info:
        await fb.search("q")
    assert exc_info.value.http_status == 401
    assert p1.calls == 1
    assert p2.calls == 0
    assert sleeps == []


@pytest.mark.asyncio
async def test_p701_fallback_does_not_retry_rate_limit_error() -> None:
    p1 = _FakeProvider("tavily", [ProviderRateLimitError("queue full", provider="tavily", reason="queue_full")])
    p2 = _FakeProvider("duckduckgo", [[_item("https://example.com/b", "duckduckgo")]])
    fb = FallbackSearchProvider(providers=[p1, p2], max_retries_per_provider=3)
    res = await fb.search("q")
    assert res[0].provider == "duckduckgo"
    assert p1.calls == 1
    assert fb.last_retry_count == 0


@pytest.mark.asyncio
async def test_p701_fallback_cancel_during_retry_sleep_releases_slot() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1)
    sleep_started = asyncio.Event()

    async def blocking_sleep(_: float) -> None:
        sleep_started.set()
        await asyncio.sleep(10)

    p1 = _FakeProvider("tavily", [SearchTransientError("503", http_status=503)])
    fb = FallbackSearchProvider(
        providers=[p1],
        max_retries_per_provider=1,
        base_backoff_seconds=5.0,
        rate_limiter=limiter,
        sleep_fn=blocking_sleep,
    )
    task = asyncio.create_task(fb.search("q"))
    await sleep_started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # Slot must be released immediately after cancellation
    sem = await asyncio.wait_for(limiter.acquire_slot("tavily"), timeout=0.2)
    limiter.release_slot("tavily", sem)


@pytest.mark.asyncio
async def test_p701_fallback_retry_exhaustion_switches_to_secondary() -> None:
    p1 = _FakeProvider(
        "tavily",
        [
            SearchTransientError("500", http_status=500),
            SearchTransientError("500", http_status=500),
        ],
    )
    p2 = _FakeProvider("duckduckgo", [[_item("https://example.com/ok", "duckduckgo")]])
    fb = FallbackSearchProvider(
        providers=[p1, p2],
        max_retries_per_provider=1,
        base_backoff_seconds=0.0,
    )
    res = await fb.search("q")
    assert len(res) == 1
    assert res[0].provider == "duckduckgo"
    assert fb.last_provider_used == "duckduckgo"
    assert fb.last_retry_count == 1
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "transient_error"},
        {"provider": "duckduckgo", "outcome": "ok"},
    ]


@pytest.mark.asyncio
async def test_p701_fallback_empty_then_transient_raises_when_fallback_on_empty() -> None:
    p1 = _FakeProvider("tavily", [[]])
    p2 = _FakeProvider("duckduckgo", [SearchTransientError("timeout")])
    fb = FallbackSearchProvider(providers=[p1, p2], fallback_on_empty=True)
    with pytest.raises(SearchTransientError):
        await fb.search("q")


@pytest.mark.asyncio
async def test_p701_fallback_primary_transient_secondary_empty_raises_when_fallback_off() -> None:
    p1 = _FakeProvider("tavily", [SearchTransientError("503", http_status=503)])
    p2 = _FakeProvider("duckduckgo", [[]])
    fb = FallbackSearchProvider(providers=[p1, p2], fallback_on_empty=False)
    with pytest.raises(SearchTransientError):
        await fb.search("q")


@pytest.mark.asyncio
async def test_p701_fallback_primary_empty_secondary_empty_returns_empty() -> None:
    p1 = _FakeProvider("tavily", [[]])
    p2 = _FakeProvider("duckduckgo", [[]])
    fb = FallbackSearchProvider(providers=[p1, p2], fallback_on_empty=True)
    assert await fb.search("q") == []


# ---------------------------------------------------------------------------
# Workstream C & G — search_node & completion_node diagnostics
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p701_search_node_tracks_followup_retries_and_rate_limiter() -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)
    p1 = _FakeProvider(
        "tavily",
        [
            SearchTransientError("429", http_status=429, retry_after_seconds=0.0),
            [_item("https://example.com/1", "tavily")],
            [_item("https://example.com/2", "tavily")],
        ],
    )
    fb = FallbackSearchProvider(providers=[p1], max_retries_per_provider=1, rate_limiter=limiter)
    deps = ResearchGraphDeps(ollama=_StubOllama(), search_provider=fb)  # type: ignore[arg-type]
    node = make_search_node(deps)
    out = await node(
        {
            "raw_question": "What is LangGraph?",
            "question_language": "en",
            "research_plan": {"planned_queries": ["langgraph basics"]},
            "pending_queries": ["langgraph basics", "langgraph checkpointing"],
            "pending_query_metadata": [
                {"query": "langgraph basics", "source_stage": "research_planning"},
                {"query": "langgraph checkpointing", "source_stage": "evidence_evaluation"},
            ],
            "max_searches": 5,
            "searches_executed": 0,
        }
    )
    diag = out["execution_diagnostics"]["search"]
    assert diag["initial_planned_count"] == 1
    assert diag["follow_up_count"] == 1
    assert diag["planned_count"] == 2
    assert diag["executed_count"] == 2
    assert diag["retry_count"] == 1
    assert diag["rate_limiter"]["providers"]["tavily"]["acquired_count"] == 3


@pytest.mark.asyncio
async def test_p701_search_node_mid_batch_cancel_preserves_diagnostics() -> None:
    p1 = _FakeProvider("duckduckgo", [[_item("https://example.com/1", "duckduckgo")]])
    calls = 0

    def cancel_after_one() -> bool:
        nonlocal calls
        calls += 1
        return calls > 2

    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=p1,
        is_cancelled=cancel_after_one,
    )
    node = make_search_node(deps)
    out = await node(
        {
            "raw_question": "test cancel",
            "research_plan": {"planned_queries": ["q1", "q2"]},
            "pending_queries": ["q1", "q2"],
            "max_searches": 5,
        }
    )
    assert out["cancelled"] is True
    assert out["execution_diagnostics"]["search"]["cancelled_count"] >= 1


@pytest.mark.asyncio
async def test_p701_completion_node_distinguishes_completed_from_insufficient() -> None:
    p1 = _FakeProvider("duckduckgo", [[]])
    deps = ResearchGraphDeps(ollama=_StubOllama(), search_provider=p1)  # type: ignore[arg-type]
    node = make_completion_node(deps)
    out = await node(
        {
            "findings": [],
            "gaps": ["missing evidence"],
            "confidence_level": "insufficient",
            "iteration": 1,
            "max_iterations": 2,
        }
    )
    assert out["status"] == "completed"
    assert out["research_outcome"] == "insufficient"
    assert out["stop_reason"] == "insufficient_evidence"
    term = out["execution_diagnostics"]["terminal"]
    assert term["execution_status"] == "completed"
    assert term["research_outcome"] == "insufficient"


# ---------------------------------------------------------------------------
# Workstream E — source_collection_node budget accounting
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p701_source_budget_excludes_duplicates_invalids_and_blocked() -> None:
    async def fake_fetch(url: str, **_: Any) -> SourceMetadata:
        return SourceMetadata(
            extracted_text=f"Content for {url}",
            final_url=url,
            canonical_url=url,
            http_status=200,
            content_type="text/html",
        )

    p1 = _FakeProvider("duckduckgo", [[]])
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=p1,
        resolve_dns_for_fetch=False,
    )
    node = make_source_collection_node(deps, fetch_metadata_fn=fake_fetch)
    out = await node(
        {
            "max_sources": 2,
            "raw_search_results": [
                {"url": "", "title": "empty"},
                {"url": "http://127.0.0.1/secret", "title": "ssrf"},
                {"url": "https://example.com/a", "title": "A1"},
                {"url": "https://example.com/a", "title": "A-dup"},
                {"url": "https://example.com/b", "title": "B"},
                {"url": "https://example.com/c", "title": "C-over-budget"},
            ],
        }
    )
    diag = out["execution_diagnostics"]["source_collection"]
    assert diag["raw_results_count"] == 6
    assert diag["invalid_candidates_count"] == 1
    assert diag["duplicate_sources_skipped"] == 1
    assert diag["blocked_count"] == 1
    assert diag["active_sources_count"] == 2
    assert diag["retrieval_attempts"] == 2
    assert diag["fetched_count"] == 2
    assert diag["skipped_budget_count"] == 1
    assert diag["partial_acquisition"] is True


@pytest.mark.asyncio
async def test_p701_source_collection_cancel_preserves_diagnostics() -> None:
    p1 = _FakeProvider("duckduckgo", [[]])
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=p1,
        is_cancelled=lambda: True,
    )
    node = make_source_collection_node(deps)
    out = await node({"raw_search_results": [{"url": "https://example.com/a"}]})
    assert out["cancelled"] is True
    assert out["execution_diagnostics"]["source_collection"]["partial_acquisition"] is True


# ---------------------------------------------------------------------------
# Workstream F & H — Cancellation events, persistence & backward compatibility
# ---------------------------------------------------------------------------


def test_p701_queued_cancellation_persists_terminal_event_and_diagnostics(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Queued cancellation test question", auto_start=False),
        )
        task.status = "queued"
        db.commit()
        tid = task.id

        cancelled, env = request_task_cancellation_with_event(db, tid, publish_live=False)
        assert cancelled.status == "cancelled"
        assert env is not None
        assert env.event_type == "task_cancelled"
        assert cancelled.stop_reason == "cancelled"
        assert cancelled.research_outcome == "cancelled"
        assert cancelled.execution_diagnostics["terminal"]["execution_status"] == "cancelled"

        # Idempotent re-cancel returns None event
        again, env2 = request_task_cancellation_with_event(db, tid, publish_live=False)
        assert again.status == "cancelled"
        assert env2 is None

        events = db.query(ExecutionEvent).filter(ExecutionEvent.task_id == tid).all()
        assert any(e.event_type == "task_cancelled" for e in events)


def test_p701_persist_terminal_state_saves_diagnostics_and_guards_cancelled(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Diagnostics persistence test question", auto_start=False),
        )
        tid = task.id

    _persist_terminal_state(
        task_id=tid,
        execution_id=None,
        thread_id=f"thread-{tid}",
        provider_name="duckduckgo",
        final_status="completed",
        failure_msg=None,
        duration_ms=420,
        final_state={
            "current_stage": "completed",
            "stop_reason": "insufficient_evidence",
            "research_outcome": "insufficient",
            "completion_summary": "Not enough evidence.",
            "execution_diagnostics": {"search": {"executed_count": 2}},
            "sources": [],
            "findings": [],
        },
    )

    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        assert reloaded.execution_diagnostics["search"]["executed_count"] == 2
        assert reloaded.stop_reason == "insufficient_evidence"
        assert reloaded.research_outcome == "insufficient"
        detail = ResearchTaskDetailOut.model_validate(reloaded)
        assert detail.execution_diagnostics["terminal"]["duration_ms"] == 420
        assert detail.stop_reason == "insufficient_evidence"
        assert detail.research_outcome == "insufficient"
        sess = db.query(ResearchSession).filter(ResearchSession.task_id == tid).one()
        assert sess.state_snapshot_json["execution_diagnostics"]["search"]["executed_count"] == 2

    # Now verify cancelled race guard
    with db_session() as db:
        t2 = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Cancelled race guard test question", auto_start=False),
        )
        t2.status = "cancelled"
        db.commit()
        tid2 = t2.id

    _persist_terminal_state(
        task_id=tid2,
        execution_id=None,
        thread_id=None,
        provider_name="duckduckgo",
        final_status="failed",
        failure_msg="late error",
        duration_ms=10,
        final_state=None,
    )
    with db_session() as db:
        reloaded2 = db.get(ResearchTask, tid2)
        assert reloaded2 is not None
        assert reloaded2.status == "cancelled"


def test_p701_old_task_snapshot_without_diagnostics_remains_compatible(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Legacy snapshot compatibility question", auto_start=False),
        )
        task.metadata_json = {}
        db.commit()
        detail = ResearchTaskDetailOut.model_validate(task)
        assert detail.execution_diagnostics == {}
        assert detail.stop_reason is None
        assert detail.research_outcome is None


@pytest.mark.asyncio
async def test_p701_cancel_endpoint_publishes_sse_event(isolated_env: Any) -> None:
    from app.api.routes.tasks import cancel_task

    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="API cancel SSE broadcast test", auto_start=False),
        )
        task.status = "queued"
        db.commit()
        tid = task.id

    q = await event_broker.subscribe(task_id=tid)
    try:
        with db_session() as db:
            out = await cancel_task(tid, db)
        assert out.status == "cancelled"
        env = await asyncio.wait_for(q.get(), timeout=0.5)
        assert env.event_type == "task_cancelled"
        assert env.task_id == tid
    finally:
        await event_broker.unsubscribe(tid, q)


# ---------------------------------------------------------------------------
# End-to-end integrated path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p701_end_to_end_limiter_retry_graph_diagnostics_persistence() -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)
    p1 = _FakeProvider(
        "tavily",
        [
            SearchTransientError("429", http_status=429, retry_after_seconds=0.0),
            [_item("https://example.com/e2e", "tavily", "E2E Result")],
        ],
    )
    fb = FallbackSearchProvider(providers=[p1], max_retries_per_provider=1, rate_limiter=limiter)
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=fb,
        resolve_dns_for_fetch=False,
    )
    graph = build_research_graph(deps)
    result = await graph.ainvoke(
        {
            "task_id": "e2e-p701",
            "raw_question": "What is E2E testing?",
            "title": "E2E",
            "model_name": "stub",
            "search_provider_name": "tavily",
            "max_iterations": 1,
            "max_searches": 3,
            "max_sources": 3,
        }
    )
    diag = result.get("execution_diagnostics") or {}
    assert "search" in diag
    assert "source_collection" in diag
    assert "terminal" in diag
    assert get_settings() is not None


# ---------------------------------------------------------------------------
# Additional high-signal edge-case coverage (Workstreams A-H)
# ---------------------------------------------------------------------------


def test_p701_parse_retry_after_http_date_naive_interpreted_as_utc() -> None:
    ref = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)
    naive_future = (ref + timedelta(seconds=20)).strftime("%a, %d %b %Y %H:%M:%S")
    assert _parse_retry_after(naive_future, now_dt=ref, max_seconds=60.0) == pytest.approx(20.0, abs=1.0)


@pytest.mark.parametrize("provider_name", ["tavily", "brave"])
def test_p701_build_search_provider_unconfigured_paid_returns_placeholder(provider_name: str) -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)
    p = build_search_provider(provider_name, tavily_api_key="", brave_api_key="", rate_limiter=limiter)
    assert not p.is_configured()
    assert p.name == "none"


@pytest.mark.parametrize("provider_name", ["tavily", "brave"])
def test_p701_build_search_provider_with_fallback_injects_limiter(provider_name: str) -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)
    p = build_search_provider(
        provider_name,
        tavily_api_key="tvly-test-key-123456",
        brave_api_key="BSA-test-key-123456",
        enable_fallback=True,
        rate_limiter=limiter,
    )
    assert isinstance(p, FallbackSearchProvider)
    assert p.rate_limiter is limiter
    assert len(p.providers) == 2


@pytest.mark.asyncio
async def test_p701_rate_limiter_fifo_fairness_order() -> None:
    limiter = ProviderRateLimiter(max_concurrency=1, max_wait_seconds=2.0)
    order: list[int] = []
    sem0 = await limiter.acquire_slot("duckduckgo")

    async def waiter(idx: int) -> None:
        s = await limiter.acquire_slot("duckduckgo")
        try:
            order.append(idx)
        finally:
            limiter.release_slot("duckduckgo", s)

    t1 = asyncio.create_task(waiter(1))
    await asyncio.sleep(0.01)
    t2 = asyncio.create_task(waiter(2))
    await asyncio.sleep(0.01)
    t3 = asyncio.create_task(waiter(3))
    await asyncio.sleep(0.01)
    limiter.release_slot("duckduckgo", sem0)
    await asyncio.gather(t1, t2, t3)
    assert order == [1, 2, 3]


@pytest.mark.asyncio
async def test_p701_rate_limiter_min_interval_tracks_wait_stats() -> None:
    fake_now = [10.0]
    sleeps: list[float] = []

    def clock() -> float:
        return fake_now[0]

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)
        fake_now[0] += d

    limiter = ProviderRateLimiter(
        max_concurrency=2,
        min_interval_seconds=0.5,
        clock_fn=clock,
        sleep_fn=fake_sleep,
    )
    s1 = await limiter.acquire_slot("tavily")
    limiter.release_slot("tavily", s1)
    fake_now[0] += 0.1
    s2 = await limiter.acquire_slot("tavily")
    limiter.release_slot("tavily", s2)
    assert sleeps == [pytest.approx(0.4, abs=1e-6)]
    assert limiter.diagnostics()["providers"]["tavily"]["wait_count"] == 1


@pytest.mark.asyncio
async def test_p701_fallback_zero_max_retries_no_sleep() -> None:
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    p1 = _FakeProvider("tavily", [SearchTransientError("503", http_status=503, retry_after_seconds=5.0)])
    fb = FallbackSearchProvider(providers=[p1], max_retries_per_provider=0, sleep_fn=fake_sleep)
    with pytest.raises(SearchTransientError):
        await fb.search("q")
    assert sleeps == []
    assert p1.calls == 1


@pytest.mark.asyncio
async def test_p701_fallback_all_providers_transient_fail_reports_all_attempts() -> None:
    p1 = _FakeProvider("tavily", [SearchTransientError("down 1", http_status=503)])
    p2 = _FakeProvider("duckduckgo", [SearchTransientError("down 2", http_status=502)])
    fb = FallbackSearchProvider(providers=[p1, p2], fallback_on_empty=True)
    with pytest.raises(SearchTransientError) as exc_info:
        await fb.search("q")
    assert "tavily" in str(exc_info.value)
    assert "duckduckgo" in str(exc_info.value)
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "transient_error"},
        {"provider": "duckduckgo", "outcome": "transient_error"},
    ]


@pytest.mark.asyncio
async def test_p701_fallback_retry_after_capped_by_max_backoff() -> None:
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    p1 = _FakeProvider(
        "tavily",
        [
            SearchTransientError("429", http_status=429, retry_after_seconds=50.0),
            [_item("https://example.com/ok", "tavily")],
        ],
    )
    fb = FallbackSearchProvider(
        providers=[p1],
        max_retries_per_provider=1,
        max_backoff_seconds=2.0,
        sleep_fn=fake_sleep,
    )
    res = await fb.search("q")
    assert len(res) == 1
    assert sleeps == [2.0]


@pytest.mark.asyncio
async def test_p701_search_node_merges_multi_query_and_provider_attribution() -> None:
    p1 = _FakeProvider("tavily", [[_item("https://example.com/shared?utm_source=x", "tavily")]])
    deps = ResearchGraphDeps(ollama=_StubOllama(), search_provider=p1)  # type: ignore[arg-type]
    node = make_search_node(deps)
    out = await node(
        {
            "raw_question": "Q",
            "research_plan": {"planned_queries": ["q1", "q2"]},
            "pending_queries": ["q1", "q2"],
            "max_searches": 5,
        }
    )
    assert len(out["raw_search_results"]) == 1
    rec = out["raw_search_results"][0]
    assert set(rec["matched_queries"]) == {"q1", "q2"}
    assert out["execution_diagnostics"]["search"]["duplicate_hits_skipped"] == 1


@pytest.mark.asyncio
async def test_p701_source_collection_caps_blocked_records_for_memory_safety() -> None:
    p1 = _FakeProvider("duckduckgo", [[]])
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=p1,
        resolve_dns_for_fetch=False,
    )
    node = make_source_collection_node(deps)
    raw = [{"url": f"http://127.0.0.1/item-{i}", "title": f"bad-{i}"} for i in range(10)]
    out = await node({"max_sources": 2, "raw_search_results": raw})
    # max_blocked_records = max_sources * 2 = 4; total_blocked counts persisted blocked records
    blocked = [s for s in out["sources"] if s["status"] == "blocked"]
    assert len(blocked) == 4
    assert out["execution_diagnostics"]["source_collection"]["blocked_this_batch"] == 10
    assert out["execution_diagnostics"]["source_collection"]["blocked_count"] == 4


def test_p701_persist_terminal_state_preserves_diagnostics_on_failed_exit(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Failed exit diagnostics preservation test", auto_start=False),
        )
        tid = task.id

    _persist_terminal_state(
        task_id=tid,
        execution_id=None,
        thread_id=None,
        provider_name="tavily",
        final_status="failed",
        failure_msg="Provider timeout",
        duration_ms=150,
        final_state=None,
    )
    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        assert reloaded.status == "failed"
        assert reloaded.execution_diagnostics["terminal"]["execution_status"] == "failed"
        assert reloaded.execution_diagnostics["terminal"]["stop_reason"] == "workflow_failed"

