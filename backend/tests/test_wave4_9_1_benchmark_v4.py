"""Wave 4.9.1 Benchmark V4 — 42 deterministic scenarios for fail-closed verification,
compound-claim attribution, truncation completeness, and full LangGraph execution.

Execution levels are labeled honestly: `unit`, `component`, `langgraph_integration`.
"""

from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from app.agents.graph import build_research_graph
from app.agents.nodes.common import ResearchGraphDeps
from app.agents.research_quality import (
    VerificationResult,
    calibrate_confidence,
    classify_claim_pair_conflict,
    detect_syndicated_sources,
    evaluate_source_freshness,
    validate_synthesis_prose,
    verify_claim_against_evidence,
)
from app.agents.tools.web_extractor import SourceMetadata
from app.integrations.search.providers import SearchResultItem
from app.services.report_service import build_structured_report


@pytest.mark.parametrize(
    ("case_id", "level", "excerpt_val", "expected_supported"),
    [
        ("01_ev_true", "unit", True, True),
        ("02_ev_false", "unit", False, False),
        ("03_ev_missing", "unit", "__MISSING__", False),
        ("04_ev_null", "unit", None, False),
        ("05_ev_empty_str", "unit", "", False),
        ("06_ev_str_true", "unit", "true", False),
        ("07_ev_str_yes", "unit", "yes", False),
        ("08_ev_int_one", "unit", 1, False),
        ("09_ev_int_zero", "unit", 0, False),
    ],
)
def test_benchmark_v4_fail_closed_excerpt_verified_matrix(
    case_id: str,
    level: str,
    excerpt_val: Any,
    expected_supported: bool,
) -> None:
    assert level == "unit"
    ev_item: dict[str, Any] = {
        "evidence_id": "ev-1",
        "source_url": "https://postgresql.org/docs/16/wal.html",
        "exact_excerpt": "PostgreSQL 16 uses WAL for crash recovery.",
    }
    if excerpt_val != "__MISSING__":
        ev_item["excerpt_verified"] = excerpt_val

    vr = verify_claim_against_evidence(
        claim_id=case_id,
        claim="PostgreSQL 16 uses WAL for crash recovery.",
        evidence_items=[ev_item],
        cited_source_url="https://postgresql.org/docs/16/wal.html",
    )
    prose = validate_synthesis_prose(
        executive_summary="PostgreSQL 16 uses WAL for crash recovery.",
        synthesis_notes="",
        key_takeaways=[],
        sources=[{"url": "https://postgresql.org/docs/16/wal.html"}],
        evidence_items=[ev_item],
        findings=[],
    )
    if expected_supported:
        assert vr.verification_status == "supported"
        assert prose["status_counts"]["supported"] == 1
    else:
        assert vr.verification_status != "supported"
        assert prose["status_counts"]["supported"] == 0


@pytest.mark.parametrize(
    ("case_id", "level"),
    [
        ("10_malformed_non_dict_evidence", "unit"),
        ("11_valid_url_no_verified_excerpt", "unit"),
        ("12_verified_excerpt_irrelevant_to_claim", "unit"),
        ("13_compound_claim_partial_support", "unit"),
        ("14_compound_claim_full_support", "unit"),
        ("15_causal_overclaim_from_correlation", "unit"),
        ("16_comparative_overclaim_unverified", "unit"),
        ("17_universal_guarantee_overclaim", "unit"),
        ("18_numeric_coincidence_unrelated_source", "unit"),
        ("19_unit_mismatch_seconds_vs_years", "unit"),
        ("20_bound_mismatch_at_least_vs_up_to", "unit"),
        ("21_persian_mixed_technical_claim", "unit"),
        ("22_persian_negation_preserved", "unit"),
        ("23_version_specific_disjoint_not_contradicted", "unit"),
        ("24_contradictory_evidence_preserved", "unit"),
        ("25_stale_source_penalized_for_current", "component"),
        ("26_future_date_not_counted_fresh", "component"),
        ("27_duplicate_publisher_syndication", "component"),
        ("28_zero_claims_completeness", "unit"),
        ("29_one_claim_completeness", "unit"),
        ("30_exact_40_claims_complete", "unit"),
        ("31_41_claims_truncated_incomplete", "unit"),
        ("32_120_claims_bounded_and_consistent", "unit"),
        ("33_duplicate_claims_counted_deterministically", "unit"),
        ("34_cross_format_truncation_consistency", "component"),
        ("35_legacy_report_compatibility", "component"),
        ("36_unknown_status_fails_closed", "component"),
        ("37_malformed_claim_whitespace_only", "unit"),
        ("38_negative_and_decimal_numbers", "unit"),
        ("39_currency_unit_distinction", "unit"),
    ],
)
def test_benchmark_v4_cases_10_to_39(case_id: str, level: str) -> None:
    assert level in {"unit", "component"}
    ref = date(2026, 6, 1)

    if case_id == "10_malformed_non_dict_evidence":
        r = validate_synthesis_prose(
            executive_summary="PostgreSQL 16 uses WAL.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=["bad-record", None, 123],  # type: ignore[list-item]
            findings=[],
        )
        assert r["status_counts"]["supported"] == 0

    elif case_id == "11_valid_url_no_verified_excerpt":
        r = validate_synthesis_prose(
            executive_summary="PostgreSQL 16 uses WAL per https://postgresql.org/docs/16/wal.html.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[{"url": "https://postgresql.org/docs/16/wal.html"}],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://postgresql.org/docs/16/wal.html",
                    "exact_excerpt": "PostgreSQL 16 uses WAL.",
                    "excerpt_verified": False,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["supported"] == 0

    elif case_id == "12_verified_excerpt_irrelevant_to_claim":
        r = validate_synthesis_prose(
            executive_summary="Quantum computing breaks RSA encryption today.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://postgresql.org/docs/16/wal.html",
                    "exact_excerpt": "PostgreSQL 16 uses WAL for crash recovery.",
                    "excerpt_verified": True,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["unsupported"] == 1

    elif case_id == "13_compound_claim_partial_support":
        r = validate_synthesis_prose(
            executive_summary="PostgreSQL 16 uses WAL for crash recovery; and QuantumEngine eliminates disk latency completely.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[{"url": "https://postgresql.org/docs/16/wal.html"}],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://postgresql.org/docs/16/wal.html",
                    "exact_excerpt": "PostgreSQL 16 uses WAL for crash recovery.",
                    "excerpt_verified": True,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["supported"] == 0
        assert r["status_counts"]["partially_supported"] == 1

    elif case_id == "14_compound_claim_full_support":
        r = validate_synthesis_prose(
            executive_summary="PostgreSQL 16 uses WAL; and PostgreSQL 16 supports GIN indexes.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[{"url": "https://postgresql.org/docs/16/wal.html"}],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://postgresql.org/docs/16/wal.html",
                    "exact_excerpt": "PostgreSQL 16 uses WAL and PostgreSQL 16 supports GIN indexes.",
                    "excerpt_verified": True,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["supported"] == 1

    elif case_id == "15_causal_overclaim_from_correlation":
        r = validate_synthesis_prose(
            executive_summary="GIN index usage causes 30% higher memory consumption.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://a.example/gin",
                    "exact_excerpt": "GIN index usage is correlated with 30% higher memory consumption.",
                    "excerpt_verified": True,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["supported"] == 0
        assert r["status_counts"]["unverifiable"] == 1

    elif case_id == "16_comparative_overclaim_unverified":
        r = validate_synthesis_prose(
            executive_summary="System X is faster than System Y and more reliable.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[],
            findings=[],
        )
        assert r["status_counts"]["unverifiable"] == 1

    elif case_id == "17_universal_guarantee_overclaim":
        r = validate_synthesis_prose(
            executive_summary="This architecture guarantees zero downtime and never fails.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[],
            findings=[],
        )
        assert r["status_counts"]["unverifiable"] == 1

    elif case_id == "18_numeric_coincidence_unrelated_source":
        r = validate_synthesis_prose(
            executive_summary="SystemBeta achieves 50% faster compilation.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://a.example/retail",
                    "exact_excerpt": "Retail revenue rose 50% in Q4.",
                    "excerpt_verified": True,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["supported"] == 0

    elif case_id == "19_unit_mismatch_seconds_vs_years":
        r = validate_synthesis_prose(
            executive_summary="Failover completed in 3 years.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://a.example/failover",
                    "exact_excerpt": "Failover completed in 3 seconds.",
                    "excerpt_verified": True,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["numeric_mismatch"] == 1

    elif case_id == "20_bound_mismatch_at_least_vs_up_to":
        r = validate_synthesis_prose(
            executive_summary="Compression saves at least 50% disk space.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://a.example/comp",
                    "exact_excerpt": "Compression saves up to 50% disk space.",
                    "excerpt_verified": True,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["supported"] == 0

    elif case_id == "21_persian_mixed_technical_claim":
        r = validate_synthesis_prose(
            executive_summary="سیستم PostgreSQL 16 از ایندکس GIN پشتیبانی می‌کند.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://a.example/fa",
                    "exact_excerpt": "سیستم PostgreSQL 16 از ایندکس GIN پشتیبانی می‌کند.",
                    "excerpt_verified": True,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["supported"] == 1

    elif case_id == "22_persian_negation_preserved":
        assert classify_claim_pair_conflict("این قابلیت پشتیبانی می‌شود.", "این قابلیت پشتیبانی نمی‌شود.") == "contradiction"

    elif case_id == "23_version_specific_disjoint_not_contradicted":
        assert classify_claim_pair_conflict("Python 3.11 uses 10% less RAM.", "Python 3.12 uses 25% less RAM.") == "scope_different"

    elif case_id == "24_contradictory_evidence_preserved":
        r = validate_synthesis_prose(
            executive_summary="Cache hit ratio is 90%.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[
                {
                    "evidence_id": "ev-1",
                    "source_url": "https://a.example/cache",
                    "exact_excerpt": "Cache hit ratio is 20%.",
                    "excerpt_verified": True,
                }
            ],
            findings=[],
        )
        assert r["status_counts"]["contradicted"] == 1

    elif case_id == "25_stale_source_penalized_for_current":
        cb = calibrate_confidence(
            findings=[{"claim": "F", "source_url": "https://a.example", "verification_status": "supported"}],
            verification_results=[VerificationResult(claim_id="1", original_claim="F", verification_status="supported", rationale="ok")],
            sources=[{"url": "https://a.example", "published_date": "2020-01-01", "quality_score": 0.9}],
            temporal_intent="current",
            reference_date=ref,
        )
        assert "stale_sources" in cb.penalties and cb.score <= 0.69

    elif case_id == "26_future_date_not_counted_fresh":
        assert evaluate_source_freshness("2030-01-01", reference_date=ref, temporal_intent="current")["status"] == "future_date"

    elif case_id == "27_duplicate_publisher_syndication":
        body = " ".join(f"word{i}" for i in range(25))
        res = detect_syndicated_sources(
            [
                {"url": "https://a.example/1", "extracted_content": body},
                {"url": "https://b.example/2", "extracted_content": body},
            ]
        )
        assert res["publisher_independence"] == "unknown" and res["syndication_detected"] is True

    elif case_id == "28_zero_claims_completeness":
        r = validate_synthesis_prose(executive_summary="", synthesis_notes="", key_takeaways=[], sources=[], evidence_items=[], findings=[])
        assert r["validation_complete"] is True and r["total_claims_detected"] == 0

    elif case_id == "29_one_claim_completeness":
        r = validate_synthesis_prose(executive_summary="One factual claim sentence.", synthesis_notes="", key_takeaways=[], sources=[], evidence_items=[], findings=[])
        assert r["validation_complete"] is True and r["claims_validated_count"] == 1 and r["claims_omitted_count"] == 0

    elif case_id == "30_exact_40_claims_complete":
        lines = [f"Claim statement number {i} is recorded here." for i in range(40)]
        r = validate_synthesis_prose(executive_summary="\n".join(lines), synthesis_notes="", key_takeaways=[], sources=[], evidence_items=[], findings=[])
        assert r["validation_complete"] is True and r["claims_validated_count"] == 40 and r["claims_omitted_count"] == 0

    elif case_id == "31_41_claims_truncated_incomplete":
        lines = [f"Claim statement number {i} is recorded here." for i in range(41)]
        r = validate_synthesis_prose(executive_summary="\n".join(lines), synthesis_notes="", key_takeaways=[], sources=[], evidence_items=[], findings=[])
        assert r["validation_complete"] is False and r["validation_truncated"] is True
        assert r["total_claims_detected"] == 41 and r["claims_validated_count"] == 40 and r["claims_omitted_count"] == 1

    elif case_id == "32_120_claims_bounded_and_consistent":
        lines = [f"Claim statement number {i} is recorded here." for i in range(120)]
        r = validate_synthesis_prose(executive_summary="\n".join(lines), synthesis_notes="", key_takeaways=[], sources=[], evidence_items=[], findings=[])
        assert r["total_claims_detected"] == 120 and r["claims_validated_count"] == 40 and r["claims_omitted_count"] == 80
        assert r["claims_requiring_review_count"] == 120

    elif case_id == "33_duplicate_claims_counted_deterministically":
        lines = ["Duplicate factual sentence here.", "Duplicate factual sentence here."]
        r = validate_synthesis_prose(executive_summary="\n".join(lines), synthesis_notes="", key_takeaways=[], sources=[], evidence_items=[], findings=[])
        assert r["total_claims_detected"] == 2 and len(r["claims_trace"]) == 2

    elif case_id == "34_cross_format_truncation_consistency":
        lines = [f"Claim statement number {i} is recorded here." for i in range(45)]
        sv = validate_synthesis_prose(executive_summary="\n".join(lines), synthesis_notes="", key_takeaways=[], sources=[], evidence_items=[], findings=[])
        md, html_doc, rjson = build_structured_report(
            task_id="t34", title="T", question="Q", objective="O", methodology="M", subquestions=[],
            executive_summary="E", synthesis_notes="", findings=[], sources=[], contradictions=[], gaps=[],
            limitations=[], confidence_level="low", confidence_score=0.3, model_name="m",
            search_provider="duckduckgo", iterations=1, synthesis_validation=sv,
        )
        assert "complete: `False` (`40/45` validated, `5` omitted)" in md
        assert "40/45" in html_doc
        assert rjson["synthesis_validation"]["validation_complete"] is False

    elif case_id == "35_legacy_report_compatibility":
        _, _, rjson = build_structured_report(
            task_id="t35", title="Legacy", question="Q", objective="O", methodology="M", subquestions=[],
            executive_summary="E", synthesis_notes="", findings=[], sources=[], contradictions=[], gaps=[],
            limitations=[], confidence_level="low", confidence_score=0.3, model_name="m",
            search_provider="duckduckgo", iterations=1,
        )
        assert rjson["synthesis_validation"] == {}

    elif case_id == "36_unknown_status_fails_closed":
        _, _, rjson = build_structured_report(
            task_id="t36", title="Unknown", question="Q", objective="O", methodology="M", subquestions=[],
            executive_summary="E", synthesis_notes="",
            findings=[{"claim": "Weird", "source_url": "https://a.example", "verification_status": "invented_status"}],
            sources=[], contradictions=[], gaps=[], limitations=[], confidence_level="low",
            confidence_score=0.2, model_name="m", search_provider="duckduckgo", iterations=1,
        )
        assert rjson["findings_partition"]["established"] == []
        assert len(rjson["findings_partition"]["unverified"]) == 1

    elif case_id == "37_malformed_claim_whitespace_only":
        r = validate_synthesis_prose(executive_summary="   \n  \t  ", synthesis_notes="", key_takeaways=[], sources=[], evidence_items=[], findings=[])
        assert r["status"] == "empty"

    elif case_id == "38_negative_and_decimal_numbers":
        r = validate_synthesis_prose(
            executive_summary="Temperature dropped by 2.5% in 2025.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[{"evidence_id": "ev-1", "exact_excerpt": "Temperature dropped by 2.5% in 2025.", "excerpt_verified": True}],
            findings=[],
        )
        assert r["status_counts"]["supported"] == 1

    elif case_id == "39_currency_unit_distinction":
        r = validate_synthesis_prose(
            executive_summary="Cloud cost was 100 eur.",
            synthesis_notes="",
            key_takeaways=[],
            sources=[],
            evidence_items=[{"evidence_id": "ev-1", "exact_excerpt": "Cloud cost was 100 usd.", "excerpt_verified": True}],
            findings=[],
        )
        assert r["status_counts"]["numeric_mismatch"] == 1


# ---------------------------------------------------------------------------
# Cases 40–42: Full Compiled LangGraph Integration Scenarios
# ---------------------------------------------------------------------------


class _StubOllama:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    async def chat(self, model: str, messages: list[dict[str, str]], **kwargs: Any) -> Any:
        return SimpleNamespace(model=model, content=json.dumps(self._handler(messages[-1]["content"])))


class _StubSearch:
    def __init__(self, results: list[SearchResultItem]) -> None:
        self._results = results
        self.name = "duckduckgo"
        self.last_provider_used = ""
        self.last_attempts: list[dict[str, str]] = []

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.last_provider_used = self.name
        self.last_attempts = [{"provider": self.name, "outcome": "ok"}]
        return list(self._results[:max_results])


@pytest.mark.asyncio
async def test_40_full_graph_unverified_excerpt_fails_closed() -> None:
    def _h(prompt: str) -> dict[str, Any]:
        if "decompose it" in prompt:
            return {"title": "T", "normalized_question": "Q", "objective": "O", "key_concepts": [], "subquestions": ["Q"]}
        if "web research plan" in prompt:
            return {"methodology": "M", "planned_queries": ["Q"], "quality_criteria": []}
        if "Extract concrete, verifiable findings" in prompt:
            return {
                "findings": [
                    {
                        "subquestion": "Q",
                        "claim": "PostgreSQL 16 uses WAL.",
                        "evidence_excerpt": "Paraphrased non-matching quote completely altered.",
                        "source_url": "https://postgresql.org/docs/16/wal.html",
                        "claim_type": "fact",
                        "confidence": 0.9,
                    }
                ],
                "source_summaries": {},
            }
        if "Critically evaluate" in prompt:
            return {"contradictions": [], "gaps": [], "limitations": [], "follow_up_queries": [], "confidence_level": "low", "confidence_score": 0.3, "needs_more_research": False}
        return {"executive_summary": "PostgreSQL 16 uses WAL.", "synthesis_notes": "", "key_takeaways": []}

    async def _fetch(url: str, **kwargs: Any) -> SourceMetadata:
        return SourceMetadata(extracted_text="Completely different source text about B-tree.", final_url=url, canonical_url=url, http_status=200, content_type="text/html")

    deps = ResearchGraphDeps(ollama=_StubOllama(_h), search_provider=_StubSearch([SearchResultItem(title="PG", url="https://postgresql.org/docs/16/wal.html", snippet="s", provider="duckduckgo")]), resolve_dns_for_fetch=False)  # type: ignore[arg-type]
    with patch("app.agents.graph.fetch_and_extract_source_metadata", side_effect=_fetch):
        out = await build_research_graph(deps).ainvoke({"task_id": "g40", "raw_question": "PostgreSQL 16 WAL?", "model_name": "m", "max_iterations": 1, "max_searches": 2, "max_sources": 4})
    assert out["report_json"]["synthesis_validation"]["status_counts"]["supported"] == 0


@pytest.mark.asyncio
async def test_41_full_graph_truncated_synthesis_validation_disclosed() -> None:
    many_lines = "\n".join(f"Sentence number {i} in synthesis output." for i in range(45))

    def _h(prompt: str) -> dict[str, Any]:
        if "decompose it" in prompt:
            return {"title": "T", "normalized_question": "Q", "objective": "O", "key_concepts": [], "subquestions": ["Q"]}
        if "web research plan" in prompt:
            return {"methodology": "M", "planned_queries": ["Q"], "quality_criteria": []}
        if "Extract concrete, verifiable findings" in prompt:
            return {"findings": [{"subquestion": "Q", "claim": "PG 16 uses WAL.", "evidence_excerpt": "PG 16 uses WAL.", "source_url": "https://postgresql.org/docs/16/wal.html", "claim_type": "fact", "confidence": 0.9}], "source_summaries": {}}
        if "Critically evaluate" in prompt:
            return {"contradictions": [], "gaps": [], "limitations": [], "follow_up_queries": [], "confidence_level": "high", "confidence_score": 0.85, "needs_more_research": False}
        return {"executive_summary": many_lines, "synthesis_notes": "", "key_takeaways": []}

    async def _fetch(url: str, **kwargs: Any) -> SourceMetadata:
        return SourceMetadata(extracted_text="PG 16 uses WAL.", final_url=url, canonical_url=url, http_status=200, content_type="text/html")

    deps = ResearchGraphDeps(ollama=_StubOllama(_h), search_provider=_StubSearch([SearchResultItem(title="PG", url="https://postgresql.org/docs/16/wal.html", snippet="s", provider="duckduckgo")]), resolve_dns_for_fetch=False)  # type: ignore[arg-type]
    with patch("app.agents.graph.fetch_and_extract_source_metadata", side_effect=_fetch):
        out = await build_research_graph(deps).ainvoke({"task_id": "g41", "raw_question": "PG 16 WAL?", "model_name": "m", "max_iterations": 1, "max_searches": 2, "max_sources": 4})
    sv = out["report_json"]["synthesis_validation"]
    assert sv["validation_complete"] is False
    assert sv["claims_omitted_count"] == 5
    assert "complete: `False`" in out["report_markdown"]


@pytest.mark.asyncio
async def test_42_full_graph_contradicted_sources_never_marked_established() -> None:
    def _h(prompt: str) -> dict[str, Any]:
        if "decompose it" in prompt:
            return {"title": "T", "normalized_question": "Q", "objective": "O", "key_concepts": [], "subquestions": ["Q"]}
        if "web research plan" in prompt:
            return {"methodology": "M", "planned_queries": ["Q"], "quality_criteria": []}
        if "Extract concrete, verifiable findings" in prompt:
            if "a.example" in prompt:
                return {"findings": [{"subquestion": "Q", "claim": "Overhead is 10%.", "evidence_excerpt": "Overhead is 10%.", "source_url": "https://a.example/1", "claim_type": "fact", "confidence": 0.8}], "source_summaries": {}}
            return {"findings": [{"subquestion": "Q", "claim": "Overhead is 40%.", "evidence_excerpt": "Overhead is 40%.", "source_url": "https://b.example/2", "claim_type": "fact", "confidence": 0.8}], "source_summaries": {}}
        if "Critically evaluate" in prompt:
            return {"contradictions": [], "gaps": [], "limitations": [], "follow_up_queries": [], "confidence_level": "medium", "confidence_score": 0.6, "needs_more_research": False}
        return {"executive_summary": "Overhead is 10%.", "synthesis_notes": "", "key_takeaways": []}

    async def _fetch(url: str, **kwargs: Any) -> SourceMetadata:
        txt = "Overhead is 10%." if "a.example" in url else "Overhead is 40%."
        return SourceMetadata(extracted_text=txt, final_url=url, canonical_url=url, http_status=200, content_type="text/html")

    deps = ResearchGraphDeps(
        ollama=_StubOllama(_h),  # type: ignore[arg-type]
        search_provider=_StubSearch([
            SearchResultItem(title="A", url="https://a.example/1", snippet="s", provider="duckduckgo"),
            SearchResultItem(title="B", url="https://b.example/2", snippet="s", provider="duckduckgo"),
        ]),
        resolve_dns_for_fetch=False,
    )
    with patch("app.agents.graph.fetch_and_extract_source_metadata", side_effect=_fetch):
        out = await build_research_graph(deps).ainvoke({"task_id": "g42", "raw_question": "Overhead?", "model_name": "m", "max_iterations": 1, "max_searches": 2, "max_sources": 4})
    assert out["report_json"]["findings_partition"]["established"] == []
    assert len(out["report_json"]["findings_partition"]["contradicted"]) == 2
