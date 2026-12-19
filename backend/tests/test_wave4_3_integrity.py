"""Wave 4.3 certification tests: PSL registrable domains, multilingual FA/EN retrieval,
fail-closed checkpoint secret redaction (including persisted bytes), and separated quote metrics.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from app.agents.checkpointer import (
    _REDACTED_CYCLE_MARKER,
    _REDACTED_DEPTH_MARKER,
    _REDACTED_SECRET_MARKER,
    SQLAlchemyCheckpointSaver,
    _sanitize_value,
)
from app.agents.multilingual import (
    QueryMetadata,
    dedupe_query_metadata,
    detect_language,
    summarize_source_languages,
)
from app.agents.nodes import (
    ResearchGraphDeps,
    make_evidence_extraction_node,
    make_intake_node,
    make_planning_node,
    make_search_node,
)
from app.agents.research_quality import (
    VerificationResult,
    calibrate_confidence,
    match_excerpt_in_source,
)
from app.core.security import extract_domain, extract_registrable_domain
from app.db.base import Base
from app.db.models import LangGraphCheckpoint, LangGraphCheckpointWrite
from app.integrations.ollama.client import OllamaGenerationResult
from app.integrations.search.providers import SearchResultItem, _simplify_query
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
    Base.metadata.drop_all(engine)
    engine.dispose()


class _SeqLLM:
    def __init__(self, responses: list[dict[str, Any] | Exception]) -> None:
        self.responses = responses
        self.prompts: list[str] = []
        self._idx = 0

    async def chat(self, model: str, messages: list[dict[str, str]], **_kw: Any) -> OllamaGenerationResult:
        self.prompts.append(messages[-1]["content"])
        item = self.responses[min(self._idx, len(self.responses) - 1)]
        self._idx += 1
        if isinstance(item, Exception):
            raise item
        return OllamaGenerationResult(model=model, content=json.dumps(item, ensure_ascii=False), latency_ms=2)


class _MockSearch:
    name = "mock"
    requires_api_key = False

    def __init__(self, hits_by_query: dict[str, list[SearchResultItem]] | None = None) -> None:
        self.hits_by_query = hits_by_query or {}
        self.queries_seen: list[str] = []

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.queries_seen.append(query)
        return self.hits_by_query.get(query, [])[:max_results]


# ---------------------------------------------------------------------------
# Workstream A — PSL Registrable Domain & Source Independence
# ---------------------------------------------------------------------------


def test_w43_registrable_domain_psl_cases() -> None:
    # W4.2-F01: Python subdomains MUST collapse to one registrable domain
    assert {
        extract_registrable_domain("https://docs.python.org/3/"),
        extract_registrable_domain("https://devguide.python.org/"),
        extract_registrable_domain("https://peps.python.org/pep-0008/"),
    } == {"python.org"}

    # www and apex -> one
    assert extract_registrable_domain("https://www.example.com/a") == extract_registrable_domain(
        "https://example.com/b"
    )
    # Different registrable domains -> two
    assert extract_registrable_domain("https://example.com") != extract_registrable_domain("https://example.org")

    # Multi-level public suffix (co.uk / com.au)
    assert extract_registrable_domain("https://example.co.uk") == "example.co.uk"
    assert extract_registrable_domain("https://sub.example.co.uk:8443/path") == "example.co.uk"
    assert extract_registrable_domain("https://other.co.uk") == "other.co.uk"
    assert extract_registrable_domain("https://sub.example.com.au") == "example.com.au"

    # Private suffixes (hosted platforms stay separate)
    assert extract_registrable_domain("https://alice.github.io/blog") == "alice.github.io"
    assert extract_registrable_domain("https://bob.github.io/docs") == "bob.github.io"

    # Trailing-dot & case normalization
    assert extract_registrable_domain("HTTPS://DOCS.PYTHON.ORG./3/") == "python.org"
    assert extract_domain("HTTPS://DOCS.PYTHON.ORG./3/") == "docs.python.org"

    # IPv4 & IPv6 literals
    assert extract_registrable_domain("http://93.184.216.34:8080/page") == "93.184.216.34"
    assert extract_registrable_domain("http://[2001:db8::1]:8080/page") == "2001:db8::1"
    assert extract_registrable_domain("2001:db8::1") == "2001:db8::1"

    # IDN / punycode consistency
    assert extract_registrable_domain("https://bücher.example.de/x") == extract_registrable_domain(
        "https://xn--bcher-kva.example.de/y"
    )

    # Public-suffix-only, malformed, empty, unsupported schemes
    assert extract_registrable_domain("co.uk") == ""
    assert extract_registrable_domain("https://github.io") == ""
    assert extract_registrable_domain("") == ""
    assert extract_registrable_domain("not a url") == ""
    assert extract_registrable_domain("ftp://example.com/file") == ""
    assert extract_registrable_domain("javascript:alert(1)") == ""
    assert extract_registrable_domain("https://example..com") == ""
    assert extract_registrable_domain("https://example.com:badport") == ""


def test_w43_w42_f01_python_subdomains_do_not_inflate_confidence() -> None:
    urls = [
        "https://docs.python.org/3/library/asyncio.html",
        "https://devguide.python.org/documentation/",
        "https://peps.python.org/pep-0492/",
    ]
    findings = [
        {
            "claim": "Python asyncio supports coroutines.",
            "source_url": urls[0],
            "supporting_source_urls": [*urls, urls[0]],  # include duplicate URL!
        }
    ]
    ver = [
        VerificationResult(
            claim_id="c1",
            original_claim="Python asyncio supports coroutines.",
            verification_status="supported",
            rationale="Direct match.",
        )
    ]
    sources = [{"url": u, "quality_score": 0.85} for u in urls]
    bd = calibrate_confidence(findings=findings, verification_results=ver, sources=sources)
    assert bd.unique_source_urls == 3
    assert bd.unique_hostnames == 3
    assert bd.unique_registrable_domains == 1
    assert bd.independent_domains == 1
    assert "single_source" in bd.penalties
    assert bd.score <= 0.74
    assert "not verified publisher independence" in bd.explanation


# ---------------------------------------------------------------------------
# Workstream B — Multilingual Persian / English Retrieval
# ---------------------------------------------------------------------------


def test_w43_language_detection_honesty_and_arabic_separation() -> None:
    fa_lang, fa_conf, _ = detect_language("ایندکس‌های B-tree در PostgreSQL برای جستجوی محدوده‌ای مناسب هستند.")
    assert fa_lang == "fa"
    assert fa_conf in {"medium", "low"}  # NEVER "high" for heuristic!

    en_lang, en_conf, _ = detect_language("PostgreSQL 16 uses Write-Ahead Logging for crash recovery.")
    assert en_lang == "en"
    assert en_conf in {"medium", "low"}

    mixed_lang, _, _ = detect_language(
        "تفاوت between B-tree indexing and GIN indexing در PostgreSQL چیست و چگونه کار می‌کند؟"
    )
    assert mixed_lang == "mixed"

    # Arabic-script text MUST NOT automatically be labeled Persian
    ar_lang, _, _ = detect_language("ما هي أفضل طريقة لتحسين أداء قاعدة البيانات في هذا النظام؟")
    assert ar_lang == "unknown"

    unk_lang, unk_conf, _ = detect_language("12345 !!!")
    assert unk_lang == "unknown" and unk_conf == "none"

    summary, only_en = summarize_source_languages(
        [{"source_language": "en"}, {"source_language": "en"}]
    )
    assert summary["en"] == 2 and only_en is True
    _, only_en_with_fa = summarize_source_languages(
        [{"source_language": "en"}, {"source_language": "fa"}]
    )
    assert only_en_with_fa is False


def test_w43_ddg_simplify_query_preserves_persian_and_acronyms() -> None:
    fa_q = "تفاوت WAL و MVCC در PostgreSQL 16 چیست؟"
    simplified = _simplify_query(fa_q, max_words=6)
    assert "تفاوت" in simplified
    assert "WAL" in simplified
    assert "MVCC" in simplified
    assert "PostgreSQL" in simplified
    assert "16" in simplified
    assert "؟" not in simplified

    en_q = "What is the difference between HNSW and IVF index in PostgreSQL?"
    en_s = _simplify_query(en_q, max_words=6)
    assert len(en_s.split()) <= 6
    assert "HNSW" in en_s


def test_w43_query_metadata_dedupe_and_budget() -> None:
    items = [
        QueryMetadata(query="PostgreSQL 16 WAL", language="en", origin="original"),
        QueryMetadata(query="  postgresql   16 wal ", language="en", origin="original_variant"),
        QueryMetadata(query="عملکرد WAL در PostgreSQL 16", language="fa", origin="original_variant"),
        QueryMetadata(query="PostgreSQL WAL durability benchmark", language="en", origin="english_equivalent"),
    ]
    out = dedupe_query_metadata(items, max_queries=2)
    assert len(out) == 2
    assert out[0].query == "PostgreSQL 16 WAL"
    assert out[1].language == "fa"


@pytest.mark.asyncio
async def test_w43_persian_planning_preserves_original_and_propagates_metadata() -> None:
    fa_question = "مکانیسم WAL در PostgreSQL 16 چگونه دوام داده را تضمین می‌کند؟"
    # Even if LLM only returns English queries, planning MUST preserve original Persian query within budget!
    llm = _SeqLLM(
        [
            {
                "methodology": "Check official docs.",
                "planned_queries": ["PostgreSQL 16 WAL durability", "PostgreSQL crash recovery"],
                "quality_criteria": ["Primary docs"],
            }
        ]
    )
    search = _MockSearch(
        {
            fa_question: [
                SearchResultItem(
                    title="مستندات PostgreSQL WAL",
                    url="https://fa.example.org/wal",
                    snippet="WAL تغییرات را قبل از نوشتن ذخیره می‌کند.",
                    provider="mock",
                )
            ],
            "PostgreSQL 16 WAL durability": [
                SearchResultItem(
                    title="PostgreSQL 16 Docs",
                    url="https://www.postgresql.org/docs/16/wal-intro.html",
                    snippet="WAL ensures data integrity.",
                    provider="mock",
                )
            ],
        }
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=search)  # type: ignore[arg-type]
    intake_res = await make_intake_node(deps)({"raw_question": fa_question})
    assert intake_res["raw_question"] == fa_question
    assert intake_res["question_language"] == "fa"

    plan_res = await make_planning_node(deps)(
        {
            **intake_res,
            "objective": "Verify WAL durability.",
            "subquestions": [fa_question],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert len(plan_res["pending_queries"]) == 2
    assert fa_question in plan_res["pending_queries"]
    assert any(m["origin"] == "original" and m["language"] == "fa" for m in plan_res["pending_query_metadata"])
    assert any(
        m["origin"] == "english_equivalent" and m["language"] == "en"
        for m in plan_res["pending_query_metadata"]
    )

    search_res = await make_search_node(deps)({**intake_res, **plan_res, "max_searches": 2})
    assert len(search_res["executed_query_metadata"]) == 2
    assert all(m["outcome"] == "ok" for m in search_res["executed_query_metadata"])

    # Fallback when planning LLM throws: original Persian question is safely preserved
    failing_deps = ResearchGraphDeps(ollama=_SeqLLM([RuntimeError("llm down")]), search_provider=search)  # type: ignore[arg-type]
    fb_res = await make_planning_node(failing_deps)(
        {
            **intake_res,
            "objective": "Fallback check.",
            "subquestions": [fa_question],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert fb_res["pending_queries"] == [fa_question]


@pytest.mark.asyncio
async def test_w43_english_question_does_not_generate_persian_queries() -> None:
    llm = _SeqLLM(
        [
            {
                "methodology": "English docs.",
                "planned_queries": ["PostgreSQL WAL durability", "دوام داده PostgreSQL"],
                "quality_criteria": [],
            }
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=_MockSearch())  # type: ignore[arg-type]
    res = await make_planning_node(deps)(
        {
            "raw_question": "How does PostgreSQL 16 WAL ensure durability?",
            "normalized_question": "How does PostgreSQL 16 WAL ensure durability?",
            "question_language": "en",
            "objective": "Verify WAL.",
            "subquestions": ["How does WAL work?"],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert res["pending_queries"] == ["PostgreSQL WAL durability"]


# ---------------------------------------------------------------------------
# Workstream C — Fail-Closed Checkpoint Secret Redaction (Persisted Bytes)
# ---------------------------------------------------------------------------


def test_w43_checkpoint_fail_closed_depth_and_full_payload_redaction(isolated_db) -> None:
    _eng, _fac, ctx = isolated_db
    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)
    tid = "33333333-3333-3333-3333-333333333333"
    thread_id = f"task-{tid}-exec-cccccccc"

    # Build a synthetic secret constructed dynamically (avoid static secret-scanner false positives)
    deep_secret_val = "DEEP_" + "SYNTH_SECRET_VALUE_999"
    token_val = "tvly-" + "ABCDEFGHIJKLMNOPQRST1234"
    pending_secret_val = "sk-" + "ZZZZZZZZZZZZZZZZZZZZ9999"

    # Nest past depth 8 (depth 12)
    deep: Any = {"api_key": deep_secret_val, "raw": token_val}
    for i in range(11):
        deep = {f"lvl_{i}": deep}

    # Cyclic container must fail closed instead of RecursionError
    cyclic: dict[str, Any] = {"ok": "safe"}
    cyclic["self"] = cyclic

    checkpoint = {
        "v": 1,
        "id": "cp-w43-sec",
        "ts": "2026-12-19T00:00:00+00:00",
        "channel_values": {
            "safe_field": "harmless data",
            "deep_nested": deep,
            "cyclic": cyclic,
            "api_key": "TOP_" + "SECRET_123",
            "bytes_secret": f"Bearer {token_val}".encode(),
        },
        # Non-channel_values field (`pending_sends`) MUST also be sanitized!
        "pending_sends": [
            {"password": "PW_" + "HIDDEN_456", "note": f"leaked {pending_secret_val}"},
        ],
        "channel_versions": {},
        "versions_seen": {"node_a": {"secret_token": "MUST_GO", "step": 1}},
    }

    saver.put(
        {"configurable": {"thread_id": thread_id}},
        checkpoint,  # type: ignore[arg-type]
        {"source": "loop", "authorization": f"Bearer {token_val}", "note": f"uses {pending_secret_val}"},  # type: ignore[arg-type]
        {},
    )
    saver.put_writes(
        {"configurable": {"thread_id": thread_id, "checkpoint_id": "cp-w43-sec"}},
        [
            ("safe_ch", {"nested_deep": deep, "secret": "WRITE_" + "SECRET_789"}),
            ("api_key", "MUST_BE_REDACTED_BY_CHANNEL_NAME"),
        ],
        "lg-w43",
    )

    # Assert directly on PERSISTED BYTES in database — not only deserialized objects!
    with ctx() as db:
        cp_row = db.execute(select(LangGraphCheckpoint)).scalar_one()
        w_rows = db.execute(select(LangGraphCheckpointWrite)).scalars().all()
        all_blobs = b"||".join(
            [cp_row.checkpoint_blob, cp_row.metadata_blob, *(w.write_blob for w in w_rows)]
        )
        for forbidden in (
            deep_secret_val,
            token_val,
            pending_secret_val,
            "TOP_SECRET_123",
            "PW_HIDDEN_456",
            "WRITE_SECRET_789",
            "MUST_GO",
            "MUST_BE_REDACTED_BY_CHANNEL_NAME",
        ):
            assert forbidden.encode("utf-8") not in all_blobs, f"Secret leaked into blob: {forbidden[:8]}..."

    loaded = saver.get_tuple({"configurable": {"thread_id": thread_id}})
    assert loaded is not None
    assert loaded.checkpoint["channel_values"]["safe_field"] == "harmless data"
    assert loaded.checkpoint["channel_values"]["cyclic"]["self"] == _REDACTED_CYCLE_MARKER
    assert _REDACTED_DEPTH_MARKER.encode("utf-8") in cp_row.checkpoint_blob
    assert _REDACTED_SECRET_MARKER.encode("utf-8") in cp_row.metadata_blob

    # Opaque unsupported object fails closed
    class _Opaque:
        secret = "hidden"

    assert _sanitize_value(_Opaque()) == _REDACTED_SECRET_MARKER
    # Non-UTF8 bytes fail closed; clean bytes survive; tuple & set recurse
    assert _sanitize_value(b"\xff\xfe\xfd") == _REDACTED_SECRET_MARKER
    assert _sanitize_value(b"plain bytes") == b"plain bytes"
    assert _sanitize_value(("ok", f"Bearer {token_val}")) == ("ok", _REDACTED_SECRET_MARKER)
    assert _sanitize_value({"ok", f"Bearer {token_val}"}) == {"ok", _REDACTED_SECRET_MARKER}
    # Host with port (no scheme) & invalid port
    assert extract_registrable_domain("sub.example.co.uk:8443/path") == "example.co.uk"
    assert extract_registrable_domain("example.com:99999") == ""
    assert extract_registrable_domain("https://example.com:99999") == ""
    assert extract_registrable_domain("localhost") == ""
    assert extract_registrable_domain("mailto:user@example.com") == ""


# ---------------------------------------------------------------------------
# Workstream D — Quote Metric Separation, Case Sensitivity & Resume Idempotency
# ---------------------------------------------------------------------------


def test_w43_case_sensitive_quote_normalization_and_tokens() -> None:
    # Case-sensitive technical tokens & acronyms MUST NOT pass as normalized
    assert match_excerpt_in_source("TLS 1.3 handshake", "TLS 1.3 handshake")[0] == "exact"
    assert match_excerpt_in_source("tls 1.3 handshake", "TLS 1.3 handshake")[0] != "normalized"
    assert match_excerpt_in_source("getUserById(id)", "getuserbyid(id)")[0] != "normalized"
    assert match_excerpt_in_source("PostgreSQL 16.4", "PostgreSQL 16.5")[0] == "unverified"

    # Pure formatting variants WITH preserved case -> normalized
    assert match_excerpt_in_source("TLS 1.3 handshake", "TLS\xa0 1.3\n handshake")[0] == "normalized"
    assert match_excerpt_in_source('PostgreSQL\'s "WAL"', "PostgreSQL\u2019s \u201cWAL\u201d")[0] == "normalized"
    # Persian/Arabic orthographic presentation variants (yeh/kaf/ZWNJ) -> normalized
    assert (
        match_excerpt_in_source("ایندکس های B-tree مناسب", "ايندکس‌های B-tree مناسب")[0] == "normalized"
    )


@pytest.mark.asyncio
async def test_w43_separated_quote_metrics_invariant_and_resume_idempotency() -> None:
    src_text = (
        "TLS 1.3 removes obsolete RSA key transport. "
        "PostgreSQL\u2019s \u201cWAL\u201d ensures crash durability across restarts. "
        "Distributed databases shard records reliably across geographic availability zones."
    )
    llm = _SeqLLM(
        [
            {
                "findings": [
                    {
                        "subquestion": "Q",
                        "claim": "TLS 1.3 removes RSA key transport.",
                        "evidence_excerpt": "TLS 1.3 removes obsolete RSA key transport.",  # exact
                        "source_url": "https://example.org/doc",
                        "claim_type": "fact",
                        "confidence": 0.9,
                    },
                    {
                        "subquestion": "Q",
                        "claim": "WAL ensures durability.",
                        "evidence_excerpt": 'PostgreSQL\'s "WAL" ensures crash durability across restarts.',  # normalized
                        "source_url": "https://example.org/doc",
                        "claim_type": "fact",
                        "confidence": 0.85,
                    },
                    {
                        "subquestion": "Q",
                        "claim": "Shards span zones.",
                        # approximate paraphrase (NOT verbatim!)
                        "evidence_excerpt": "Distributed databases shard records reliably across geographic zones.",
                        "source_url": "https://example.org/doc",
                        "claim_type": "fact",
                        "confidence": 0.7,
                    },
                    {
                        "subquestion": "Q",
                        "claim": "Zero-latency magic claim.",
                        "evidence_excerpt": "Completely fabricated sentence not in source.",  # unverified
                        "source_url": "https://example.org/doc",
                        "claim_type": "fact",
                        "confidence": 0.6,
                    },
                ],
                "source_summaries": {},
            },
            # Retries return found=false so approximate & unverified stay unverified
            {"exact_quote": "", "found": False},
            {"exact_quote": "", "found": False},
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=_MockSearch())  # type: ignore[arg-type]
    extract = make_evidence_extraction_node(deps)
    base_state: dict[str, Any] = {
        "model_name": "qwen2.5:7b-instruct",
        "normalized_question": "Q?",
        "subquestions": ["Q"],
        "sources": [
            {
                "source_id": "src-doc",
                "url": "https://example.org/doc",
                "final_url": "https://example.org/doc",
                "canonical_url": "https://example.org/doc",
                "title": "Doc",
                "status": "fetched",
                "source_language": "en",
                "extracted_content": src_text,
            }
        ],
    }

    res1 = await extract(base_state)
    assert res1["verbatim_exact_quotes_count"] == 1
    assert res1["normalized_quotes_count"] == 1
    assert res1["verified_quotes_count"] == res1["verbatim_exact_quotes_count"] + res1["normalized_quotes_count"]
    assert res1["verified_quotes_count"] == 2
    assert res1["exact_quotes_count"] == res1["verified_quotes_count"]  # deprecated alias
    assert res1["approximate_quotes_count"] == 1
    assert res1["rejected_quotes_count"] == 1
    assert all(e["source_language"] == "en" for e in res1["evidence_items"])

    # Re-running extraction node on resumed state MUST NOT double-count metrics!
    res2 = await extract({**base_state, **res1})
    assert res2["verbatim_exact_quotes_count"] == 1
    assert res2["normalized_quotes_count"] == 1
    assert res2["verified_quotes_count"] == 2
    assert res2["approximate_quotes_count"] == 1
    assert res2["rejected_quotes_count"] == 1
