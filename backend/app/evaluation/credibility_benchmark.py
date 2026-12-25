"""Phase 9.3.1 expanded deterministic adversarial credibility & provenance benchmark."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.agents.research_quality import detect_syndicated_sources, evaluate_source_freshness
from app.agents.source_credibility import assess_source_credibility


@dataclass(frozen=True, slots=True)
class CredibilityAdversarialCase:
    case_id: str
    category: str
    research_question: str
    source: dict[str, Any]
    expected_level_in: tuple[str, ...]
    expected_tier: str | None = None
    expected_document_type: str | None = None
    expected_peer_review: str | None = None
    expected_retrieval_state: str | None = None
    expect_snippet_only: bool | None = None
    expect_accessible: bool | None = None


ADVERSARIAL_CREDIBILITY_CASES: tuple[CredibilityAdversarialCase, ...] = (
    CredibilityAdversarialCase(
        case_id="adv-01-arxiv-preprint-not-peer-reviewed",
        category="preprint",
        research_question="Attention mechanism scaling laws",
        source={
            "url": "https://arxiv.org/abs/2601.00001",
            "title": "Scaling Laws for Attention",
            "extracted_content": "We present empirical scaling experiments on transformer attention across multiple model sizes and benchmark datasets with references and methodology details.",
            "status": "fetched",
        },
        expected_level_in=("moderate", "high", "low"),
        expected_document_type="preprint",
        expected_peer_review="not_peer_reviewed",
        expected_tier="unknown",
    ),
    CredibilityAdversarialCase(
        case_id="adv-02-google-scholar-index",
        category="search_index",
        research_question="PostgreSQL MVCC concurrency",
        source={
            "url": "https://scholar.google.com/scholar?q=postgresql+mvcc",
            "title": "Google Scholar - PostgreSQL MVCC",
            "snippet": "Search results for PostgreSQL MVCC papers.",
            "status": "search_result",
        },
        expected_level_in=("unknown",),
        expected_document_type="search_index",
        expected_peer_review="unknown",
        expected_tier="unknown",
        expect_accessible=False,
    ),
    CredibilityAdversarialCase(
        case_id="adv-03-doi-resolver-unknown-peer-review",
        category="resolver",
        research_question="Climate model sensitivity",
        source={
            "url": "https://doi.org/10.1000/xyz123",
            "title": "Resolved DOI record",
            "extracted_content": "Persistent identifier record pointing to an external document about climate model sensitivity parameters and uncertainty ranges.",
            "status": "fetched",
        },
        expected_level_in=("low", "moderate", "unknown"),
        expected_peer_review="unknown",
        expected_tier="unknown",
    ),
    CredibilityAdversarialCase(
        case_id="adv-04-systematic-review-secondary",
        category="scientific_review",
        research_question="Vitamin D deficiency outcomes",
        source={
            "url": "https://nature.com/articles/s41591-026-0001",
            "title": "A Systematic Review of Vitamin D Outcomes",
            "extracted_content": "This systematic review synthesizes 42 randomized trials evaluating vitamin D supplementation across diverse clinical cohorts with full methodology and references.",
            "status": "fetched",
        },
        expected_level_in=("moderate", "high"),
        expected_document_type="systematic_review",
        expected_tier="secondary",
    ),
    CredibilityAdversarialCase(
        case_id="adv-05-unfamiliar-domain-primary-methodology",
        category="scientific_research",
        research_question="SQLite WAL checkpoint latency benchmark methodology",
        source={
            "url": "https://tiny-lab-notes.io/sqlite-wal-study",
            "title": "Empirical SQLite WAL Checkpoint Study",
            "author": "Dr. A. Researcher",
            "published_date": "2026-06-10",
            "extracted_content": (
                "Methodology: We measured SQLite WAL checkpoint latency across n=1000 sample size runs. "
                "Our benchmark dataset and reproducible experimental setup reference doi:10.1000/sqlite-wal-2026 "
                "and https://sqlite.org/wal.html for baseline semantics."
            ),
            "status": "fetched",
        },
        expected_level_in=("high", "moderate"),
        expected_tier="unknown",  # conservative: not blindly assumed primary from domain alone
    ),
    CredibilityAdversarialCase(
        case_id="adv-06-gov-irrelevant",
        category="government_regulatory",
        research_question="How does Python asyncio TaskGroup cancel sibling tasks?",
        source={
            "url": "https://example.gov/agriculture-report",
            "title": "Annual Corn Harvest Statistics",
            "extracted_content": (
                "Corn yields increased across rural midwestern counties due to favorable rainfall, "
                "irrigation improvements, fertilizer timing, and soil moisture conditions during planting."
            ),
            "status": "fetched",
        },
        expected_level_in=("low", "unknown"),
        expected_tier="unknown",
    ),
    CredibilityAdversarialCase(
        case_id="adv-07-gov-dataset",
        category="government_dataset",
        research_question="US unemployment rate dataset",
        source={
            "url": "https://data.gov/dataset/unemployment-rate-2026",
            "title": "Official Unemployment Rate Dataset",
            "published_date": "2026-05-01",
            "extracted_content": "Monthly unemployment rate dataset compiled from household labor surveys across all states with documented methodology and CSV downloads.",
            "status": "fetched",
        },
        expected_level_in=("moderate", "high"),
        expected_document_type="dataset",
        expected_tier="primary",
    ),
    CredibilityAdversarialCase(
        case_id="adv-08-news-quoting-study",
        category="journalism",
        research_question="Battery density breakthrough",
        source={
            "url": "https://reuters.com/tech/battery-study-2026",
            "title": "Researchers report solid-state battery density gains",
            "extracted_content": "According to a new university study quoted in this report, solid-state battery prototypes achieved higher energy density in laboratory tests.",
            "status": "fetched",
        },
        expected_level_in=("low", "moderate"),
        expected_document_type="journalism",
        expected_tier="secondary",
    ),
    CredibilityAdversarialCase(
        case_id="adv-09-opinion-with-citations",
        category="opinion",
        research_question="Should small teams adopt microservices?",
        source={
            "url": "https://engineering-blog.example/opinion/microservices-debate",
            "title": "Opinion: Why Microservices Hurt Small Teams",
            "extracted_content": "In my view, microservices add overhead for small teams. References: https://martinfowler.com/bliki/MonolithFirst.html and internal anecdotes.",
            "status": "fetched",
        },
        expected_level_in=("low", "moderate"),
        expected_document_type="opinion",
        expected_tier="secondary",
    ),
    CredibilityAdversarialCase(
        case_id="adv-10-snippet-only-prestigious",
        category="technical_documentation",
        research_question="FastAPI dependency injection caching",
        source={
            "url": "https://fastapi.tiangolo.com/tutorial/dependencies/",
            "title": "Dependencies - FastAPI",
            "snippet": "FastAPI caches dependency results within a single request by default.",
            "extracted_content": "",
            "status": "fetched",
        },
        expected_level_in=("low", "moderate"),
        expected_retrieval_state="snippet_only",
        expect_snippet_only=True,
    ),
    CredibilityAdversarialCase(
        case_id="adv-11-partial-extraction-http-200",
        category="technical_documentation",
        research_question="PostgreSQL logical replication slots",
        source={
            "url": "https://postgresql.org/docs/16/logical-replication.html",
            "title": "Logical Replication",
            "extracted_content": "Logical replication uses a publish and subscribe model to replicate data objects and changes between PostgreSQL databases.",
            "status": "fetched",
            "extraction_status": "truncated",
        },
        expected_level_in=("low", "moderate"),
        expected_retrieval_state="partial_extraction",
    ),
    CredibilityAdversarialCase(
        case_id="adv-12-failed-retrieval-stale-metadata",
        category="scientific_research",
        research_question="QUIC congestion control",
        source={
            "url": "https://ieeexplore.ieee.org/document/000000",
            "title": "QUIC Congestion Control Study",
            "author": "Dr. Old Metadata",
            "published_date": "2024-01-01",
            "extracted_content": "",
            "status": "fetch_failed",
        },
        expected_level_in=("unknown",),
        expected_retrieval_state="failed",
        expect_accessible=False,
    ),
    CredibilityAdversarialCase(
        case_id="adv-13-unknown-retrieval-status",
        category="general_web",
        research_question="TLS 1.3 handshake latency",
        source={
            "url": "https://example.org/tls13",
            "title": "TLS 1.3 Notes",
            "extracted_content": "Some text without known retrieval status.",
            "status": "mystery_state",
        },
        expected_level_in=("unknown",),
        expected_retrieval_state="unknown",
        expect_accessible=False,
    ),
    CredibilityAdversarialCase(
        case_id="adv-14-missing-date-rfc",
        category="historical_research",
        research_question="When was RFC 9114 HTTP/3 standardized?",
        source={
            "url": "https://datatracker.ietf.org/doc/html/rfc9114",
            "title": "RFC 9114: HTTP/3",
            "extracted_content": (
                "HTTP/3 runs over QUIC as specified in RFC 9000. References include RFC 9110 and RFC 9112. "
                "This standards-track document defines HTTP semantics mapped onto QUIC transport streams."
            ),
            "status": "fetched",
        },
        expected_level_in=("moderate", "high"),
        expected_document_type="specification_or_standard",
        expected_tier="primary",
    ),
    CredibilityAdversarialCase(
        case_id="adv-15-persian-mixed-primary",
        category="persian_mixed_research",
        research_question="روش تحقیق ارزیابی الگوریتم‌های تشخیص چهره در Python",
        source={
            "url": "https://fa-vision-research.ir/docs/face-eval",
            "title": "مستندات ارزیابی تشخیص چهره با Python",
            "author": "تیم پژوهش بینایی ماشین",
            "published_date": "2026-03-01",
            "extracted_content": (
                "روش تحقیق شامل ارزیابی دقت و نرخ خطا روی داده‌ها و benchmark استاندارد است. "
                "References: https://arxiv.org/abs/2001.00001 and Python evaluation scripts."
            ),
            "status": "fetched",
        },
        expected_level_in=("high", "moderate"),
    ),
)


def run_credibility_benchmark() -> dict[str, Any]:
    """Run deterministic Phase 9.3.1 adversarial credibility, retrieval, syndication & freshness checks."""
    results: list[dict[str, Any]] = []
    passed = 0
    for case in ADVERSARIAL_CREDIBILITY_CASES:
        res = assess_source_credibility(case.source, research_question=case.research_question)
        ok = res.credibility_level in case.expected_level_in
        if case.expected_tier is not None:
            ok = ok and (res.source_tier == case.expected_tier)
        if case.expected_document_type is not None:
            ok = ok and (res.document_type == case.expected_document_type)
        if case.expected_peer_review is not None:
            ok = ok and (res.peer_review_status == case.expected_peer_review)
        if case.expected_retrieval_state is not None:
            ok = ok and (res.retrieval_state == case.expected_retrieval_state)
        if case.expect_snippet_only is not None:
            ok = ok and (res.snippet_only == case.expect_snippet_only)
        if case.expect_accessible is not None:
            ok = ok and (res.accessible == case.expect_accessible)
        if ok:
            passed += 1
        results.append(
            {
                "case_id": case.case_id,
                "category": case.category,
                "passed": ok,
                "credibility_level": res.credibility_level,
                "credibility_score": res.credibility_score,
                "source_tier": res.source_tier,
                "document_type": res.document_type,
                "peer_review_status": res.peer_review_status,
                "retrieval_state": res.retrieval_state,
                "score_kind": res.score_kind,
                "warnings": res.warnings,
            }
        )

    syn_text = (
        "PostgreSQL 16 introduces significant parallel query execution and logical replication improvements "
        "for enterprise workloads across large analytical databases, adding enhanced vacuum diagnostics, "
        "faster bulk loading performance, stronger authentication matching rules, and expanded SQL JSON "
        "syntax support for modern cloud-native backend services running production transactional systems."
    )
    syn_summary = detect_syndicated_sources(
        [
            {"source_id": "s1", "url": "https://origin.example.com/pg16", "domain": "origin.example.com", "extracted_content": syn_text},
            {"source_id": "s2", "url": "https://mirror.example.net/pg16", "domain": "mirror.example.net", "extracted_content": syn_text},
        ]
    )
    syn_ok = bool(syn_summary.get("syndication_detected")) and int(syn_summary.get("estimated_independent_content_groups", 2)) == 1
    fresh_stale = evaluate_source_freshness("2018-01-15", temporal_intent="current").get("status") == "stale"
    fresh_unknown = evaluate_source_freshness(None, temporal_intent="current").get("status") == "unknown"

    return {
        "credibility_cases_total": len(ADVERSARIAL_CREDIBILITY_CASES),
        "credibility_cases_passed": passed,
        "syndication_check_passed": syn_ok,
        "stale_freshness_check_passed": fresh_stale,
        "missing_date_unknown_check_passed": fresh_unknown,
        "all_passed": (passed == len(ADVERSARIAL_CREDIBILITY_CASES)) and syn_ok and fresh_stale and fresh_unknown,
        "details": results,
    }
