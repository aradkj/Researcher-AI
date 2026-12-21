"""Wave 4.5.2 regression tests: fallback failure semantics and empty-result integrity.

Covers:
1. Primary empty -> secondary transient timeout
2. Primary empty -> secondary HTTP 503
3. Primary empty -> secondary transient failure -> third provider succeeds
4. Primary empty -> secondary empty
5. Primary transient failure -> secondary empty
6. All providers transiently fail
7. Authentication failure remains immediate
8. Attempt limit reached after an earlier empty response
9. `last_attempts` accurately describes every attempted provider
10. `last_provider_used` is reset and remains accurate across calls
11. Search-node `executed_query_metadata` reports the correct outcome
12. Search-node SSE telemetry does not classify an unresolved failure as a definitive empty result
13. No exception secrets or raw credential-bearing response bodies appear in provider_attempts
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from app.agents.nodes.common import ResearchGraphDeps
from app.agents.nodes.search import make_search_node
from app.integrations.search.providers import (
    FallbackSearchProvider,
    SearchAuthError,
    SearchResultItem,
    SearchTransientError,
)


class _FakeProvider:
    def __init__(
        self,
        name: str,
        *,
        configured: bool = True,
        results: list[SearchResultItem] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.name = name
        self._configured = configured
        self._results = results or []
        self._error = error
        self.calls: list[str] = []

    def is_configured(self) -> bool:
        return self._configured

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.calls.append(query)
        if self._error is not None:
            raise self._error
        return list(self._results[:max_results])


def _make_hit(url: str, provider: str, title: str = "Title", snippet: str = "Snippet") -> SearchResultItem:
    return SearchResultItem(title=title, url=url, snippet=snippet, provider=provider)


def _make_deps(provider: Any, events: list[dict[str, Any]], *, max_results: int = 5) -> ResearchGraphDeps:
    async def on_event(stage: str, level: str, message: str, progress: int, payload: dict[str, Any]) -> None:
        events.append(
            {
                "stage": stage,
                "level": level,
                "message": message,
                "progress": progress,
                "payload": payload,
            }
        )

    return ResearchGraphDeps(
        ollama=MagicMock(),
        search_provider=provider,
        search_max_results=max_results,
        resolve_dns_for_fetch=False,
        emit_event=on_event,
    )


def _initial_state(query: str) -> dict[str, Any]:
    return {
        "raw_question": query,
        "question_language": "en",
        "pending_queries": [query],
        "pending_query_metadata": [],
        "executed_queries": [],
        "executed_query_metadata": [],
        "raw_search_results": [],
        "search_errors": [],
        "events": [],
        "iteration": 0,
        "searches_executed": 0,
    }


@pytest.mark.asyncio
async def test_primary_empty_then_secondary_timeout_raises_transient_error() -> None:
    p1 = _FakeProvider("tavily", results=[])
    p2 = _FakeProvider("duckduckgo", error=SearchTransientError("DuckDuckGo search timed out"))
    fb = FallbackSearchProvider([p1, p2], fallback_on_empty=True)

    with pytest.raises(SearchTransientError, match="unresolved transient"):
        await fb.search("postgresql wal")

    assert fb.last_provider_used == ""
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "duckduckgo", "outcome": "transient_error"},
    ]
    assert p1.calls == ["postgresql wal"]
    assert p2.calls == ["postgresql wal"]


@pytest.mark.asyncio
async def test_primary_empty_then_secondary_http_503_raises_transient_error() -> None:
    p1 = _FakeProvider("tavily", results=[])
    p2 = _FakeProvider(
        "duckduckgo",
        error=SearchTransientError("DuckDuckGo search rate-limited or blocked (HTTP 503)."),
    )
    fb = FallbackSearchProvider([p1, p2], fallback_on_empty=True)

    with pytest.raises(SearchTransientError, match="503"):
        await fb.search("python 3.12")

    assert fb.last_provider_used == ""
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "duckduckgo", "outcome": "transient_error"},
    ]


@pytest.mark.asyncio
async def test_primary_empty_secondary_transient_third_succeeds() -> None:
    hit = _make_hit("https://example.org/pep-684", "duckduckgo", title="PEP 684")
    p1 = _FakeProvider("tavily", results=[])
    p2 = _FakeProvider("brave", error=SearchTransientError("HTTP 503"))
    p3 = _FakeProvider("duckduckgo", results=[hit])
    fb = FallbackSearchProvider([p1, p2, p3], fallback_on_empty=True, max_provider_attempts=3)

    res = await fb.search("PEP 684")

    assert len(res) == 1
    assert res[0].provider == "duckduckgo"
    assert fb.last_provider_used == "duckduckgo"
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "brave", "outcome": "transient_error"},
        {"provider": "duckduckgo", "outcome": "ok"},
    ]


@pytest.mark.asyncio
async def test_primary_empty_and_secondary_empty_returns_empty_list() -> None:
    p1 = _FakeProvider("tavily", results=[])
    p2 = _FakeProvider("duckduckgo", results=[])
    fb = FallbackSearchProvider([p1, p2], fallback_on_empty=True)

    res = await fb.search("no matching documents")

    assert res == []
    assert fb.last_provider_used == ""
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "duckduckgo", "outcome": "empty"},
    ]


@pytest.mark.asyncio
async def test_primary_transient_then_secondary_empty_preserves_failure() -> None:
    p1 = _FakeProvider("tavily", error=SearchTransientError("Tavily timeout"))
    p2 = _FakeProvider("duckduckgo", results=[])
    fb = FallbackSearchProvider([p1, p2], fallback_on_empty=False)

    with pytest.raises(SearchTransientError, match="unresolved transient"):
        await fb.search("tls 1.3 handshake")

    assert fb.last_provider_used == ""
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "transient_error"},
        {"provider": "duckduckgo", "outcome": "empty"},
    ]


@pytest.mark.asyncio
async def test_all_providers_transiently_fail_raises_transient_error() -> None:
    p1 = _FakeProvider("tavily", error=SearchTransientError("timeout"))
    p2 = _FakeProvider("duckduckgo", error=SearchTransientError("HTTP 503"))
    fb = FallbackSearchProvider([p1, p2], fallback_on_empty=True)

    with pytest.raises(SearchTransientError, match="All search providers failed"):
        await fb.search("all fail")

    assert fb.last_provider_used == ""
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "transient_error"},
        {"provider": "duckduckgo", "outcome": "transient_error"},
    ]


@pytest.mark.asyncio
async def test_auth_error_after_empty_remains_immediate() -> None:
    p1 = _FakeProvider("tavily", results=[])
    p2 = _FakeProvider("brave", error=SearchAuthError("401 invalid api key"))
    p3 = _FakeProvider("duckduckgo", results=[_make_hit("https://example.org/x", "duckduckgo")])
    fb = FallbackSearchProvider([p1, p2, p3], fallback_on_empty=True, max_provider_attempts=3)

    with pytest.raises(SearchAuthError, match="401"):
        await fb.search("auth immediate")

    assert p3.calls == []
    assert fb.last_provider_used == ""
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "brave", "outcome": "auth_error"},
    ]


@pytest.mark.asyncio
async def test_attempt_limit_after_empty_does_not_return_definitive_empty() -> None:
    p1 = _FakeProvider("tavily", results=[])
    p2 = _FakeProvider("brave", results=[])
    p3 = _FakeProvider("duckduckgo", results=[_make_hit("https://example.org/ok", "duckduckgo")])
    fb = FallbackSearchProvider([p1, p2, p3], fallback_on_empty=True, max_provider_attempts=2)

    with pytest.raises(SearchTransientError, match="max_provider_attempts=2"):
        await fb.search("bounded chain")

    assert p1.calls == ["bounded chain"]
    assert p2.calls == ["bounded chain"]
    assert p3.calls == []
    assert fb.last_provider_used == ""
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "brave", "outcome": "empty"},
    ]


@pytest.mark.asyncio
async def test_unconfigured_trailing_provider_does_not_mark_chain_incomplete() -> None:
    p1 = _FakeProvider("tavily", results=[])
    p2 = _FakeProvider("brave", results=[])
    p3 = _FakeProvider("duckduckgo", configured=False)
    fb = FallbackSearchProvider([p1, p2, p3], fallback_on_empty=True, max_provider_attempts=2)

    res = await fb.search("unconfigured tail")

    assert res == []
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "brave", "outcome": "empty"},
        {"provider": "duckduckgo", "outcome": "skipped_unconfigured"},
    ]


@pytest.mark.asyncio
async def test_last_provider_used_is_reset_across_calls() -> None:
    hit = _make_hit("https://example.org/1", "tavily")

    class _ToggleProvider:
        name = "tavily"

        def __init__(self) -> None:
            self.fail = False

        def is_configured(self) -> bool:
            return True

        async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
            if self.fail:
                return []
            return [hit]

    primary = _ToggleProvider()
    secondary = _FakeProvider("duckduckgo", error=SearchTransientError("HTTP 503"))
    fb = FallbackSearchProvider([primary, secondary], fallback_on_empty=True)

    # First call succeeds via tavily
    res1 = await fb.search("first")
    assert len(res1) == 1
    assert fb.last_provider_used == "tavily"

    # Second call sees primary empty -> secondary transient error -> must reset last_provider_used
    primary.fail = True
    with pytest.raises(SearchTransientError):
        await fb.search("second")

    assert fb.last_provider_used == ""
    assert fb.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "duckduckgo", "outcome": "transient_error"},
    ]


@pytest.mark.asyncio
async def test_search_node_metadata_and_sse_report_error_not_empty_for_incomplete_chain() -> None:
    secret_token = "sk-live-secret-999999"
    events: list[dict[str, Any]] = []
    fb = FallbackSearchProvider(
        [
            _FakeProvider("tavily", results=[]),
            _FakeProvider(
                "duckduckgo",
                error=SearchTransientError(f"upstream 503 body={secret_token}"),
            ),
        ],
        fallback_on_empty=True,
    )
    node = make_search_node(_make_deps(fb, events))
    out = await node(_initial_state("unresolved fallback query"))

    meta = out["executed_query_metadata"][0]
    assert meta["outcome"] == "error"
    assert meta["actual_provider"] == ""
    assert meta["configured_provider"] == "tavily"
    assert meta["provider_attempts"] == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "duckduckgo", "outcome": "transient_error"},
    ]
    assert secret_token not in str(meta["provider_attempts"])

    payload = events[-1]["payload"]
    assert payload["empty_queries_count"] == 0
    assert payload["errors_count"] == 1
    assert payload["actual_providers"] == []
    assert payload["query_metadata"][0]["outcome"] == "error"
    assert secret_token not in str(payload["query_metadata"][0]["provider_attempts"])


@pytest.mark.asyncio
async def test_search_node_metadata_and_sse_report_error_for_attempt_limit_after_empty() -> None:
    events: list[dict[str, Any]] = []
    fb = FallbackSearchProvider(
        [
            _FakeProvider("tavily", results=[]),
            _FakeProvider("brave", results=[]),
            _FakeProvider("duckduckgo", results=[_make_hit("https://example.org/hit", "duckduckgo")]),
        ],
        fallback_on_empty=True,
        max_provider_attempts=2,
    )
    node = make_search_node(_make_deps(fb, events))
    out = await node(_initial_state("attempt limited empty"))

    meta = out["executed_query_metadata"][0]
    assert meta["outcome"] == "error"
    assert meta["actual_provider"] == ""
    assert meta["provider_attempts"] == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "brave", "outcome": "empty"},
    ]
    payload = events[-1]["payload"]
    assert payload["empty_queries_count"] == 0
    assert payload["errors_count"] == 1
    assert payload["actual_providers"] == []
