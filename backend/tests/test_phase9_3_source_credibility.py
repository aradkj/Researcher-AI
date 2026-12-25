"""Deterministic tests for Phase 9.3.1 source credibility, retrieval states & benchmark suite."""

from __future__ import annotations

from app.agents.source_credibility import (
    SourceCredibilityAssessment,
    assess_source_credibility,
    summarize_source_credibility,
)
from app.evaluation.credibility_benchmark import run_credibility_benchmark
from app.services.report_service import build_structured_report


def test_arxiv_scholar_and_doi_are_not_labeled_peer_reviewed() -> None:
    arxiv = assess_source_credibility(
        {
            "url": "https://arxiv.org/abs/2601.00001",
            "title": "Transformer Scaling Study",
            "extracted_content": "We run experiments across multiple model sizes with benchmarks and methodology references.",
            "status": "fetched",
        }
    )
    assert arxiv.document_type == "preprint"
    assert arxiv.peer_review_status == "not_peer_reviewed"
    assert arxiv.source_category != "peer_reviewed_academic"
    assert arxiv.score_kind == "uncalibrated_heuristic"

    scholar = assess_source_credibility(
        {"url": "https://scholar.google.com/scholar?q=mvcc", "title": "Google Scholar", "status": "search_result"}
    )
    assert scholar.document_type == "search_index"
    assert scholar.hosting_platform == "google_scholar_index"
    assert scholar.publisher_identity == "unknown"
    assert scholar.peer_review_status == "unknown"
    assert scholar.accessible is False

    doi = assess_source_credibility(
        {
            "url": "https://doi.org/10.1000/abc",
            "title": "DOI Record",
            "extracted_content": "Persistent identifier resolver metadata pointing to a study on climate sensitivity.",
            "status": "fetched",
        }
    )
    assert doi.hosting_platform == "doi_resolver"
    assert doi.peer_review_status == "unknown"
    assert doi.source_tier == "unknown"


def test_systematic_review_opinion_and_journalism_are_secondary() -> None:
    rev = assess_source_credibility(
        {
            "url": "https://nature.com/articles/sr-1",
            "title": "A Systematic Review of Local LLMs",
            "extracted_content": "This systematic review summarizes 25 published studies with methodology and references.",
            "status": "fetched",
        }
    )
    assert rev.document_type == "systematic_review"
    assert rev.source_tier == "secondary"

    opinion = assess_source_credibility(
        {
            "url": "https://example.org/op",
            "title": "Opinion: Monoliths Win",
            "extracted_content": "In my view monoliths win for small teams. References: https://example.com/a",
            "status": "fetched",
        }
    )
    assert opinion.document_type == "opinion"
    assert opinion.source_tier == "secondary"

    news = assess_source_credibility(
        {
            "url": "https://reuters.com/tech/ai",
            "title": "New AI Study Reported",
            "extracted_content": "Researchers published a study showing gains in efficiency.",
            "status": "fetched",
        }
    )
    assert news.document_type == "journalism"
    assert news.source_tier == "secondary"


def test_domain_suffix_alone_never_grants_high_credibility() -> None:
    empty_gov = assess_source_credibility(
        {"url": "https://example.gov/empty", "title": "Empty Gov Page", "extracted_content": "", "status": "fetched"},
        research_question="What are the latest inflation figures?",
    )
    assert empty_gov.credibility_level == "unknown"
    assert empty_gov.credibility_score is None
    assert empty_gov.retrieval_state == "empty_content"

    irrelevant_gov = assess_source_credibility(
        {
            "url": "https://agency.gov/farming",
            "title": "Corn Yield Statistics",
            "extracted_content": (
                "Corn yield increased across rural midwestern counties due to favorable rainfall, "
                "irrigation improvements, fertilizer timing, and soil moisture conditions during the planting season."
            ),
            "status": "fetched",
            "content_complete": True,
        },
        research_question="How does Python asyncio TaskGroup cancel tasks?",
    )
    assert irrelevant_gov.credibility_level != "high"
    assert any("relevance" in w.lower() for w in irrelevant_gov.warnings)


def test_explicit_retrieval_states_and_unknown_status_fail_closed() -> None:
    snippet = assess_source_credibility(
        {
            "url": "https://docs.python.org/3/library/asyncio.html",
            "title": "asyncio docs",
            "snippet": "asyncio provides TaskGroup.",
            "extracted_content": "",
            "status": "fetched",
        }
    )
    assert snippet.retrieval_state == "snippet_only"
    assert snippet.snippet_only is True
    assert snippet.credibility_level != "high"

    partial = assess_source_credibility(
        {
            "url": "https://postgresql.org/docs/16/wal.html",
            "title": "WAL",
            "extracted_content": "Short truncated excerpt about WAL.",
            "status": "fetched",
            "extraction_status": "truncated",
        }
    )
    assert partial.retrieval_state == "partial_extraction"
    assert partial.full_content_retrieved is False
    assert partial.credibility_level != "high"

    unknown_st = assess_source_credibility(
        {"url": "https://example.org/x", "extracted_content": "Hello world", "status": "unexpected_state"}
    )
    assert unknown_st.retrieval_state == "unknown"
    assert unknown_st.accessible is False
    assert unknown_st.credibility_level == "unknown"


def test_legacy_credibility_dict_backward_compatibility() -> None:
    legacy = {
        "source_category": "general_web",
        "source_tier": "unknown",
        "credibility_level": "low",
        "credibility_score": 0.3,
        "domain": "example.org",
    }
    parsed = SourceCredibilityAssessment.model_validate(legacy)
    assert parsed.hosting_platform == "unknown"
    assert parsed.peer_review_status == "unknown"
    assert parsed.retrieval_state == "unknown"


def test_summary_and_report_integration_preserve_backward_compatibility() -> None:
    sources = [
        {
            "url": "https://sqlite.org/wal.html",
            "title": "SQLite WAL",
            "extracted_content": "SQLite WAL mode lets readers and one writer run concurrently with references at https://sqlite.org/docs.html and methodology notes.",
            "status": "fetched",
            "content_complete": True,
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
    assert summary["score_kind"] == "uncalibrated_heuristic"
    assert "retrieval_state_counts" in summary
    assert "peer_review_counts" in summary

    _, _, report_json = build_structured_report(
        task_id="t-931",
        title="Phase 9.3.1 Report",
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
    assert report_json["source_credibility_summary"]["score_kind"] == "uncalibrated_heuristic"


def test_adversarial_credibility_benchmark_passes_all_cases() -> None:
    bench = run_credibility_benchmark()
    assert bench["all_passed"] is True, bench
    assert bench["credibility_cases_passed"] == 15
    assert bench["syndication_check_passed"] is True
    assert bench["stale_freshness_check_passed"] is True
    assert bench["missing_date_unknown_check_passed"] is True
