"""Phase 9.3 adversarial & multi-category credibility/evidence benchmark fixtures."""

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
    expect_snippet_only: bool | None = None
    expect_accessible: bool | None = None


ADVERSARIAL_CREDIBILITY_CASES: tuple[CredibilityAdversarialCase, ...] = (
    CredibilityAdversarialCase(
        case_id="adv-gov-irrelevant",
        category="government_regulatory",
        research_question="How does Python asyncio TaskGroup cancel sibling tasks?",
        source={
            "url": "https://example.gov/agriculture-report",
            "title": "Annual Corn Harvest Statistics",
            "extracted_content": "Corn yields increased across midwestern counties due to favorable rainfall and soil moisture conditions during the planting season.",
            "status": "fetched",
        },
        expected_level_in=("low", "unknown", "moderate"),
        expected_tier="primary",
    ),
    CredibilityAdversarialCase(
        case_id="adv-unknown-domain-primary",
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
        expected_tier="primary",
    ),
    CredibilityAdversarialCase(
        case_id="adv-snippet-only",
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
        expect_snippet_only=True,
    ),
    CredibilityAdversarialCase(
        case_id="adv-inaccessible-original",
        category="scientific_research",
        research_question="Peer-reviewed benchmark of QUIC congestion control",
        source={
            "url": "https://ieeexplore.ieee.org/document/000000",
            "title": "QUIC Congestion Control Study",
            "extracted_content": "",
            "snippet": "",
            "status": "blocked",
        },
        expected_level_in=("unknown",),
        expect_accessible=False,
    ),
    CredibilityAdversarialCase(
        case_id="adv-missing-date-valid-source",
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
        expected_tier="primary",
    ),
    CredibilityAdversarialCase(
        case_id="adv-persian-mixed-primary",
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
    """Run deterministic Phase 9.3 credibility, freshness, and syndication benchmark checks."""
    results: list[dict[str, Any]] = []
    passed = 0
    for case in ADVERSARIAL_CREDIBILITY_CASES:
        res = assess_source_credibility(case.source, research_question=case.research_question)
        ok = res.credibility_level in case.expected_level_in
        if case.expected_tier is not None:
            ok = ok and (res.source_tier == case.expected_tier)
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
                "snippet_only": res.snippet_only,
                "warnings": res.warnings,
            }
        )

    # Syndication adversarial check (mirrored article must NOT count as independent corroboration)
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

    # Freshness adversarial check (outdated doc for current version query)
    fresh = evaluate_source_freshness("2018-01-15", temporal_intent="current")
    fresh_ok = fresh.get("status") == "stale"

    return {
        "credibility_cases_total": len(ADVERSARIAL_CREDIBILITY_CASES),
        "credibility_cases_passed": passed,
        "syndication_check_passed": syn_ok,
        "stale_freshness_check_passed": fresh_ok,
        "all_passed": (passed == len(ADVERSARIAL_CREDIBILITY_CASES)) and syn_ok and fresh_ok,
        "details": results,
    }
