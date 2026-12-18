"""Deterministic Wave 3 regression tests: modularity, chunking, provenance, dedup, verification, calibration."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from app.agents.graph import ResearchGraphDeps, build_research_graph
from app.agents.nodes import (
    make_claim_verification_node,
    make_evidence_evaluation_node,
    make_evidence_extraction_node,
    make_intake_node,
    make_report_generation_node,
    make_synthesis_node,
)
from app.agents.research_quality import (
    ConfidenceBreakdown,
    VerificationResult,
    calibrate_confidence,
    check_numeric_and_temporal_consistency,
    chunk_source_text,
    classify_confidence,
    decompose_claim,
    deduplicate_findings,
    verify_claim_against_evidence,
    verify_excerpt_in_source,
)
from app.agents.tools.web_extractor import SourceMetadata
from app.integrations.ollama.client import OllamaGenerationResult
from app.integrations.search.providers import SearchResultItem
from app.services.report_service import build_structured_report
from pydantic import ValidationError


class _SeqOllama:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = responses
        self.calls: list[list[dict[str, str]]] = []
        self._idx = 0

    async def chat(self, model: str, messages: list[dict[str, str]], **_kw: Any) -> OllamaGenerationResult:
        self.calls.append(messages)
        payload = self.responses[min(self._idx, len(self.responses) - 1)]
        self._idx += 1
        return OllamaGenerationResult(model=model, content=json.dumps(payload), latency_ms=5)


class _DummySearch:
    name = "mock"
    requires_api_key = False

    def __init__(self, hits: list[SearchResultItem] | None = None) -> None:
        self.hits = hits or []

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        return self.hits[:max_results]


# ---------------------------------------------------------------------------
# AUD-M-003: Isolated node-level unit tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_w3_node_level_intake_and_validation() -> None:
    deps = ResearchGraphDeps(ollama=_SeqOllama([]) , search_provider=_DummySearch())  # type: ignore[arg-type]
    intake = make_intake_node(deps)
    bad = await intake({"raw_question": "hi"})
    assert bad["status"] == "failed"
    assert "too short" in bad["error_message"]

    good = await intake({"raw_question": "  Compare   B-tree   and GIN  "})
    assert good["status"] == "running"
    assert good["normalized_question"] == "Compare B-tree and GIN"
    assert good["stage_history"] == ["intake"]


@pytest.mark.asyncio
async def test_w3_per_source_extraction_isolation_and_failure_tracking() -> None:
    llm = _SeqOllama(
        [
            # Source 1 succeeds with valid excerpt
            {
                "findings": [
                    {
                        "subquestion": "SQ1",
                        "claim": "PostgreSQL GIN indexes accelerate JSONB containment queries.",
                        "evidence_excerpt": "GIN indexes accelerate JSONB containment queries.",
                        "source_url": "https://www.postgresql.org/docs/16/gin.html",
                        "claim_type": "fact",
                        "confidence": 0.9,
                    }
                ],
                "source_summaries": {"https://www.postgresql.org/docs/16/gin.html": "GIN docs."},
            },
            # Source 2 returns malformed injected schema -> MUST fail explicitly without crashing
            {
                "findings": [],
                "source_summaries": {},
                "injected_tool": "rm -rf /",
            },
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=_DummySearch())  # type: ignore[arg-type]
    extract = make_evidence_extraction_node(deps)
    res = await extract(
        {
            "model_name": "qwen2.5:7b-instruct",
            "normalized_question": "How do GIN indexes work?",
            "subquestions": ["SQ1"],
            "sources": [
                {
                    "source_id": "src-1",
                    "url": "https://www.postgresql.org/docs/16/gin.html",
                    "final_url": "https://www.postgresql.org/docs/16/gin.html",
                    "canonical_url": "https://www.postgresql.org/docs/16/gin.html",
                    "title": "PostgreSQL GIN Docs",
                    "status": "fetched",
                    "extracted_content": "In PostgreSQL 16, GIN indexes accelerate JSONB containment queries.",
                },
                {
                    "source_id": "src-2",
                    "url": "https://example.net/bad",
                    "final_url": "https://example.net/bad",
                    "canonical_url": "https://example.net/bad",
                    "title": "Bad Source",
                    "status": "fetched",
                    "extracted_content": "Some external text.",
                },
            ],
        }
    )
    # Exactly one LLM call per source (never merged before provenance)
    assert len(llm.calls) == 2
    assert len(res["findings"]) == 1
    assert res["findings"][0]["excerpt_verified"] is True
    assert res["sources"][0]["extraction_status"] == "completed"
    assert res["sources"][1]["extraction_status"] == "failed"
    assert len(res["extraction_failures"]) == 1
    assert len(res["evidence_items"]) == 1
    assert res["evidence_items"][0]["source_id"] == "src-1"


# ---------------------------------------------------------------------------
# AUD-H-001: Chunking, excerpt recoverability, semantic dedup
# ---------------------------------------------------------------------------


def test_w3_chunking_boundaries_overlap_and_truncation() -> None:
    empty_chunks, empty_trunc = chunk_source_text("src-0", "   ")
    assert empty_chunks == []
    assert empty_trunc is False

    # Long text spanning multiple paragraphs exceeding max_chunks
    long_text = "\n\n".join(
        f"Paragraph {i}. PostgreSQL indexing uses balanced trees and inverted lists for fast queries."
        for i in range(40)
    )
    chunks, truncated = chunk_source_text("src-long", long_text, chunk_size=300, overlap=50, max_chunks=3)
    assert len(chunks) == 3
    assert truncated is True
    assert chunks[0].index == 0
    assert chunks[1].start_char < chunks[0].end_char  # overlap preserved
    assert chunks[2].index == 2

    with pytest.raises(ValueError):
        chunk_source_text("src-bad", "text", chunk_size=50)
    with pytest.raises(ValueError):
        chunk_source_text("src-bad", "text", chunk_size=200, overlap=250)


def test_w3_excerpt_recoverability_rejects_fabricated_quotes() -> None:
    src = "PostgreSQL 16 introduced parallel B-tree index builds that reduce latency by 40%."
    ok, loc = verify_excerpt_in_source("parallel B-tree index builds that reduce latency by 40%", src)
    assert ok is True
    assert loc is not None and loc.startswith("char:")

    bad, bad_loc = verify_excerpt_in_source("PostgreSQL 16 guarantees 99.99% zero-latency queries.", src)
    assert bad is False
    assert bad_loc is None


def test_w3_semantic_dedup_preserves_corroboration_and_never_merges_contradictions() -> None:
    findings = [
        {
            "claim": "PostgreSQL GIN indexes speed up full-text search queries.",
            "source_url": "https://www.postgresql.org/docs/16/textsearch.html",
            "source_id": "src-pg",
            "evidence_ids": ["ev-1"],
        },
        # Near-paraphrase from an independent domain -> merge & preserve BOTH source refs
        {
            "claim": "PostgreSQL GIN indexes speed up full-text search queries",
            "source_url": "https://db-journal.example/gin",
            "source_id": "src-dbj",
            "evidence_ids": ["ev-2"],
        },
        # Contradictory claim -> MUST NOT merge!
        {
            "claim": "PostgreSQL GIN indexes do not speed up full-text search queries.",
            "source_url": "https://skeptic.example/gin",
            "source_id": "src-skep",
            "evidence_ids": ["ev-3"],
        },
        # Different version -> MUST NOT merge!
        {
            "claim": "PostgreSQL 15 GIN indexes speed up full-text search queries.",
            "source_url": "https://archive.example/pg15",
            "source_id": "src-pg15",
            "evidence_ids": ["ev-4"],
        },
    ]
    deduped, removed, contradictions = deduplicate_findings(findings)
    assert removed == 1
    assert len(deduped) == 3  # original+paraphrase merged, contradiction kept, pg15 kept
    assert set(deduped[0]["supporting_source_urls"]) == {
        "https://www.postgresql.org/docs/16/textsearch.html",
        "https://db-journal.example/gin",
    }
    assert set(deduped[0]["evidence_ids"]) == {"ev-1", "ev-2"}
    assert len(contradictions) >= 1
    assert deduped[0]["contradicts_other"] is True
    assert deduped[1]["contradicts_other"] is True


# ---------------------------------------------------------------------------
# AUD-H-007: Decomposition, numeric/version checks, claim verification
# ---------------------------------------------------------------------------


def test_w3_claim_decomposition_and_numeric_temporal_checks() -> None:
    clauses = decompose_claim(
        "PostgreSQL 16 reduces vacuum time by 30%, while B-tree lookups remain under 5 ms."
    )
    assert len(clauses) == 2

    # Version mismatch
    num_ok, temp_ok, mm = check_numeric_and_temporal_consistency(
        "Feature X is supported in version 4.",
        "Feature X is supported in version 5.",
    )
    assert temp_ok is False
    assert any("Version mismatch" in m for m in mm)

    # Unit mismatch (ms vs s)
    num_ok2, _temp_ok2, mm2 = check_numeric_and_temporal_consistency(
        "Median latency is 20 s.",
        "Median latency is 20 ms.",
    )
    assert num_ok2 is False
    assert any("Unit mismatch" in m for m in mm2)


def test_w3_verify_claim_statuses_and_strict_schema() -> None:
    ev_items = [
        {
            "evidence_id": "ev-a",
            "source_url": "https://docs.example/pg16",
            "statement": "PostgreSQL 16 improves bulk copy speed by 40%.",
            "exact_excerpt": "PostgreSQL 16 improves bulk copy speed by 40%.",
            "excerpt_verified": True,
        }
    ]
    sup = verify_claim_against_evidence(
        claim_id="c-1",
        claim="PostgreSQL 16 improves bulk copy speed by 40%.",
        evidence_items=ev_items,
        cited_source_url="https://docs.example/pg16",
    )
    assert sup.verification_status == "supported"
    assert sup.numeric_consistency is True
    assert sup.temporal_consistency is True

    partial = verify_claim_against_evidence(
        claim_id="c-2",
        claim="PostgreSQL 16 improves bulk copy speed by 40%, while eliminating all disk usage.",
        evidence_items=ev_items,
        cited_source_url="https://docs.example/pg16",
    )
    assert partial.verification_status == "partially_supported"

    num_bad = verify_claim_against_evidence(
        claim_id="c-3",
        claim="PostgreSQL 16 improves bulk copy speed by 85%.",
        evidence_items=ev_items,
        cited_source_url="https://docs.example/pg16",
    )
    assert num_bad.verification_status == "contradicted"
    assert num_bad.numeric_consistency is False

    unsupported = verify_claim_against_evidence(
        claim_id="c-3b",
        claim="PostgreSQL 16 encrypts WAL segments using quantum-resistant keys.",
        evidence_items=ev_items,
        cited_source_url="https://docs.example/pg16",
    )
    assert unsupported.verification_status == "unsupported"

    contra = verify_claim_against_evidence(
        claim_id="c-4",
        claim="PostgreSQL 16 does not improve bulk copy speed by 40%.",
        evidence_items=ev_items,
        cited_source_url="https://docs.example/pg16",
    )
    assert contra.verification_status == "contradicted"

    unver = verify_claim_against_evidence(
        claim_id="c-5",
        claim="Anything at all.",
        evidence_items=[],
    )
    assert unver.verification_status == "unverifiable"

    # Strict Pydantic schema rejects unexpected injected fields
    with pytest.raises(ValidationError):
        VerificationResult.model_validate({**sup.model_dump(), "extra_field": "nope"})


# ---------------------------------------------------------------------------
# AUD-H-002: Deterministic confidence calibration & exact thresholds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (1.00, "high"),
        (0.80, "high"),
        (0.79, "medium"),
        (0.55, "medium"),
        (0.54, "low"),
        (0.30, "low"),
        (0.29, "insufficient"),
        (0.00, "insufficient"),
    ],
)
def test_w3_confidence_exact_boundaries(score: float, expected: str) -> None:
    assert classify_confidence(score) == expected


def test_w3_confidence_determinism_penalties_and_caps() -> None:
    sup_v1 = VerificationResult(
        claim_id="c1",
        original_claim="Claim A",
        verification_status="supported",
        supporting_evidence_ids=["ev-1"],
        rationale="ok",
    )
    sup_v2 = VerificationResult(
        claim_id="c2",
        original_claim="Claim B",
        verification_status="supported",
        supporting_evidence_ids=["ev-2"],
        rationale="ok",
    )
    multi_sources = [
        {"url": "https://a.example/1", "quality_score": 0.9, "published_date": "2026-01-01"},
        {"url": "https://b.example/2", "quality_score": 0.9, "published_date": "2026-02-01"},
        {"url": "https://c.example/3", "quality_score": 0.9, "published_date": "2026-03-01"},
    ]
    multi_findings = [
        {"source_url": "https://a.example/1", "supporting_source_urls": ["https://a.example/1", "https://b.example/2"]},
        {"source_url": "https://c.example/3", "supporting_source_urls": ["https://c.example/3"]},
    ]
    b1 = calibrate_confidence(
        findings=multi_findings,
        verification_results=[sup_v1, sup_v2],
        sources=multi_sources,
    )
    b2 = calibrate_confidence(
        findings=multi_findings,
        verification_results=[sup_v1, sup_v2],
        sources=multi_sources,
    )
    assert b1.model_dump() == b2.model_dump()
    assert b1.level == "high"
    assert b1.score >= 0.80

    # Duplicate pages on the SAME domain MUST still trigger single_source cap
    same_domain = calibrate_confidence(
        findings=[
            {"source_url": "https://same.example/p1"},
            {"source_url": "https://same.example/p2"},
        ],
        verification_results=[sup_v1, sup_v2],
        sources=[
            {"url": "https://same.example/p1", "quality_score": 0.95},
            {"url": "https://same.example/p2", "quality_score": 0.95},
        ],
    )
    assert same_domain.independent_domains == 1
    assert "single_source" in same_domain.penalties
    assert same_domain.score <= 0.74
    assert same_domain.level != "high"

    # Contradiction cap
    contra_v = VerificationResult(
        claim_id="c3",
        original_claim="Claim C",
        verification_status="contradicted",
        contradicting_evidence_ids=["ev-9"],
        rationale="conflict",
    )
    contra_b = calibrate_confidence(
        findings=multi_findings,
        verification_results=[sup_v1, contra_v],
        sources=multi_sources,
        contradictions_count=1,
    )
    assert contra_b.score <= 0.64
    assert "contradictions" in contra_b.penalties

    # No evidence -> insufficient
    none_b = calibrate_confidence(findings=[], verification_results=[], sources=[])
    assert none_b.level == "insufficient"
    assert none_b.score < 0.30

    # Missing dates + truncated + unanswered penalties
    pen_b = calibrate_confidence(
        findings=multi_findings,
        verification_results=[sup_v1],
        sources=[{"url": "https://a.example/1", "quality_score": 0.8, "published_date": None}],
        subquestions_count=2,
        unanswered_subquestions=1,
        truncated_sources_count=1,
        requires_freshness=True,
    )
    assert "missing_publication_dates" in pen_b.penalties
    assert "incomplete_extraction" in pen_b.penalties
    assert "unanswered_subquestions" in pen_b.penalties

    with pytest.raises(ValidationError):
        ConfidenceBreakdown.model_validate({**b1.model_dump(), "oops": 1})


# ---------------------------------------------------------------------------
# End-to-end graph wiring + report citation enforcement
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_w3_graph_runs_claim_verification_and_enforces_report_separation() -> None:
    llm = _SeqOllama(
        [
            {
                "title": "PG 16 Indexing",
                "normalized_question": "What does PostgreSQL 16 GIN support?",
                "objective": "Verify GIN indexing facts.",
                "key_concepts": ["GIN", "PostgreSQL 16"],
                "subquestions": ["Does GIN support JSONB?"],
            },
            {
                "methodology": "Source check.",
                "planned_queries": ["PostgreSQL 16 GIN JSONB"],
                "quality_criteria": ["Official docs"],
            },
            {
                "findings": [
                    {
                        "subquestion": "Does GIN support JSONB?",
                        "claim": "PostgreSQL 16 GIN indexes support JSONB containment queries.",
                        "evidence_excerpt": "GIN indexes support JSONB containment queries.",
                        "source_url": "https://www.postgresql.org/docs/16/gin.html",
                        "claim_type": "fact",
                        "confidence": 0.99,
                    },
                    {
                        "subquestion": "Does GIN support JSONB?",
                        "claim": "PostgreSQL 16 reduces storage by 99% automatically.",
                        "evidence_excerpt": "PostgreSQL 16 reduces storage by 99% automatically.",
                        "source_url": "https://www.postgresql.org/docs/16/gin.html",
                        "claim_type": "fact",
                        "confidence": 0.95,
                    },
                ],
                "source_summaries": {"https://www.postgresql.org/docs/16/gin.html": "Official docs."},
            },
            # LLM tries to claim HIGH (0.99) — deterministic calibration MUST override it!
            {
                "contradictions": [],
                "gaps": [],
                "limitations": [],
                "follow_up_queries": [],
                "confidence_level": "high",
                "confidence_score": 0.99,
                "needs_more_research": False,
            },
            {
                "executive_summary": "GIN supports JSONB containment queries.",
                "synthesis_notes": "Unsupported storage claim excluded.",
                "key_takeaways": ["GIN supports JSONB."],
            },
        ]
    )
    search = _DummySearch(
        [
            SearchResultItem(
                title="PG 16 GIN Docs",
                url="https://www.postgresql.org/docs/16/gin.html",
                snippet="PostgreSQL 16 GIN indexes support JSONB containment queries.",
                provider="mock",
            )
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=search, resolve_dns_for_fetch=False)  # type: ignore[arg-type]
    with patch(
        "app.agents.graph.fetch_and_extract_source_metadata",
        new=AsyncMock(
            return_value=SourceMetadata(
                extracted_text="PostgreSQL 16 GIN indexes support JSONB containment queries.",
                final_url="https://www.postgresql.org/docs/16/gin.html",
                canonical_url="https://www.postgresql.org/docs/16/gin.html",
                http_status=200,
                content_type="text/html",
                published_date="2025-09-14",
            )
        ),
    ):
        result = await build_research_graph(deps).ainvoke(
            {
                "task_id": "t-w3",
                "thread_id": "th-w3",
                "model_name": "qwen2.5:7b-instruct",
                "search_provider_name": "mock",
                "research_depth": "quick",
                "max_iterations": 1,
                "max_subquestions": 2,
                "max_searches": 2,
                "max_sources": 4,
                "raw_question": "What does PostgreSQL 16 GIN support?",
            }
        )

    assert result["status"] == "completed"
    stages = result["stage_history"]
    assert stages.index("evidence_extraction") < stages.index("claim_verification") < stages.index("evidence_evaluation")
    # LLM tried 0.99 high, deterministic calibration MUST cap due to single source + unsupported claim
    assert result["confidence_score"] < 0.75
    assert result["confidence_level"] != "high"
    assert "Confidence Calibration Breakdown" in result["report_markdown"]
    assert "Unverified / Unsupported Claims" in result["report_markdown"]
    assert result["report_json"]["schema_version"] == "1.1"
    assert len(result["verification_results"]) == 2


@pytest.mark.asyncio
async def test_w3_evaluation_synthesis_and_report_nodes_handle_empty_findings() -> None:
    deps = ResearchGraphDeps(ollama=_SeqOllama([]), search_provider=_DummySearch())  # type: ignore[arg-type]
    ev_node = make_evidence_evaluation_node(deps)
    ver_node = make_claim_verification_node(deps)
    syn_node = make_synthesis_node(deps)
    rep_node = make_report_generation_node(deps)

    v_out = await ver_node({"findings": [], "evidence_items": []})
    assert v_out["verification_results"] == []

    e_out = await ev_node({"findings": [], "sources": [], "subquestions": ["SQ1"]})
    assert e_out["confidence_level"] == "insufficient"

    s_out = await syn_node({"findings": []})
    assert "No verified external evidence" in s_out["executive_summary"]

    r_out = await rep_node(
        {
            "task_id": "t-e",
            "title": "Empty",
            "raw_question": "Empty question?",
            "normalized_question": "Empty question?",
            "executive_summary": s_out["executive_summary"],
            "confidence_level": e_out["confidence_level"],
            "confidence_score": e_out["confidence_score"],
            "confidence_breakdown": e_out["confidence_breakdown"],
        }
    )
    assert "No verified findings" in r_out["report_markdown"]

    md_text, html_text, r_json = build_structured_report(
        task_id="t-sep",
        title="Separation Check",
        question="Q?",
        objective="O",
        methodology="M",
        subquestions=[],
        executive_summary="ES",
        synthesis_notes="",
        findings=[
            {"claim": "Verified claim", "verification_status": "supported", "source_url": "https://a.example/1", "confidence": 0.8},
            {"claim": "Unsupported claim", "verification_status": "unsupported", "source_url": "https://a.example/1", "confidence": 0.2},
        ],
        sources=[],
        contradictions=[],
        gaps=[],
        limitations=[],
        confidence_level="low",
        confidence_score=0.4,
        model_name="m",
        search_provider="mock",
        iterations=1,
    )
    table_part, _, unverified_part = md_text.partition("Unverified / Unsupported Claims")
    assert "Verified claim" in table_part
    assert "Unsupported claim" not in table_part
    assert "Unsupported claim" in unverified_part
    assert "Separation Check" in html_text
    assert r_json["confidence"]["level"] == "low"
