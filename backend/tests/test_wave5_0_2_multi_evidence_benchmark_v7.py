"""Wave 5.0.2 Benchmark V7 — Multi-Evidence Semantic Reasoning, Cross-Source Aggregation, Exact Accounting & Readiness.

76 numbered scenarios across explicit execution levels:
- `unit`: multi-evidence pair resolution/ordering, cross-source aggregation rules, readiness
- `component`: `claim_verification_node` exact accounting beyond storage limit, fairness, cancellation
- `langgraph_integration`: full compiled `build_research_graph()` executing real `SemanticReasoningEngine`
  across multiple supporting & contradicting sources.
Only external boundaries (Ollama HTTP transport & search/fetch) are stubbed — NEVER `SemanticReasoningEngine`.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from app.agents.graph import build_research_graph
from app.agents.nodes.claim_verification import (
    _MAX_STORED_ASSESSMENTS,
    _resolve_linked_evidence_pairs,
    _resolve_semantic_readiness,
    make_claim_verification_node,
)
from app.agents.nodes.common import ResearchGraphDeps
from app.agents.semantic_reasoning import (
    aggregate_claim_assessments,
)
from app.agents.tools.web_extractor import SourceMetadata
from app.integrations.search.providers import SearchResultItem


class _MultiBoundaryOllama:
    """Fake Ollama HTTP transport returning per-excerpt semantic assessments."""

    def __init__(
        self,
        *,
        behavior: str = "auto",
        cancel_on_call: int | None = None,
    ) -> None:
        self._behavior = behavior
        self._cancel_on_call = cancel_on_call
        self.semantic_calls = 0

    async def chat(self, model: str, messages: list[dict[str, str]], **kwargs: Any) -> Any:
        p = messages[-1]["content"]
        if "UNTRUSTED_EVIDENCE_EXCERPT_" in p:
            self.semantic_calls += 1
            if self._cancel_on_call is not None and self.semantic_calls == self._cancel_on_call:
                raise asyncio.CancelledError("Cancelled mid-assessment")
            if self._behavior == "unavailable":
                raise ConnectionError("Connection refused")
            if self._behavior == "timeout":
                raise TimeoutError("Ollama request timed out")
            if self._behavior == "invalid":
                return SimpleNamespace(model=model, content="{bad json")
            if self._behavior == "mixed":
                if self.semantic_calls % 2 == 0:
                    raise TimeoutError("timed out")
                return SimpleNamespace(
                    model=model,
                    content=json.dumps(
                        {
                            "relationship": "supported",
                            "supporting_span": "supports",
                            "contradicting_span": "",
                            "explanation": "Supported excerpt.",
                            "scope_compatible": True,
                            "temporal_compatible": True,
                            "quantitative_compatible": True,
                            "causal_compatible": True,
                            "confidence_band": "high",
                            "insufficient_context": False,
                        }
                    ),
                )
            # Auto behavior based on marker inside excerpt
            if "CONTRADICTS_CLAIM" in p:
                return SimpleNamespace(
                    model=model,
                    content=json.dumps(
                        {
                            "relationship": "contradicted",
                            "supporting_span": "",
                            "contradicting_span": "CONTRADICTS_CLAIM",
                            "explanation": "Source explicitly contradicts claim.",
                            "scope_compatible": True,
                            "temporal_compatible": True,
                            "quantitative_compatible": True,
                            "causal_compatible": True,
                            "confidence_band": "high",
                            "insufficient_context": False,
                        }
                    ),
                )
            if "PARTIAL_CLAIM" in p:
                return SimpleNamespace(
                    model=model,
                    content=json.dumps(
                        {
                            "relationship": "partially_supported",
                            "supporting_span": "PARTIAL_CLAIM",
                            "contradicting_span": "",
                            "explanation": "Partial support.",
                            "scope_compatible": True,
                            "temporal_compatible": True,
                            "quantitative_compatible": True,
                            "causal_compatible": True,
                            "confidence_band": "medium",
                            "insufficient_context": False,
                        }
                    ),
                )
            ev_part = p.split("UNTRUSTED_EVIDENCE_EXCERPT_", 1)[-1]
            if "PostgreSQL 16 uses WAL." in ev_part:
                span = "PostgreSQL 16 uses WAL."
            elif "supports" in ev_part.split("Return JSON", 1)[0]:
                span = "supports"
            else:
                span = ""
            return SimpleNamespace(
                model=model,
                content=json.dumps(
                    {
                        "relationship": "supported",
                        "supporting_span": span,
                        "contradicting_span": "",
                        "explanation": "Direct support.",
                        "scope_compatible": True,
                        "temporal_compatible": True,
                        "quantitative_compatible": True,
                        "causal_compatible": True,
                        "confidence_band": "high",
                        "insufficient_context": False,
                    }
                ),
            )

        if "decompose it" in p:
            data: dict[str, Any] = {
                "title": "Wave 5.0.2 Test",
                "normalized_question": "Does PostgreSQL 16 use WAL?",
                "objective": "Verify WAL across sources.",
                "key_concepts": ["PostgreSQL", "WAL"],
                "subquestions": ["Does PostgreSQL 16 use WAL?"],
            }
        elif "web research plan" in p:
            data = {"methodology": "Multi-source", "planned_queries": ["PostgreSQL 16 WAL"], "quality_criteria": []}
        elif "Extract concrete, verifiable findings" in p:
            if "a.example" in p:
                data = {
                    "findings": [
                        {
                            "subquestion": "Q",
                            "claim": "PostgreSQL 16 uses WAL.",
                            "evidence_excerpt": "PostgreSQL 16 uses WAL.",
                            "source_url": "https://a.example/1",
                            "claim_type": "fact",
                            "confidence": 0.9,
                        }
                    ],
                    "source_summaries": {},
                }
            else:
                data = {
                    "findings": [
                        {
                            "subquestion": "Q",
                            "claim": "PostgreSQL 16 uses WAL.",
                            "evidence_excerpt": "PostgreSQL 16 uses WAL.",
                            "source_url": "https://b.example/2",
                            "claim_type": "fact",
                            "confidence": 0.9,
                        }
                    ],
                    "source_summaries": {},
                }
        elif "Critically evaluate" in p:
            data = {
                "contradictions": [],
                "gaps": [],
                "limitations": [],
                "follow_up_queries": [],
                "confidence_level": "high",
                "confidence_score": 0.85,
                "needs_more_research": False,
            }
        else:
            data = {"executive_summary": "PostgreSQL 16 uses WAL.", "synthesis_notes": "", "key_takeaways": []}
        return SimpleNamespace(model=model, content=json.dumps(data))


class _GraphSearch:
    def __init__(self, results: list[SearchResultItem]) -> None:
        self._results = results
        self.name = "duckduckgo"
        self.last_provider_used = ""
        self.last_attempts: list[dict[str, str]] = []

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.last_provider_used = self.name if self._results else ""
        self.last_attempts = [{"provider": self.name, "outcome": "ok" if self._results else "empty"}]
        return list(self._results[:max_results])


def _ev(eid: str, sid: str = "s1", text: str = "supports", verified: bool = True, url: str = "") -> dict[str, Any]:
    return {
        "evidence_id": eid,
        "source_id": sid,
        "source_url": url or f"https://{sid}.example/{eid}",
        "canonical_url": url or f"https://{sid}.example/{eid}",
        "exact_excerpt": text,
        "excerpt_verified": verified,
    }


def _node_deps(ollama: Any = None, *, enabled: bool = True, max_pairs: int = 12) -> ResearchGraphDeps:
    return ResearchGraphDeps(
        ollama=ollama,
        search_provider=_GraphSearch([]),  # type: ignore[arg-type]
        resolve_dns_for_fetch=False,
        semantic_reasoning_enabled=enabled,
        semantic_reasoning_max_pairs=max_pairs,
    )


# ---------------------------------------------------------------------------
# V7-01..V7-12: Multi-Evidence Resolution & Deterministic Ordering (`unit`)
# ---------------------------------------------------------------------------


def test_v7_resolution_ordering_dedup_missing_01_to_12() -> None:
    evs = [
        _ev("e_sup1", "s1"),
        _ev("e_sup2", "s2"),
        _ev("e_con1", "s3"),
        _ev("e_link1", "s4"),
        _ev("e_url1", "s5", url="https://cited.example/p"),
    ]
    det = SimpleNamespace(
        contradicting_evidence_ids=["e_con1", "e_missing", "e_con1"],  # 01,02,03: dup + missing rejected
        supporting_evidence_ids=["e_sup1", "e_sup2", "e_con1"],  # 04,05: already seen e_con1 skipped
    )
    finding = {"evidence_ids": ["e_link1", "e_sup1", "e_ghost"], "source_url": "https://cited.example/p"}  # 06,07
    pairs = _resolve_linked_evidence_pairs(finding, det, evs)
    ids = [p[0]["evidence_id"] for p in pairs]
    roles = [p[1] for p in pairs]
    # 08: contradicting first, then supporting, then linked; 09: URL fallback NOT used when explicit IDs exist
    assert ids == ["e_con1", "e_sup1", "e_sup2", "e_link1"]
    assert roles == ["contradicting", "supporting", "supporting", "linked"]

    # 10: URL fallback used ONLY when zero explicit IDs resolved
    det_empty = SimpleNamespace(contradicting_evidence_ids=[], supporting_evidence_ids=[])
    p_url = _resolve_linked_evidence_pairs({"evidence_ids": [], "source_url": "https://cited.example/p"}, det_empty, evs)
    assert [p[0]["evidence_id"] for p in p_url] == ["e_url1"]
    assert p_url[0][1] == "url_matched"

    # 11: duplicate evidence_id inside evidence_items deduplicated deterministically
    p_dup = _resolve_linked_evidence_pairs(
        {"evidence_ids": ["e_sup1"], "source_url": ""},
        det_empty,
        [_ev("e_sup1", "first"), _ev("e_sup1", "second")],
    )
    assert len(p_dup) == 1
    assert p_dup[0][0]["source_id"] == "first"

    # 12: mismatched/unknown IDs with no URL yield empty list
    p_none = _resolve_linked_evidence_pairs({"evidence_ids": ["e_nonexistent"], "source_url": ""}, det_empty, evs)
    assert p_none == []


# ---------------------------------------------------------------------------
# V7-13..V7-26: Cross-Source Claim Aggregation Matrix (`unit`)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case_id", "pairs", "total", "unv_skips", "bud_skips", "exp_status", "exp_reason", "exp_complete"),
    [
        ("13_all_support_one", [{"evidence_id": "e1", "relationship": "supported", "assessment_source": "hybrid_llm_validated"}], 1, 0, 0, "supported", "all_eligible_sources_support", True),
        ("14_all_support_multi", [{"evidence_id": "e1", "relationship": "supported", "assessment_source": "hybrid_llm_validated"}, {"evidence_id": "e2", "relationship": "supported", "assessment_source": "hybrid_llm_validated"}], 2, 0, 0, "supported", "all_eligible_sources_support", True),
        ("15_all_contradict_multi", [{"evidence_id": "e1", "relationship": "contradicted", "assessment_source": "hybrid_llm_validated"}, {"evidence_id": "e2", "relationship": "contradicted", "assessment_source": "hybrid_llm_validated"}], 2, 0, 0, "contradicted", "all_eligible_sources_contradict", True),
        ("16_contested_sup_con", [{"evidence_id": "e1", "relationship": "supported", "assessment_source": "hybrid_llm_validated"}, {"evidence_id": "e2", "relationship": "contradicted", "assessment_source": "hybrid_llm_validated"}], 2, 0, 0, "contested", "supporting_and_contradicting_evidence_coexist", True),
        ("17_contested_part_con", [{"evidence_id": "e1", "relationship": "partially_supported", "assessment_source": "hybrid_llm_validated"}, {"evidence_id": "e2", "relationship": "contradicted", "assessment_source": "hybrid_llm_validated"}], 2, 0, 0, "contested", "supporting_and_contradicting_evidence_coexist", True),
        ("18_partial_multi", [{"evidence_id": "e1", "relationship": "partially_supported", "assessment_source": "hybrid_llm_validated"}, {"evidence_id": "e2", "relationship": "partially_supported", "assessment_source": "hybrid_llm_validated"}], 2, 0, 0, "partially_supported", "partial_support_across_sources", True),
        ("19_sup_plus_unverifiable", [{"evidence_id": "e1", "relationship": "supported", "assessment_source": "hybrid_llm_validated"}, {"evidence_id": "e2", "relationship": "unverifiable", "assessment_source": "hybrid_llm_validated"}], 2, 0, 0, "partially_supported", "supported_with_unverifiable_or_scope_diff_sources", True),
        ("20_irrelevant_only", [{"evidence_id": "e1", "relationship": "irrelevant", "assessment_source": "hybrid_llm_validated"}], 1, 0, 0, "unverifiable", "evidence_unverifiable_or_irrelevant", True),
        ("21_scope_diff_only", [{"evidence_id": "e1", "relationship": "scope_mismatch", "assessment_source": "hybrid_llm_validated"}], 1, 0, 0, "scope_or_temporal_difference", "sources_differ_by_scope_or_time", True),
        ("22_temporal_diff_only", [{"evidence_id": "e1", "relationship": "temporal_mismatch", "assessment_source": "hybrid_llm_validated"}], 1, 0, 0, "scope_or_temporal_difference", "sources_differ_by_scope_or_time", True),
        ("23_sup_budget_exhausted", [{"evidence_id": "e1", "relationship": "supported", "assessment_source": "hybrid_llm_validated"}], 2, 0, 1, "partially_supported", "supported_so_far_budget_exhausted", False),
        ("24_sup_with_fallback", [{"evidence_id": "e1", "relationship": "supported", "assessment_source": "deterministic_fallback"}], 1, 0, 0, "partially_supported", "supported_with_model_fallbacks", True),
        ("25_zero_budget_exhausted", [], 2, 0, 2, "unverifiable", "incomplete_due_to_budget_limit", False),
        ("26_zero_no_verified", [], 1, 1, 0, "insufficient_evidence", "no_eligible_verified_evidence", False),
    ],
)
def test_v7_aggregation_matrix_13_to_26(
    case_id: str,
    pairs: list[dict[str, Any]],
    total: int,
    unv_skips: int,
    bud_skips: int,
    exp_status: str,
    exp_reason: str,
    exp_complete: bool,
) -> None:
    agg = aggregate_claim_assessments(
        claim_id=case_id,
        claim_text="Claim text",
        pair_assessments=pairs,
        total_linked_pairs=total,
        skipped_unverified_count=unv_skips,
        skipped_budget_count=bud_skips,
        unresolved_conflict_ids=["cg-1"] if exp_status == "contested" else [],
    )
    assert agg["aggregated_status"] == exp_status
    assert agg["aggregation_reason"] == exp_reason
    assert agg["coverage_complete"] is exp_complete
    assert agg["budget_exhausted"] is (bud_skips > 0)
    assert agg["evaluated_pairs_count"] == len(pairs)


# ---------------------------------------------------------------------------
# V7-27..V7-38: Multi-Evidence Node Execution & Contested Claims (`component`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_v7_multi_evidence_contested_preserved_27_to_30() -> None:
    # 27: one claim with 1 supporting + 1 contradicting + 1 partial -> ALL 3 evaluated
    evs = [
        _ev("e1", "s1", "supports"),
        _ev("e2", "s2", "CONTRADICTS_CLAIM"),
        _ev("e3", "s3", "PARTIAL_CLAIM"),
    ]
    finding = {
        "finding_id": "f1",
        "claim": "PostgreSQL 16 uses WAL.",
        "evidence_ids": ["e1", "e2", "e3"],
        "source_url": "https://s1.example/e1",
    }
    ollama = _MultiBoundaryOllama()
    res = await make_claim_verification_node(_node_deps(ollama))(
        {"findings": [finding], "evidence_items": evs, "model_name": "m"}  # type: ignore[typeddict-item]
    )
    sem = res["semantic_reasoning_summary"]
    # 28: all 3 pairs assessed via real engine
    assert sem["eligible_pairs"] == 3
    assert sem["pairs_assessed"] == 3
    assert sem["llm_assessed_count"] == 3
    assert ollama.semantic_calls == 3
    # 29: claim aggregation preserves contested status and both evidence IDs
    agg = sem["claim_aggregations"][0]
    assert agg["aggregated_status"] == "contested"
    assert agg["supported_pair_count"] == 1
    assert agg["contradicted_pair_count"] == 1
    assert agg["partially_supported_pair_count"] == 1
    assert "e2" in agg["contradicting_evidence_ids"]
    assert "e1" in agg["supporting_evidence_ids"]
    # 30: finding marked contradicts_other and conservatively stays unsupported (det hard constraint)
    assert res["findings"][0]["contradicts_other"] is True
    assert res["findings"][0]["verification_status"] == "unsupported"


@pytest.mark.asyncio
async def test_v7_mixed_verified_and_unverified_31_to_32() -> None:
    evs = [
        _ev("e1", "s1", "supports", verified=True),
        _ev("e2", "s2", "CONTRADICTS_CLAIM", verified=False),
    ]
    finding = {"finding_id": "f1", "claim": "Claim", "evidence_ids": ["e1", "e2"], "source_url": ""}
    ollama = _MultiBoundaryOllama()
    res = await make_claim_verification_node(_node_deps(ollama))(
        {"findings": [finding], "evidence_items": evs, "model_name": "m"}  # type: ignore[typeddict-item]
    )
    sem = res["semantic_reasoning_summary"]
    assert sem["unverified_excerpt_skips"] == 1
    assert sem["eligible_pairs"] == 1
    assert sem["pairs_assessed"] == 1
    assert sem["claim_aggregations"][0]["coverage_complete"] is False


@pytest.mark.asyncio
async def test_v7_fairness_round_robin_budget_33_to_36() -> None:
    # 2 findings each with 2 evidence items, global budget=2 -> EACH finding gets 1 pair!
    evs = [
        _ev("e1", "s1", "alpha evidence one"),
        _ev("e2", "s2", "alpha evidence two"),
        _ev("e3", "s3", "beta evidence three"),
        _ev("e4", "s4", "beta evidence four"),
    ]
    findings = [
        {"finding_id": "f1", "claim": "Topic X", "evidence_ids": ["e1", "e2"], "source_url": ""},
        {"finding_id": "f2", "claim": "Topic Y", "evidence_ids": ["e3", "e4"], "source_url": ""},
    ]
    ollama = _MultiBoundaryOllama()
    res = await make_claim_verification_node(_node_deps(ollama, max_pairs=2))(
        {"findings": findings, "evidence_items": evs, "model_name": "m"}  # type: ignore[typeddict-item]
    )
    sem = res["semantic_reasoning_summary"]
    assert sem["eligible_pairs"] == 4
    assert sem["pairs_assessed"] == 2
    assert sem["budget_skipped_pairs"] == 2
    assert sem["status"] == "partially_completed"
    assert set(sem["incomplete_claims"]) == {"f1", "f2"}
    assert [a["claim_id"] for a in sem["assessments"]] == ["f1", "f2"]


@pytest.mark.asyncio
async def test_v7_exact_accounting_beyond_storage_limit_37_to_42() -> None:
    # 55 unique eligible pairs (> _MAX_STORED_ASSESSMENTS=50)
    total_pairs = 55
    assert total_pairs > _MAX_STORED_ASSESSMENTS
    evs = [_ev(f"e{i}", f"s{i}", f"supports item {i}") for i in range(total_pairs)]
    findings = [
        {"finding_id": f"f{i}", "claim": f"Claim {i}", "evidence_ids": [f"e{i}"], "source_url": ""}
        for i in range(total_pairs)
    ]
    ollama = _MultiBoundaryOllama()
    res = await make_claim_verification_node(_node_deps(ollama, max_pairs=60))(
        {"findings": findings, "evidence_items": evs, "model_name": "m"}  # type: ignore[typeddict-item]
    )
    sem = res["semantic_reasoning_summary"]
    assert sem["eligible_pairs"] == total_pairs
    assert sem["pairs_assessed"] == total_pairs
    assert sem["llm_attempted_count"] == total_pairs
    assert sem["llm_assessed_count"] == total_pairs
    assert sem["assessments_total_count"] == total_pairs
    assert sem["assessments_stored_count"] == _MAX_STORED_ASSESSMENTS
    assert sem["assessments_omitted_count"] == total_pairs - _MAX_STORED_ASSESSMENTS
    assert len(sem["assessments"]) == _MAX_STORED_ASSESSMENTS
    assert sem["status"] == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", [1, 12, 40, 50])
async def test_v7_configured_budgets_43_to_46(budget: int) -> None:
    total = 52
    evs = [_ev(f"e{i}", f"s{i}", f"supports val {i}") for i in range(total)]
    findings = [{"finding_id": f"f{i}", "claim": f"Claim {i}", "evidence_ids": [f"e{i}"], "source_url": ""} for i in range(total)]
    ollama = _MultiBoundaryOllama()
    res = await make_claim_verification_node(_node_deps(ollama, max_pairs=budget))(
        {"findings": findings, "evidence_items": evs, "model_name": "m"}  # type: ignore[typeddict-item]
    )
    sem = res["semantic_reasoning_summary"]
    assert sem["pairs_assessed"] == budget
    assert sem["budget_skipped_pairs"] == total - budget
    assert sem["max_pairs_budget"] == budget


# ---------------------------------------------------------------------------
# V7-47..V7-56: Model Readiness & Failure Semantics (`unit` / `component`)
# ---------------------------------------------------------------------------


def test_v7_readiness_helper_47_to_50() -> None:
    # 47: disabled
    assert _resolve_semantic_readiness(_node_deps(enabled=False), "m")[:2] == (False, "disabled")
    # 48: missing model name
    assert _resolve_semantic_readiness(_node_deps(_MultiBoundaryOllama(), enabled=True), "")[:2] == (True, "missing_model_name")
    # 49: missing client
    assert _resolve_semantic_readiness(_node_deps(None, enabled=True), "m")[:2] == (True, "missing_client")
    # 50: ready
    en, rdy, eng = _resolve_semantic_readiness(_node_deps(_MultiBoundaryOllama(), enabled=True), "m")
    assert (en, rdy) == (True, "ready")
    assert eng is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "ollama", "enabled", "model_name", "exp_status", "exp_readiness", "exp_calls"),
    [
        ("51_disabled", _MultiBoundaryOllama(), False, "m", "disabled", "disabled", 0),
        ("52_missing_model", _MultiBoundaryOllama(), True, "", "unavailable", "missing_model_name", 0),
        ("53_missing_client", None, True, "m", "unavailable", "missing_client", 0),
        ("54_unavailable_ollama", _MultiBoundaryOllama(behavior="unavailable"), True, "m", "unavailable", "ready", 2),
        ("55_timeout_all", _MultiBoundaryOllama(behavior="timeout"), True, "m", "failed", "ready", 2),
        ("56_mixed_success_fail", _MultiBoundaryOllama(behavior="mixed"), True, "m", "completed_with_fallbacks", "ready", 2),
    ],
)
async def test_v7_readiness_and_statuses_51_to_56(
    case_id: str,
    ollama: Any,
    enabled: bool,
    model_name: str,
    exp_status: str,
    exp_readiness: str,
    exp_calls: int,
) -> None:
    evs = [_ev("e1", "s1", "supports one"), _ev("e2", "s2", "supports two")]
    finding = {"finding_id": "f1", "claim": "Claim", "evidence_ids": ["e1", "e2"], "source_url": ""}
    res = await make_claim_verification_node(_node_deps(ollama, enabled=enabled))(
        {"findings": [finding], "evidence_items": evs, "model_name": model_name}  # type: ignore[typeddict-item]
    )
    sem = res["semantic_reasoning_summary"]
    assert sem["status"] == exp_status
    assert sem["readiness"] == exp_readiness
    if ollama is not None:
        assert ollama.semantic_calls == exp_calls


@pytest.mark.asyncio
async def test_v7_missing_model_with_empty_findings_is_unavailable_not_needed_57() -> None:
    res = await make_claim_verification_node(_node_deps(_MultiBoundaryOllama(), enabled=True))(
        {"findings": [], "evidence_items": [], "model_name": ""}  # type: ignore[typeddict-item]
    )
    assert res["semantic_reasoning_summary"]["status"] == "unavailable"
    assert res["semantic_reasoning_summary"]["readiness"] == "missing_model_name"


# ---------------------------------------------------------------------------
# V7-58..V7-61: Cancellation Propagation (`component`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_v7_cancellation_during_multi_pair_58_to_61() -> None:
    evs = [_ev("e1", "s1", "supports a"), _ev("e2", "s2", "supports b")]
    finding = {"finding_id": "f1", "claim": "Claim", "evidence_ids": ["e1", "e2"], "source_url": ""}

    # 58: cancel on first LLM call
    with pytest.raises(asyncio.CancelledError):
        await make_claim_verification_node(_node_deps(_MultiBoundaryOllama(cancel_on_call=1)))(
            {"findings": [finding], "evidence_items": evs, "model_name": "m"}  # type: ignore[typeddict-item]
        )
    # 59: cancel on second LLM call (after partial result collected)
    with pytest.raises(asyncio.CancelledError):
        await make_claim_verification_node(_node_deps(_MultiBoundaryOllama(cancel_on_call=2)))(
            {"findings": [finding], "evidence_items": evs, "model_name": "m"}  # type: ignore[typeddict-item]
        )
    # 60: pre-cancelled state aborts cleanly with zero LLM calls
    o3 = _MultiBoundaryOllama()
    out = await make_claim_verification_node(_node_deps(o3))(
        {"cancelled": True, "findings": [finding], "evidence_items": evs, "model_name": "m"}  # type: ignore[typeddict-item]
    )
    assert out["cancelled"] is True
    assert o3.semantic_calls == 0


# ---------------------------------------------------------------------------
# V7-62..V7-76: Full Compiled LangGraph Integration (`langgraph_integration`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_v7_full_graph_multi_source_support_and_metadata_62_to_68() -> None:
    async def _fetch(url: str, **kwargs: Any) -> SourceMetadata:
        return SourceMetadata(
            extracted_text="PostgreSQL 16 uses WAL.",
            final_url=url,
            canonical_url=url,
            http_status=200,
            content_type="text/html",
        )

    ollama = _MultiBoundaryOllama()
    deps = ResearchGraphDeps(
        ollama=ollama,  # type: ignore[arg-type]
        search_provider=_GraphSearch(
            [
                SearchResultItem(title="A", url="https://a.example/1", snippet="s", provider="duckduckgo"),
                SearchResultItem(title="B", url="https://b.example/2", snippet="s", provider="duckduckgo"),
            ]
        ),  # type: ignore[arg-type]
        resolve_dns_for_fetch=False,
        semantic_reasoning_enabled=True,
        semantic_reasoning_max_pairs=12,
    )
    with patch("app.agents.graph.fetch_and_extract_source_metadata", side_effect=_fetch):
        out = await build_research_graph(deps).ainvoke(
            {
                "task_id": "v7-62",
                "raw_question": "Does PostgreSQL 16 use WAL?",
                "model_name": "m",
                "max_iterations": 1,
                "max_searches": 2,
                "max_sources": 4,
            }
        )

    sem = out["report_json"]["semantic_reasoning_summary"]
    assert sem["status"] == "completed"
    assert sem["readiness"] == "ready"
    assert sem["llm_assessed_count"] >= 1
    assert sem["assessments_total_count"] == sem["pairs_assessed"]
    assert sem["assessments_stored_count"] == len(sem["assessments"])
    assert sem["assessments_omitted_count"] == 0
    assert len(sem["claim_aggregations"]) >= 1
    assert sem["claim_aggregations"][0]["aggregated_status"] == "supported"
    assert ollama.semantic_calls == sem["llm_attempted_count"]


@pytest.mark.asyncio
async def test_v7_full_graph_missing_model_honest_unavailable_69_to_76() -> None:
    # Check readiness with empty model_name directly in compiled graph intake/claim path
    # (using node-level invocation for empty model_name because intake/other nodes need model_name)
    res_node = await make_claim_verification_node(_node_deps(_MultiBoundaryOllama(), enabled=True))(
        {
            "findings": [{"finding_id": "f1", "claim": "PostgreSQL 16 uses WAL.", "evidence_ids": ["e1"], "source_url": ""}],
            "evidence_items": [_ev("e1", "s1", "PostgreSQL 16 uses WAL.")],
            "model_name": "",
        }  # type: ignore[typeddict-item]
    )
    sem_m = res_node["semantic_reasoning_summary"]
    assert sem_m["status"] == "unavailable"
    assert sem_m["readiness"] == "missing_model_name"
    assert sem_m["llm_assessed_count"] == 0
    assert sem_m["eligible_pairs"] == 1
    assert sem_m["pairs_assessed"] == 0
    assert sem_m["pairs_skipped"] == 1

    # Also verify full graph with unavailable semantic model preserves honest report metadata
    async def _fetch(url: str, **kwargs: Any) -> SourceMetadata:
        return SourceMetadata(
            extracted_text="PostgreSQL 16 uses WAL.",
            final_url=url,
            canonical_url=url,
            http_status=200,
            content_type="text/html",
        )

    deps_u = ResearchGraphDeps(
        ollama=_MultiBoundaryOllama(behavior="unavailable"),  # type: ignore[arg-type]
        search_provider=_GraphSearch([SearchResultItem(title="A", url="https://a.example/1", snippet="s", provider="duckduckgo")]),  # type: ignore[arg-type]
        resolve_dns_for_fetch=False,
        semantic_reasoning_enabled=True,
    )
    with patch("app.agents.graph.fetch_and_extract_source_metadata", side_effect=_fetch):
        out_u = await build_research_graph(deps_u).ainvoke(
            {
                "task_id": "v7-76",
                "raw_question": "Does PostgreSQL 16 use WAL?",
                "model_name": "m",
                "max_iterations": 1,
                "max_searches": 2,
                "max_sources": 4,
            }
        )
    assert out_u["report_json"]["semantic_reasoning_summary"]["status"] == "unavailable"
    assert out_u["report_json"]["semantic_reasoning_summary"]["connection_failures"] >= 1
    assert out_u["report_json"]["semantic_reasoning_summary"]["llm_assessed_count"] == 0
