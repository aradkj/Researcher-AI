"""Wave 4.5.1 regression tests:
- Finding 1: Runtime empty-result fallback setting wired from config/settings -> research_service -> build_search_provider
- Finding 2: Actual per-query provider provenance across SearchResultItem, raw_search_results, executed_query_metadata, and SSE
- Finding 3: Multi-query and multi-provider attribution preservation across canonical URL deduplication & source collection
- Finding 4: Persian technical token preservation in _simplify_query()
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from app.agents.nodes.common import ResearchGraphDeps
from app.agents.nodes.search import make_search_node
from app.agents.nodes.source_collection import make_source_collection_node
from app.agents.tools.web_extractor import SourceMetadata
from app.core.config import Settings
from app.integrations.search.providers import (
    FallbackSearchProvider,
    SearchAuthError,
    SearchResultItem,
    SearchTransientError,
    _simplify_query,
    build_search_provider,
)
from app.schemas.api import SettingsOut, SettingsUpdateRequest
from app.services.settings_service import OVERRIDE_KEYS, build_settings_out


class _FakeProvider:
    def __init__(
        self,
        name: str,
        *,
        results: list[SearchResultItem] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.name = name
        self._results = results or []
        self._error = error
        self.calls: list[str] = []

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.calls.append(query)
        if self._error is not None:
            raise self._error
        return list(self._results[:max_results])


def _make_hit(url: str, provider: str, title: str = "Title", snippet: str = "Snippet") -> SearchResultItem:
    return SearchResultItem(
        title=title,
        url=url,
        snippet=snippet,
        provider=provider,
    )


def _make_deps(
    provider: Any,
    events: list[dict[str, Any]],
    *,
    max_searches: int = 10,
    max_results: int = 5,
    http_client: Any = None,
) -> ResearchGraphDeps:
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


# ---------------------------------------------------------------------------
# Finding 1: Runtime empty-result fallback configuration & wiring
# ---------------------------------------------------------------------------


def test_settings_default_search_fallback_on_empty_is_false() -> None:
    s = Settings()
    assert s.search_fallback_on_empty is False
    assert "search_fallback_on_empty" in OVERRIDE_KEYS
    assert SettingsOut.model_fields["search_fallback_on_empty"].default is False
    req = SettingsUpdateRequest(search_fallback_on_empty=True)
    assert req.search_fallback_on_empty is True


def test_build_settings_out_includes_search_fallback_on_empty() -> None:
    db = MagicMock()
    db.query.return_value.all.return_value = []
    out = build_settings_out(db, Settings(search_fallback_on_empty=True))
    assert out.search_fallback_on_empty is True


def test_build_search_provider_respects_fallback_on_empty_flag() -> None:
    p_default = build_search_provider("tavily", tavily_api_key="tvly-test", brave_api_key="")
    assert isinstance(p_default, FallbackSearchProvider)
    assert p_default.fallback_on_empty is False
    assert [p.name for p in p_default.providers] == ["tavily", "duckduckgo"]

    p_enabled = build_search_provider(
        "tavily",
        tavily_api_key="tvly-test",
        brave_api_key="",
        fallback_on_empty=True,
    )
    assert isinstance(p_enabled, FallbackSearchProvider)
    assert p_enabled.fallback_on_empty is True

    p_brave = build_search_provider(
        "brave",
        tavily_api_key="",
        brave_api_key="brave-test",
        fallback_on_empty=True,
    )
    assert isinstance(p_brave, FallbackSearchProvider)
    assert p_brave.fallback_on_empty is True
    assert [p.name for p in p_brave.providers] == ["brave", "duckduckgo"]


@pytest.mark.asyncio
async def test_fallback_on_empty_tavily_and_brave_behavior() -> None:
    ddg_hit = _make_hit("https://example.org/doc", "duckduckgo", title="DDG Hit")

    # Tavily empty -> DDG when enabled
    tavily_empty = _FakeProvider("tavily", results=[])
    ddg_ok = _FakeProvider("duckduckgo", results=[ddg_hit])
    fb_enabled = FallbackSearchProvider([tavily_empty, ddg_ok], fallback_on_empty=True)
    res = await fb_enabled.search("python gil")
    assert len(res) == 1
    assert res[0].provider == "duckduckgo"
    assert fb_enabled.last_provider_used == "duckduckgo"
    assert tavily_empty.calls == ["python gil"]
    assert ddg_ok.calls == ["python gil"]
    assert fb_enabled.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "duckduckgo", "outcome": "ok"},
    ]

    # Brave empty -> DDG when enabled
    brave_empty = _FakeProvider("brave", results=[])
    ddg_ok2 = _FakeProvider("duckduckgo", results=[ddg_hit])
    fb_brave = FallbackSearchProvider([brave_empty, ddg_ok2], fallback_on_empty=True)
    res_b = await fb_brave.search("postgres wal")
    assert len(res_b) == 1
    assert fb_brave.last_provider_used == "duckduckgo"
    assert ddg_ok2.calls == ["postgres wal"]

    # Empty fallback disabled -> no secondary request
    tavily_empty2 = _FakeProvider("tavily", results=[])
    ddg_never = _FakeProvider("duckduckgo", results=[ddg_hit])
    fb_disabled = FallbackSearchProvider([tavily_empty2, ddg_never], fallback_on_empty=False)
    res_d = await fb_disabled.search("python gil")
    assert res_d == []
    assert ddg_never.calls == []
    assert fb_disabled.last_provider_used == ""
    assert fb_disabled.last_attempts == [{"provider": "tavily", "outcome": "empty"}]


@pytest.mark.asyncio
async def test_fallback_transient_auth_and_attempt_limit() -> None:
    hit = _make_hit("https://example.org/r", "duckduckgo")

    # Transient error falls back
    t_err = _FakeProvider("tavily", error=SearchTransientError("timeout"))
    ddg = _FakeProvider("duckduckgo", results=[hit])
    fb_t = FallbackSearchProvider([t_err, ddg], fallback_on_empty=False)
    res = await fb_t.search("q1")
    assert len(res) == 1
    assert fb_t.last_provider_used == "duckduckgo"
    assert fb_t.last_attempts == [
        {"provider": "tavily", "outcome": "transient_error"},
        {"provider": "duckduckgo", "outcome": "ok"},
    ]

    # Auth error raises immediately without silent fallback
    t_auth = _FakeProvider("tavily", error=SearchAuthError("401 invalid key"))
    ddg_skip = _FakeProvider("duckduckgo", results=[hit])
    fb_auth = FallbackSearchProvider([t_auth, ddg_skip], fallback_on_empty=True)
    with pytest.raises(SearchAuthError):
        await fb_auth.search("q2")
    assert ddg_skip.calls == []
    assert fb_auth.last_attempts == [{"provider": "tavily", "outcome": "auth_error"}]

    # Attempt limit enforced
    p1 = _FakeProvider("tavily", error=SearchTransientError("503"))
    p2 = _FakeProvider("brave", error=SearchTransientError("429"))
    p3 = _FakeProvider("duckduckgo", results=[hit])
    fb_cap = FallbackSearchProvider([p1, p2, p3], fallback_on_empty=True, max_provider_attempts=2)
    with pytest.raises(SearchTransientError):
        await fb_cap.search("q3")
    assert p1.calls == ["q3"]
    assert p2.calls == ["q3"]
    assert p3.calls == []
    assert len(fb_cap.last_attempts) == 2


def test_research_service_passes_search_fallback_on_empty_to_build_search_provider() -> None:
    """Inspect research_service.py wiring without requiring live DB/Ollama."""
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "app" / "services" / "research_service.py"
    text = src.read_text(encoding="utf-8")
    assert '"search_fallback_on_empty": bool(effective.get("search_fallback_on_empty", False))' in text
    assert 'fallback_on_empty=bool(claimed.get("search_fallback_on_empty", False))' in text


# ---------------------------------------------------------------------------
# Finding 2: Actual per-query provider provenance
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_node_provider_provenance_across_all_outcomes() -> None:
    # 1. Primary ok
    events: list[dict[str, Any]] = []
    primary = _FakeProvider("tavily", results=[_make_hit("https://a.example/1", "tavily")])
    secondary = _FakeProvider("duckduckgo", results=[_make_hit("https://b.example/2", "duckduckgo")])
    fb = FallbackSearchProvider([primary, secondary], fallback_on_empty=True)
    node = make_search_node(_make_deps(fb, events))
    out = await node(
        {
            "raw_question": "PostgreSQL 16 WAL",
            "question_language": "en",
            "pending_queries": ["PostgreSQL 16 WAL"],
            "pending_query_metadata": [{"query": "PostgreSQL 16 WAL", "origin": "original", "language": "en"}],
            "executed_queries": [],
            "executed_query_metadata": [],
            "raw_search_results": [],
            "search_errors": [],
            "events": [],
            "iteration": 0,
            "searches_executed": 0,
        }
    )
    meta = out["executed_query_metadata"][0]
    assert meta["provider"] == "tavily"
    assert meta["configured_provider"] == "tavily"
    assert meta["actual_provider"] == "tavily"
    assert meta["provider_attempts"] == [{"provider": "tavily", "outcome": "ok"}]
    assert out["raw_search_results"][0]["provider"] == "tavily"
    assert events[-1]["payload"]["configured_provider"] == "tavily"
    assert events[-1]["payload"]["actual_providers"] == ["tavily"]
    assert "via tavily" in events[-1]["message"]

    # 2. Primary empty -> secondary ok
    events2: list[dict[str, Any]] = []
    fb2 = FallbackSearchProvider(
        [
            _FakeProvider("tavily", results=[]),
            _FakeProvider("duckduckgo", results=[_make_hit("https://c.example/3", "duckduckgo")]),
        ],
        fallback_on_empty=True,
    )
    out2 = await make_search_node(_make_deps(fb2, events2))(
        {
            "raw_question": "Python 3.12 PEP 684",
            "question_language": "en",
            "pending_queries": ["Python 3.12 PEP 684"],
            "pending_query_metadata": [],
            "executed_queries": [],
            "executed_query_metadata": [],
            "raw_search_results": [],
            "search_errors": [],
            "events": [],
            "iteration": 0,
            "searches_executed": 0,
        }
    )
    meta2 = out2["executed_query_metadata"][0]
    assert meta2["configured_provider"] == "tavily"
    assert meta2["actual_provider"] == "duckduckgo"
    assert meta2["provider"] == "duckduckgo"
    assert meta2["provider_attempts"] == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "duckduckgo", "outcome": "ok"},
    ]
    assert out2["raw_search_results"][0]["provider"] == "duckduckgo"
    assert events2[-1]["payload"]["configured_provider"] == "tavily"
    assert events2[-1]["payload"]["actual_providers"] == ["duckduckgo"]
    assert "via duckduckgo" in events2[-1]["message"]

    # 3. Primary transient error -> secondary ok
    events3: list[dict[str, Any]] = []
    fb3 = FallbackSearchProvider(
        [
            _FakeProvider("tavily", error=SearchTransientError("502")),
            _FakeProvider("duckduckgo", results=[_make_hit("https://d.example/4", "duckduckgo")]),
        ],
        fallback_on_empty=False,
    )
    out3 = await make_search_node(_make_deps(fb3, events3))(
        {
            "raw_question": "TLS 1.3",
            "question_language": "en",
            "pending_queries": ["TLS 1.3"],
            "pending_query_metadata": [],
            "executed_queries": [],
            "executed_query_metadata": [],
            "raw_search_results": [],
            "search_errors": [],
            "events": [],
            "iteration": 0,
            "searches_executed": 0,
        }
    )
    assert out3["executed_query_metadata"][0]["actual_provider"] == "duckduckgo"
    assert out3["executed_query_metadata"][0]["provider"] == "duckduckgo"
    assert events3[-1]["payload"]["actual_providers"] == ["duckduckgo"]

    # 4. All empty
    events4: list[dict[str, Any]] = []
    fb4 = FallbackSearchProvider(
        [_FakeProvider("tavily", results=[]), _FakeProvider("duckduckgo", results=[])],
        fallback_on_empty=True,
    )
    out4 = await make_search_node(_make_deps(fb4, events4))(
        {
            "raw_question": "no results query",
            "question_language": "en",
            "pending_queries": ["no results query"],
            "pending_query_metadata": [],
            "executed_queries": [],
            "executed_query_metadata": [],
            "raw_search_results": [],
            "search_errors": [],
            "events": [],
            "iteration": 0,
            "searches_executed": 0,
        }
    )
    meta4 = out4["executed_query_metadata"][0]
    assert meta4["outcome"] == "empty"
    assert meta4["actual_provider"] == ""
    assert meta4["configured_provider"] == "tavily"
    assert events4[-1]["payload"]["actual_providers"] == []

    # 5. Auth error captured without leaking fallback hit
    events5: list[dict[str, Any]] = []
    fb5 = FallbackSearchProvider(
        [
            _FakeProvider("tavily", error=SearchAuthError("401 unauthorized")),
            _FakeProvider("duckduckgo", results=[_make_hit("https://e.example/5", "duckduckgo")]),
        ],
        fallback_on_empty=True,
    )
    out5 = await make_search_node(_make_deps(fb5, events5))(
        {
            "raw_question": "auth test",
            "question_language": "en",
            "pending_queries": ["auth test"],
            "pending_query_metadata": [],
            "executed_queries": [],
            "executed_query_metadata": [],
            "raw_search_results": [],
            "search_errors": [],
            "events": [],
            "iteration": 0,
            "searches_executed": 0,
        }
    )
    meta5 = out5["executed_query_metadata"][0]
    assert meta5["outcome"] == "error"
    assert meta5["actual_provider"] == ""
    assert meta5["provider_attempts"] == [{"provider": "tavily", "outcome": "auth_error"}]
    assert out5["raw_search_results"] == []
    assert any("401" in e for e in out5["search_errors"])


# ---------------------------------------------------------------------------
# Finding 3: Multi-query and multi-provider canonical URL attribution
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_canonical_url_dedup_preserves_queries_providers_and_metadata() -> None:
    events: list[dict[str, Any]] = []
    # Query 1 hits via tavily with tracking params; Query 2 hits same canonical URL via duckduckgo
    class _SwitchingProvider:
        name = "tavily"

        def __init__(self) -> None:
            self.last_provider_used = ""
            self.last_attempts: list[dict[str, str]] = []

        def is_configured(self) -> bool:
            return True

        async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
            if "first" in query:
                self.last_provider_used = "tavily"
                self.last_attempts = [{"provider": "tavily", "outcome": "ok"}]
                return [
                    _make_hit(
                        "https://docs.python.org/3/whatsnew/3.12.html?utm_source=x#top",
                        "tavily",
                        title="Original Title",
                        snippet="Original Snippet",
                    ),
                    _make_hit(
                        "https://docs.python.org/3/library/asyncio.html",
                        "tavily",
                        title="Asyncio Docs",
                        snippet="Asyncio Snippet",
                    ),
                ]
            self.last_provider_used = "duckduckgo"
            self.last_attempts = [
                {"provider": "tavily", "outcome": "empty"},
                {"provider": "duckduckgo", "outcome": "ok"},
            ]
            return [
                _make_hit(
                    "https://docs.python.org/3/whatsnew/3.12.html?fbclid=123#section",
                    "duckduckgo",
                    title="Overwritten Title Should Not Win",
                    snippet="Overwritten Snippet Should Not Win",
                )
            ]

    node = make_search_node(_make_deps(_SwitchingProvider(), events))
    out = await node(
        {
            "raw_question": "Python 3.12 features",
            "question_language": "en",
            "pending_queries": ["first query", "second query"],
            "pending_query_metadata": [],
            "executed_queries": [],
            "executed_query_metadata": [],
            "raw_search_results": [],
            "search_errors": [],
            "events": [],
            "iteration": 0,
            "searches_executed": 0,
        }
    )
    results = out["raw_search_results"]
    # Distinct URLs from same registrable domain remain separate (2 records, not 1)
    assert len(results) == 2
    first = results[0]
    assert first["title"] == "Original Title"
    assert first["snippet"] == "Original Snippet"
    assert first["query_used"] == "first query"
    assert first["provider"] == "tavily"
    assert first["matched_queries"] == ["first query", "second query"]
    assert first["matched_providers"] == ["tavily", "duckduckgo"]
    assert len(first["query_attributions"]) == 2
    assert events[-1]["payload"]["duplicate_hits_skipped"] == 1
    assert events[-1]["payload"]["unique_canonical_urls"] == 2
    assert events[-1]["payload"]["unique_registrable_domains"] == 1

    # Re-running with same state (simulating checkpoint resume) does not duplicate associations
    out_resume = await node(
        {
            **out,
            "pending_queries": ["second query"],
            "pending_query_metadata": [],
        }
    )
    first_after = out_resume["raw_search_results"][0]
    assert first_after["matched_queries"] == ["first query", "second query"]
    assert first_after["matched_providers"] == ["tavily", "duckduckgo"]
    assert len(first_after["query_attributions"]) == 2

    # Source collection forwards matched_queries / matched_providers / query_attributions
    async def fake_fetch_metadata(*args: Any, **kwargs: Any) -> SourceMetadata:
        url = str(args[0]) if args else str(kwargs.get("url", ""))
        return SourceMetadata(
            extracted_text="Python 3.12 documentation content.",
            final_url=url,
            canonical_url=url,
            http_status=200,
            content_type="text/html",
        )

    coll_out = await make_source_collection_node(
        _make_deps(_SwitchingProvider(), []),
        fetch_metadata_fn=fake_fetch_metadata,
    )(
        {
            "raw_search_results": results,
            "sources": [],
            "failed_sources": [],
            "events": [],
            "search_errors": [],
        }
    )
    assert len(coll_out["sources"]) == 2
    assert coll_out["sources"][0]["matched_queries"] == ["first query", "second query"]
    assert coll_out["sources"][0]["matched_providers"] == ["tavily", "duckduckgo"]
    assert len(coll_out["sources"][0]["query_attributions"]) == 2


# ---------------------------------------------------------------------------
# Finding 4: Persian technical token preservation in _simplify_query()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "expected_tokens"),
    [
        (
            "معماری و تغییرات دقیق مفسر جداگانه در PEP 684 چیست؟",
            ["PEP", "684"],
        ),
        (
            "مقایسه سرعت و مصرف حافظه در نسخه جدید Python 3.12 نسبت به قبل",
            ["Python", "3.12"],
        ),
        (
            "چگونه ایندکس‌های ترکیبی در پایگاه داده PostgreSQL 16 کار می‌کنند؟",
            ["PostgreSQL", "16"],
        ),
        (
            "نحوه بازیابی خودکار تراکنش‌ها و لاگ‌نویسی WAL در سرور",
            ["WAL"],
        ),
        (
            "بررسی امنیت و کاهش تأخیر در پروتکل رمزنگاری TLS 1.3 چیست",
            ["TLS", "1.3"],
        ),
        (
            "تفاوت عملکردی کامل سیستم قدیمی با زوربلکس نسخه ۹۹ چیست؟",
            ["۹۹"],
        ),
    ],
)
def test_simplify_query_preserves_persian_technical_and_numeric_tokens(
    query: str,
    expected_tokens: list[str],
) -> None:
    simplified = _simplify_query(query, max_words=6)
    for token in expected_tokens:
        assert token in simplified, f"Expected {token!r} in {simplified!r}"
    # Must never transliterate or drop Persian tokens into English-only text
    assert any("\u0600" <= ch <= "\u06ff" for ch in simplified)


def test_simplify_query_normalizes_arabic_yeh_and_kaf_and_handles_collisions() -> None:
    q_arabic = "مقايسه كارايي پایگاه داده PostgreSQL 16"
    q_persian = "مقایسه کارایی پایگاه داده PostgreSQL 16"
    assert _simplify_query(q_arabic) == _simplify_query(q_persian)
    assert "ي" not in _simplify_query(q_arabic)
    assert "ك" not in _simplify_query(q_arabic)
