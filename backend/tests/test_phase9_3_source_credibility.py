"""Deterministic tests for Phase 9.3 source credibility, independence & benchmark suite."""

from __future__ import annotations

from app.agents.source_credibility import assess_source_credibility, summarize_source_credibility
from app.evaluation.credibility_benchmark import run_credibility_benchmark
from app.services.report_service import build_structured_report


def test_domain_suffix_alone_never_grants_high_credibility() -> None:
    empty_gov = assess_source_credibility(
        {"url": "https://example.gov/empty", "title": "Empty Gov Page", "extracted_content": "", "status": "fetched"},
        research_question="What are the latest inflation figures?",
    )
    assert empty_gov.credibility_level == "unknown"
    assert empty_gov.credibility_score is None
    assert empty_gov.publication_date_present is False

    irrelevant_gov = assess_source_credibility(
        {
            "url": "https://agency.gov/farming",
            "title": "Corn Yield Statistics",
            "extracted_content": (
                "Corn yield increased across rural midwestern counties due to favorable rainfall, "
                "irrigation improvements, fertilizer timing, and soil moisture conditions during the planting season."
            ),
            "status": "fetched",
        },
        research_question="How does Python asyncio TaskGroup cancel tasks?",
    )
    assert irrelevant_gov.credibility_level != "high"
    assert any("relevance" in w.lower() for w in irrelevant_gov.warnings)


def test_unfamiliar_domain_with_primary_methodology_and_citations_is_not_rejected() -> None:
    res = assess_source_credibility(
        {
            "url": "https://small-lab.example/wal-study",
            "title": "SQLite WAL Benchmark Methodology",
            "author": "A. Engineer",
            "published_date": "2026-06-01",
            "extracted_content": (
                "Methodology: We ran SQLite WAL benchmarks with sample size n=500. "
                "Experimental setup and dataset cite doi:10.1000/wal and https://sqlite.org/wal.html."
            ),
            "status": "fetched",
        },
        research_question="SQLite WAL benchmark methodology",
    )
    assert res.source_category == "expert_analysis"
    assert res.source_tier == "primary"
    assert res.credibility_level in {"moderate", "high"}
    assert res.methodology_transparent is True
    assert res.has_citations_or_references is True


def test_snippet_only_source_is_capped_and_flagged() -> None:
    res = assess_source_credibility(
        {
            "url": "https://docs.python.org/3/library/asyncio.html",
            "title": "asyncio docs",
            "snippet": "asyncio provides TaskGroup for structured concurrency.",
            "extracted_content": "",
            "status": "fetched",
        },
        research_question="Python asyncio TaskGroup",
    )
    assert res.snippet_only is True
    assert res.full_content_retrieved is False
    assert res.credibility_level != "high"
    assert any("snippet" in w.lower() for w in res.warnings)


def test_inaccessible_source_remains_unknown_and_never_fabricates_metadata() -> None:
    res = assess_source_credibility(
        {"url": "https://nature.com/articles/paywalled", "status": "blocked"},
        research_question="CRISPR clinical outcomes",
    )
    assert res.accessible is False
    assert res.credibility_level == "unknown"
    assert res.credibility_score is None
    assert res.author_present is False
    assert res.publication_date_present is False


def test_summary_and_report_integration_preserve_backward_compatibility() -> None:
    sources = [
        {
            "url": "https://sqlite.org/wal.html",
            "title": "SQLite WAL",
            "extracted_content": "SQLite WAL mode lets readers and one writer run concurrently with references at https://sqlite.org/docs.html and methodology notes.",
            "status": "fetched",
        },
        {
            "url": "https://reddit.com/r/sqlite/post",
            "title": "Forum post",
            "snippet": "Some opinion about WAL.",
            "status": "fetched",
        },
    ]
    summary = summarize_source_credibility(sources, research_question="SQLite WAL concurrency")
    assert summary["total_urls"] == 2
    assert summary["unique_domains"] == 2
    assert summary["full_content_sources"] == 1
    assert summary["snippet_only_sources"] == 1

    _, _, report_json = build_structured_report(
        task_id="t-93",
        title="Phase 9.3 Report",
        question="SQLite WAL concurrency",
        objective="Evaluate WAL",
        methodology="Docs",
        subquestions=[],
        executive_summary="Summary",
        synthesis_notes="Notes",
        findings=[],
        sources=sources,
        contradictions=[],
        gaps=[],
        limitations=[],
        confidence_level="low",
        confidence_score=0.4,
        model_name="qwen2.5:7b-instruct",
        search_provider="duckduckgo",
        iterations=1,
    )
    assert "source_credibility_summary" in report_json
    assert report_json["source_credibility_summary"]["total_urls"] == 2


def test_adversarial_credibility_benchmark_passes_all_cases() -> None:
    bench = run_credibility_benchmark()
    assert bench["all_passed"] is True, bench
    assert bench["credibility_cases_passed"] == bench["credibility_cases_total"]
    assert bench["syndication_check_passed"] is True
    assert bench["stale_freshness_check_passed"] is True
