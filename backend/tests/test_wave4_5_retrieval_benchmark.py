"""Wave 4.5 deterministic retrieval-quality benchmark and regression suite.

Covers all 17 Phase F categories strictly offline with deterministic fixtures / mocked HTTP:
no live search network calls are performed by these tests.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest
from app.agents.checkpointer import SQLAlchemyCheckpointSaver
from app.agents.multilingual import (
    QueryMetadata,
    dedupe_query_metadata,
    detect_language,
)
from app.agents.nodes import (
    ResearchGraphDeps,
    make_intake_node,
    make_planning_node,
    make_search_node,
)
from app.agents.research_quality import VerificationResult, calibrate_confidence
from app.db.base import Base
from app.integrations.ollama.client import OllamaGenerationResult
from app.integrations.search.providers import (
    BraveSearchProvider,
    DuckDuckGoSearchProvider,
    FallbackSearchProvider,
    SearchAuthError,
    SearchResultItem,
    SearchTransientError,
    TavilySearchProvider,
    _simplify_query,
    build_search_provider,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


class _FakeLLM:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    async def chat(self, model: str, messages: list[dict[str, str]], **_kw: Any) -> OllamaGenerationResult:
        return OllamaGenerationResult(model=model, content=json.dumps(self.payload, ensure_ascii=False), latency_ms=1)


class _StubProvider:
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
        return self._results[:max_results]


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
    Base.metadata.drop_all(engine)
    engine.dispose()


# ---------------------------------------------------------------------------
# Categories 1–8: Persian, mixed, acronym, English, Arabic-unknown, short/long
# ---------------------------------------------------------------------------


def test_w45_persian_simplify_query_removes_fillers_and_preserves_tech_terms() -> None:
    # Cat 1 & 2: Native Persian full-sentence & technical question
    full_fa = "مزایای استفاده از شاخص‌گذاری در پایگاه‌داده رابطه‌ای برای بهبود سرعت جستجو چیست؟"
    s_fa = _simplify_query(full_fa, max_words=6)
    assert s_fa != full_fa
    assert "شاخص‌گذاری" in s_fa
    assert "پایگاه‌داده" in s_fa
    assert "چیست" not in s_fa
    assert "مزایای" not in s_fa
    assert "؟" not in s_fa

    # Cat 3 & 4: Persian with English acronyms, product names, and version numbers
    mixed = "مکانیسم Write-Ahead Logging (WAL) در PostgreSQL 16 چگونه دوام داده را تضمین می‌کند؟"
    s_mix = _simplify_query(mixed, max_words=6)
    assert "Write-Ahead" in s_mix
    assert "WAL" in s_mix
    assert "PostgreSQL" in s_mix
    assert "16" in s_mix
    assert "چگونه" not in s_mix

    # Arabic yeh/kaf normalization
    assert "ی" in _simplify_query("مقايسه كتاب‌های فنی چیست؟")
    assert "ک" in _simplify_query("مقايسه كتاب‌های فنی چیست؟")

    # Cat 5: English-only query
    en_q = "What is the difference between B-tree and GIN index in PostgreSQL?"
    s_en = _simplify_query(en_q, max_words=6)
    assert "B-tree" in s_en and "GIN" in s_en and "PostgreSQL" in s_en
    assert len(s_en.split()) <= 6

    # Cat 6: Arabic-script unknown-language classification stays honest (`unknown`)
    ar_q = "ما هي أفضل طريقة لتحسين أداء قاعدة البيانات في هذا النظام؟"
    assert detect_language(ar_q)[0] == "unknown"

    # Cat 7: Short keyword query is NOT destructively altered
    assert _simplify_query("PostgreSQL WAL") == "PostgreSQL WAL"
    assert _simplify_query("TLS 1.3") == "TLS 1.3"

    # Cat 8: Long natural-language query is capped
    long_en = "Can you please explain in detail how Write-Ahead Logging ensures crash durability during sudden power failure in PostgreSQL 16?"
    assert len(_simplify_query(long_en, max_words=6).split()) == 6


@pytest.mark.asyncio
async def test_w45_ddg_persian_empty_first_triggers_meaningful_simplified_retry() -> None:
    """Cat 1 & 9: Full Persian sentence returns 0 hits; simplified Persian retry recovers hits."""
    queries_sent: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        # Parse form body `q=...`
        from urllib.parse import parse_qs

        q = parse_qs(req.content.decode("utf-8"))["q"][0]
        queries_sent.append(q)
        if len(queries_sent) == 1:
            return httpx.Response(200, content=b"<html><body>No results</body></html>")
        html = (
            "<table><tr><td><a class='result-link' href='https://fa.example.org/wal'>"
            "مستندات WAL</a></td></tr><tr><td class='result-snippet'>توضیح فارسی</td></tr></table>"
        ).encode()
        return httpx.Response(200, content=html)

    full_fa = "مکانیسم Write-Ahead Logging (WAL) در PostgreSQL 16 چگونه دوام داده را تضمین می‌کند؟"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ddg = DuckDuckGoSearchProvider(client=client)
        hits = await ddg.search(full_fa, max_results=5)

    assert len(queries_sent) == 2
    assert queries_sent[0] == full_fa
    assert queries_sent[1] != full_fa
    assert "WAL" in queries_sent[1] and "PostgreSQL" in queries_sent[1]
    assert len(hits) == 1 and hits[0].url == "https://fa.example.org/wal"


@pytest.mark.asyncio
async def test_w45_ddg_short_empty_query_does_not_issue_duplicate_http_call() -> None:
    """No redundant retry when `_simplify_query(query)` yields identical text."""
    calls = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=b"<html><body>No results</body></html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ddg = DuckDuckGoSearchProvider(client=client)
        assert await ddg.search("ZorblaxDB v99", max_results=5) == []
    assert calls == 1


# ---------------------------------------------------------------------------
# Categories 10–11: Duplicate canonical URLs & single-domain diversity honesty
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_w45_search_deduplicates_canonical_urls_and_reports_diversity() -> None:
    """Cat 10 & 11: Duplicate URLs across queries are skipped; same-domain subdomains collapse."""
    hits = [
        SearchResultItem(
            title="Docs 1",
            url="https://docs.python.org/3/library/asyncio.html?utm_source=ddg#top",
            snippet="s1",
            provider="mock",
        ),
        SearchResultItem(
            title="Docs 1 Dup",
            url="https://docs.python.org/3/library/asyncio.html",
            snippet="s1 dup",
            provider="mock",
        ),
        SearchResultItem(
            title="PEPs",
            url="https://peps.python.org/pep-0492/",
            snippet="s2",
            provider="mock",
        ),
    ]
    provider = _StubProvider("mock", results=hits)
    deps = ResearchGraphDeps(ollama=_FakeLLM({}), search_provider=provider)  # type: ignore[arg-type]
    search_node = make_search_node(deps)
    out = await search_node(
        {
            "raw_question": "Python asyncio",
            "normalized_question": "Python asyncio",
            "question_language": "en",
            "max_searches": 2,
            "pending_queries": ["Python asyncio"],
        }
    )
    assert len(out["raw_search_results"]) == 2
    ev_payload = out["events"][-1]["payload"]
    assert ev_payload["duplicate_hits_skipped"] == 1
    assert ev_payload["unique_canonical_urls"] == 2
    assert ev_payload["unique_registrable_domains"] == 1  # both collapse to python.org!

    # Confidence calibration MUST NOT inflate from 2 pages on 1 registrable domain
    bd = calibrate_confidence(
        findings=[
            {
                "claim": "Python asyncio supports async/await.",
                "source_url": "https://docs.python.org/3/library/asyncio.html",
                "supporting_source_urls": [
                    "https://docs.python.org/3/library/asyncio.html",
                    "https://peps.python.org/pep-0492/",
                ],
            }
        ],
        verification_results=[
            VerificationResult(claim_id="c1", original_claim="c", verification_status="supported", rationale="ok")
        ],
        sources=[
            {"url": "https://docs.python.org/3/library/asyncio.html", "quality_score": 0.85},
            {"url": "https://peps.python.org/pep-0492/", "quality_score": 0.85},
        ],
    )
    assert bd.unique_registrable_domains == 1
    assert bd.score <= 0.74


# ---------------------------------------------------------------------------
# Categories 12–14: Provider fallback, auth errors, empty fallback, bad JSON
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_w45_fallback_on_empty_explicit_policy_and_attempt_limit() -> None:
    """Cat 12, 13, 14: Explicit `fallback_on_empty`, auth surfacing, transient fallback, bounded attempts."""
    hit = SearchResultItem(title="Fallback", url="https://example.org/ok", snippet="ok", provider="ddg")

    # Default (`fallback_on_empty=False`): empty stops immediately
    p_empty = _StubProvider("tavily", results=[])
    p_sec = _StubProvider("duckduckgo", results=[hit])
    fb_default = FallbackSearchProvider(providers=[p_empty, p_sec])  # type: ignore[list-item]
    assert await fb_default.search("q") == []
    assert p_empty.calls == ["q"] and p_sec.calls == []
    assert fb_default.last_attempts == [{"provider": "tavily", "outcome": "empty"}]

    # Opt-in (`fallback_on_empty=True`): empty triggers next provider
    p_empty2 = _StubProvider("tavily", results=[])
    p_sec2 = _StubProvider("duckduckgo", results=[hit])
    fb_optin = build_search_provider(
        "tavily", tavily_api_key="tvly-test", enable_fallback=True, fallback_on_empty=True
    )
    assert isinstance(fb_optin, FallbackSearchProvider)
    assert fb_optin.fallback_on_empty is True

    fb_empty = FallbackSearchProvider(providers=[p_empty2, p_sec2], fallback_on_empty=True)  # type: ignore[list-item]
    res = await fb_empty.search("q")
    assert len(res) == 1 and res[0].provider == "ddg"
    assert fb_empty.last_attempts == [
        {"provider": "tavily", "outcome": "empty"},
        {"provider": "duckduckgo", "outcome": "ok"},
    ]

    # Auth error MUST surface immediately and NEVER fall back silently
    p_auth = _StubProvider("tavily", error=SearchAuthError("HTTP 401 invalid key"))
    p_sec3 = _StubProvider("duckduckgo", results=[hit])
    fb_auth = FallbackSearchProvider(providers=[p_auth, p_sec3], fallback_on_empty=True)  # type: ignore[list-item]
    with pytest.raises(SearchAuthError, match="401"):
        await fb_auth.search("q")
    assert p_sec3.calls == []

    # Max provider attempts cap strictly bounds chain
    p1 = _StubProvider("p1", error=SearchTransientError("timeout"))
    p2 = _StubProvider("p2", error=SearchTransientError("429"))
    p3 = _StubProvider("p3", results=[hit])
    fb_cap = FallbackSearchProvider(
        providers=[p1, p2, p3],  # type: ignore[list-item]
        max_provider_attempts=2,
    )
    with pytest.raises(SearchTransientError, match="All search providers failed"):
        await fb_cap.search("q")
    assert p3.calls == []


@pytest.mark.asyncio
async def test_w45_malformed_provider_json_and_unsafe_urls_and_secret_redaction() -> None:
    """Malformed JSON becomes SearchTransientError; unsafe URLs dropped; secrets never leak."""
    secret_tav = "tvly-SUPERSECRETKEY99999"
    secret_brv = "BRV_SUPERSECRETKEY99999"

    def bad_tavily(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["not-a-dict"])

    def unsafe_tavily(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {"title": "Local", "url": "http://127.0.0.1:8000/admin", "content": "ssrf"},
                    {"title": "JS", "url": "javascript:alert(1)", "content": "xss"},
                    {"title": "Safe", "url": "https://example.org/safe", "content": "ok"},
                ]
            },
        )

    def error_tavily(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed with {secret_tav}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_tavily)) as c:
        with pytest.raises(SearchTransientError, match="malformed"):
            await TavilySearchProvider(secret_tav, client=c).search("q")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unsafe_tavily)) as c:
        hits = await TavilySearchProvider(secret_tav, client=c).search("q")
        assert [h.url for h in hits] == ["https://example.org/safe"]

    async with httpx.AsyncClient(transport=httpx.MockTransport(error_tavily)) as c:
        with pytest.raises(SearchTransientError) as exc_info:
            await TavilySearchProvider(secret_tav, client=c).search("q")
        assert secret_tav not in str(exc_info.value)

    def bad_brave(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"web": "not-a-dict"})

    def error_brave(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed with {secret_brv}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_brave)) as c:
        with pytest.raises(SearchTransientError, match="malformed"):
            await BraveSearchProvider(secret_brv, client=c).search("q")

    async with httpx.AsyncClient(transport=httpx.MockTransport(error_brave)) as c:
        with pytest.raises(SearchTransientError) as exc_info:
            await BraveSearchProvider(secret_brv, client=c).search("q")
        assert secret_brv not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Categories 15–17: Normalization collisions, budget exhaustion, resume
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_w45_normalization_collisions_budget_and_resume(isolated_db) -> None:
    """Cat 15, 16, 17: Colliding queries dedupe cleanly; budgets enforced; resume stays idempotent."""
    deduped = dedupe_query_metadata(
        [
            QueryMetadata(query="PostgreSQL   16  WAL", language="en", origin="original"),
            QueryMetadata(query="postgresql 16 wal", language="en", origin="original_variant"),
            QueryMetadata(query="TLS 1.3 RFC 8446", language="en", origin="original_variant"),
        ],
        max_queries=2,
    )
    assert len(deduped) == 2
    assert deduped[0].query == "PostgreSQL 16 WAL"

    fa_q = "تفاوت WAL و MVCC در PostgreSQL 16 چیست؟"
    provider = _StubProvider(
        "mock",
        results=[SearchResultItem(title="OK", url="https://postgresql.org/docs/16", snippet="s", provider="mock")],
    )
    deps = ResearchGraphDeps(
        ollama=_FakeLLM({"methodology": "M", "planned_queries": ["PostgreSQL 16 WAL MVCC"], "quality_criteria": []}),  # type: ignore[arg-type]
        search_provider=provider,  # type: ignore[arg-type]
    )
    intake = await make_intake_node(deps)({"raw_question": fa_q})
    plan = await make_planning_node(deps)(
        {
            **intake,
            "objective": "O",
            "subquestions": [fa_q],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert plan["pending_queries"] == [fa_q, "PostgreSQL 16 WAL MVCC"]

    search_node = make_search_node(deps)
    s1 = await search_node({**intake, **plan, "max_searches": 2})
    assert s1["searches_executed"] == 2
    assert len(provider.calls) == 2

    # Persist into checkpoint & reload; running search again with exhausted budget performs 0 calls
    _eng, _fac, ctx = isolated_db
    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)
    cfg = {"configurable": {"thread_id": "w45-resume-budget"}}
    saver.put(
        cfg,  # type: ignore[arg-type]
        {  # type: ignore[arg-type]
            "v": 1,
            "id": "cp-w45-1",
            "ts": "2026-12-19T00:00:00+00:00",
            "channel_values": {**intake, **plan, **s1, "max_searches": 2},
            "channel_versions": {},
            "versions_seen": {},
        },
        {"source": "loop"},  # type: ignore[arg-type]
        {},
    )
    loaded = saver.get_tuple(cfg)  # type: ignore[arg-type]
    assert loaded is not None
    resumed = dict(loaded.checkpoint["channel_values"])
    resumed["pending_queries"] = [fa_q, "Extra query beyond budget"]
    s2 = await search_node(resumed)  # type: ignore[arg-type]
    assert s2["searches_executed"] == 2
    assert len(provider.calls) == 2  # zero extra provider calls!
