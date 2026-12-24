"""Wave 4.6 regression tests:
- F59-02: Explicit deterministic stop_reason, research_outcome, and honest completion messages
- F59-06: Per-stage truncation transparency and idempotent omitted counts across resume
- F59-10: Strict report classification separating established, contradicted, and unverified findings
- Backward compatibility with legacy reports and checkpoints
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from app.agents.nodes.common import (
    STOP_REASON_MESSAGES,
    ResearchGraphDeps,
    resolve_stop_reason_and_outcome,
)
from app.agents.nodes.evidence_evaluation import make_evidence_evaluation_node
from app.agents.nodes.evidence_extraction import make_evidence_extraction_node
from app.agents.nodes.gap_analysis import make_gap_analysis_node
from app.agents.nodes.report_generation import make_completion_node, make_report_generation_node
from app.agents.nodes.synthesis import make_synthesis_node
from app.services.report_service import build_structured_report


class _StubSearchProvider:
    def __init__(self, *, configured: bool = True, name: str = "duckduckgo") -> None:
        self._configured = configured
        self.name = name

    def is_configured(self) -> bool:
        return self._configured

    async def search(self, query: str, *, max_results: int = 6) -> list[Any]:
        return []


class _StubOllama:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload
        self.prompts: list[str] = []

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = True,
    ) -> Any:
        self.prompts.append(messages[-1]["content"])
        return SimpleNamespace(model=model, content=json.dumps(self._payload))


def _make_deps(
    *,
    provider: Any | None = None,
    ollama: Any | None = None,
    events: list[dict[str, Any]] | None = None,
) -> ResearchGraphDeps:
    async def on_event(stage: str, level: str, message: str, progress: int, payload: dict[str, Any]) -> None:
        if events is not None:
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
        ollama=ollama or MagicMock(),
        search_provider=provider or _StubSearchProvider(),
        resolve_dns_for_fetch=False,
        emit_event=on_event,
    )


# ---------------------------------------------------------------------------
# F59-02: Stop reason semantics, precedence, and completion messages
# ---------------------------------------------------------------------------


def test_resolve_stop_reason_covers_all_reasons_and_precedence() -> None:
    # 1. Cancelled wins over everything
    r, o, _ = resolve_stop_reason_and_outcome(
        cancelled=True,
        provider_configured=False,
        has_search_errors=True,
        needs_more_research=True,
        iteration=5,
        max_iterations=2,
    )
    assert (r, o) == ("cancelled", "cancelled")

    # 2. Unconfigured provider with no findings
    r, o, _ = resolve_stop_reason_and_outcome(provider_configured=False, findings_count=0)
    assert (r, o) == ("provider_unconfigured", "failed")

    # 3. Search errors with no findings
    r, o, _ = resolve_stop_reason_and_outcome(has_search_errors=True, findings_count=0)
    assert (r, o) == ("search_failed", "failed")

    # 4. Partial provider failure with recovered findings is NOT search_failed
    r, o, _ = resolve_stop_reason_and_outcome(
        has_search_errors=True,
        findings_count=2,
        supported_or_partial_count=2,
        confidence_level="medium",
        has_gaps=False,
    )
    assert (r, o) == ("sufficient_evidence", "sufficient")

    # 5. Simultaneous max_iterations and max_searches follows documented precedence
    r, o, _ = resolve_stop_reason_and_outcome(
        needs_more_research=True,
        iteration=2,
        max_iterations=2,
        searches_executed=12,
        max_searches=12,
        findings_count=1,
        supported_or_partial_count=1,
    )
    assert (r, o) == ("max_iterations_reached", "partial")

    # 6. Search cap alone
    r, o, _ = resolve_stop_reason_and_outcome(
        needs_more_research=True,
        iteration=1,
        max_iterations=3,
        searches_executed=12,
        max_searches=12,
        findings_count=1,
        supported_or_partial_count=0,
    )
    assert (r, o) == ("max_searches_reached", "insufficient")

    # 7. No unseen queries
    r, o, _ = resolve_stop_reason_and_outcome(
        needs_more_research=True,
        iteration=1,
        max_iterations=3,
        searches_executed=2,
        max_searches=12,
        has_new_queries=False,
        findings_count=1,
        supported_or_partial_count=1,
    )
    assert (r, o) == ("no_new_queries", "partial")

    # 8. Natural stop with low confidence or gaps is insufficient_evidence, never sufficient_evidence
    r, o, _ = resolve_stop_reason_and_outcome(
        needs_more_research=False,
        findings_count=2,
        supported_or_partial_count=2,
        confidence_level="low",
        has_gaps=False,
    )
    assert (r, o) == ("insufficient_evidence", "partial")

    r, o, _ = resolve_stop_reason_and_outcome(
        needs_more_research=False,
        findings_count=0,
        supported_or_partial_count=0,
        confidence_level="insufficient",
    )
    assert (r, o) == ("insufficient_evidence", "insufficient")


@pytest.mark.asyncio
async def test_gap_analysis_sets_stop_reason_and_never_overwrites_terminal_reason() -> None:
    events: list[dict[str, Any]] = []
    node = make_gap_analysis_node(_make_deps(events=events))

    # Max iterations reached
    out = await node(
        {
            "iteration": 2,
            "max_iterations": 2,
            "searches_executed": 2,
            "max_searches": 10,
            "needs_more_research": True,
            "pending_queries": ["new unseen query"],
            "executed_queries": ["old query"],
            "findings": [{"claim": "C1", "verification_status": "supported"}],
            "confidence_level": "medium",
            "gaps": ["missing detail"],
            "events": [],
            "stage_history": [],
        }
    )
    assert out["needs_more_research"] is False
    assert out["stop_reason"] == "max_iterations_reached"
    assert out["research_outcome"] == "partial"
    assert events[-1]["payload"]["stop_reason"] == "max_iterations_reached"

    # Existing terminal stop_reason is preserved
    out_keep = await node(
        {
            "iteration": 2,
            "max_iterations": 2,
            "needs_more_research": False,
            "stop_reason": "search_failed",
            "research_outcome": "failed",
            "completion_summary": STOP_REASON_MESSAGES["search_failed"],
            "findings": [],
            "events": [],
            "stage_history": [],
        }
    )
    assert out_keep["stop_reason"] == "search_failed"
    assert out_keep["research_outcome"] == "failed"


@pytest.mark.asyncio
async def test_completion_node_honest_messages_and_status_compatibility() -> None:
    events: list[dict[str, Any]] = []
    node = make_completion_node(_make_deps(events=events))

    # Insufficient evidence: workflow status stays "completed", outcome is "insufficient", warning event
    out_ins = await node(
        {
            "findings": [],
            "confidence_level": "insufficient",
            "needs_more_research": False,
            "events": [],
            "stage_history": [],
        }
    )
    assert out_ins["status"] == "completed"
    assert out_ins["stop_reason"] == "insufficient_evidence"
    assert out_ins["research_outcome"] == "insufficient"
    assert "successfully" not in out_ins["completion_summary"].lower()
    assert events[-1]["level"] == "warning"

    # Sufficient evidence: info event
    events2: list[dict[str, Any]] = []
    out_ok = await make_completion_node(_make_deps(events=events2))(
        {
            "findings": [{"claim": "Fact", "verification_status": "supported"}],
            "confidence_level": "high",
            "gaps": [],
            "needs_more_research": False,
            "events": [],
            "stage_history": [],
        }
    )
    assert out_ok["status"] == "completed"
    assert out_ok["stop_reason"] == "sufficient_evidence"
    assert out_ok["research_outcome"] == "sufficient"
    assert events2[-1]["level"] == "info"

    # Cancelled
    events3: list[dict[str, Any]] = []
    out_can = await make_completion_node(_make_deps(events=events3))(
        {"cancelled": True, "events": [], "stage_history": []}
    )
    assert out_can["status"] == "cancelled"
    assert out_can["stop_reason"] == "cancelled"
    assert out_can["research_outcome"] == "cancelled"


# ---------------------------------------------------------------------------
# F59-06: Truncation transparency and idempotent omitted counts
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evidence_extraction_truncation_metrics_and_idempotent_resume() -> None:
    sources = [
        {
            "source_id": f"src-{i}",
            "url": f"https://example.org/doc-{i}",
            "canonical_url": f"https://example.org/doc-{i}",
            "title": f"Doc {i}",
            "extracted_content": f"Fact number {i} is documented clearly.",
            "status": "fetched",
        }
        for i in range(12)
    ]
    ollama = _StubOllama({"findings": [], "source_summaries": {}})
    node = make_evidence_extraction_node(_make_deps(ollama=ollama))

    base_state = {
        "normalized_question": "Test truncation",
        "model_name": "stub-model",
        "sources": sources,
        "findings": [],
        "evidence_items": [],
        "subquestions": [],
        "events": [],
        "stage_history": [],
    }
    out1 = await node(base_state)
    ext_meta = out1["truncation_metrics"]["evidence_extraction"]
    assert ext_meta == {
        "stage": "evidence_extraction",
        "eligible_count": 12,
        "selected_count": 10,
        "omitted_count": 2,
        "limit": 10,
    }
    # Complete source list remains intact (not mutated/truncated)
    assert len(out1["sources"]) == 12

    # On Iteration 2 / resume, previously extracted sources (0..9) are skipped by content hash
    # and the remaining 2 unextracted sources (10..11) are processed — leaving 0 omitted.
    out2 = await node({**base_state, **out1, "events": [], "stage_history": []})
    assert out2["truncation_metrics"]["evidence_extraction"]["selected_count"] == 2
    assert out2["truncation_metrics"]["evidence_extraction"]["omitted_count"] == 0


@pytest.mark.asyncio
async def test_evaluation_and_synthesis_truncation_metrics_and_exact_boundary() -> None:
    # 25 findings -> exact cap (0 omitted); 27 -> 2 omitted
    findings_25 = [
        {
            "claim": f"Supported claim {i}",
            "source_url": f"https://example.org/{i}",
            "verification_status": "supported",
            "claim_type": "fact",
            "confidence": 0.8,
        }
        for i in range(25)
    ]
    eval_ollama = _StubOllama(
        {
            "contradictions": [],
            "gaps": [],
            "limitations": [],
            "follow_up_queries": [],
            "confidence_level": "high",
            "confidence_score": 0.8,
            "needs_more_research": False,
        }
    )
    eval_node = make_evidence_evaluation_node(_make_deps(ollama=eval_ollama))
    out_exact = await eval_node(
        {
            "normalized_question": "Boundary test",
            "model_name": "stub-model",
            "findings": findings_25,
            "sources": [],
            "subquestions": ["SubQ"],
            "events": [],
            "stage_history": [],
        }
    )
    assert out_exact["truncation_metrics"]["evidence_evaluation"]["omitted_count"] == 0

    findings_27 = findings_25 + [
        {
            "claim": f"Extra claim {i}",
            "source_url": f"https://example.org/extra-{i}",
            "verification_status": "supported",
            "claim_type": "fact",
            "confidence": 0.8,
        }
        for i in range(2)
    ]
    out_over = await eval_node(
        {
            "normalized_question": "Over boundary",
            "model_name": "stub-model",
            "findings": findings_27,
            "sources": [],
            "subquestions": ["SubQ"],
            "events": [],
            "stage_history": [],
        }
    )
    assert out_over["truncation_metrics"]["evidence_evaluation"] == {
        "stage": "evidence_evaluation",
        "eligible_count": 27,
        "selected_count": 25,
        "omitted_count": 2,
        "limit": 25,
    }

    # Synthesis: 27 supported -> 7 omitted; 12 contradicted -> 2 omitted; 11 unverified -> 1 omitted
    findings_synth = findings_27 + [
        {
            "claim": f"Conflict {i}",
            "source_url": f"https://conflict.example/{i}",
            "verification_status": "contradicted",
        }
        for i in range(12)
    ] + [
        {
            "claim": f"Unverified {i}",
            "source_url": f"https://unv.example/{i}",
            "verification_status": "unsupported",
        }
        for i in range(11)
    ]
    synth_ollama = _StubOllama(
        {
            "executive_summary": "Summary.",
            "synthesis_notes": "Notes.",
            "key_takeaways": [],
        }
    )
    out_synth = await make_synthesis_node(_make_deps(ollama=synth_ollama))(
        {
            "normalized_question": "Synthesis truncation",
            "model_name": "stub-model",
            "findings": findings_synth,
            "subquestions": ["SubQ"],
            "truncation_metrics": out_over["truncation_metrics"],
            "events": [],
            "stage_history": [],
        }
    )
    sm = out_synth["truncation_metrics"]["synthesis"]
    assert sm["verified"]["omitted_count"] == 7
    assert sm["contradicted"]["omitted_count"] == 2
    assert sm["unverified"]["omitted_count"] == 1
    assert out_synth["truncation_metrics"]["evidence_evaluation"]["omitted_count"] == 2


# ---------------------------------------------------------------------------
# F59-10: Strict report classification & cross-format consistency
# ---------------------------------------------------------------------------


def test_report_classification_separates_established_contradicted_and_unverified() -> None:
    findings = [
        {
            "claim": "Verified fact A",
            "source_url": "https://a.example/1",
            "source_title": "Source A",
            "verification_status": "supported",
            "claim_type": "fact",
            "confidence": 0.9,
        },
        {
            "claim": "Partially verified fact B",
            "source_url": "https://b.example/2",
            "source_title": "Source B",
            "verification_status": "partially_supported",
            "claim_type": "fact",
            "confidence": 0.65,
        },
        {
            "claim": "Contradicted claim C",
            "source_url": "https://c.example/3",
            "source_title": "Source C",
            "verification_status": "contradicted",
            "verification_rationale": "Conflicts with Source A.",
            "claim_type": "fact",
            "confidence": 0.4,
        },
        {
            "claim": "Unknown status claim D",
            "source_url": "https://d.example/4",
            "source_title": "Source D",
            "verification_status": "mystery_status",
        },
        {
            "claim": "Missing status claim E",
            "source_url": "https://e.example/5",
            "source_title": "Source E",
        },
    ]

    md, html_doc, rjson = build_structured_report(
        task_id="t1",
        title="Classification Test",
        question="Test question",
        objective="Obj",
        methodology="Meth",
        subquestions=["SubQ"],
        executive_summary="Exec",
        synthesis_notes="Notes",
        findings=findings,
        sources=[],
        contradictions=[],
        gaps=[],
        limitations=[],
        confidence_level="medium",
        confidence_score=0.60,
        model_name="m",
        search_provider="duckduckgo",
        iterations=1,
        stop_reason="max_iterations_reached",
        research_outcome="partial",
        completion_summary=STOP_REASON_MESSAGES["max_iterations_reached"],
        truncation_metrics={
            "evidence_extraction": {"eligible_count": 12, "selected_count": 10, "omitted_count": 2, "limit": 10},
            "evidence_evaluation": {"eligible_count": 27, "selected_count": 25, "omitted_count": 2, "limit": 25},
            "synthesis": {
                "verified": {"eligible_count": 22, "selected_count": 20, "omitted_count": 2, "limit": 20},
                "contradicted": {"eligible_count": 1, "selected_count": 1, "omitted_count": 0, "limit": 10},
                "unverified": {"eligible_count": 2, "selected_count": 2, "omitted_count": 0, "limit": 10},
            },
        },
    )

    # JSON partition agrees strictly
    part = rjson["findings_partition"]
    assert [f["claim"] for f in part["established"]] == ["Verified fact A", "Partially verified fact B"]
    assert [f["claim"] for f in part["contradicted"]] == ["Contradicted claim C"]
    assert [f["claim"] for f in part["unverified"]] == ["Unknown status claim D", "Missing status claim E"]

    # Markdown places contradicted claim strictly under Conflicting Information,
    # and unverified claims strictly under Unverified / Unsupported Claims
    main_section = md.split("## Main Findings & Supporting Evidence")[1].split("## Conflicting Information")[0]
    established_table = main_section.split("### Unverified / Unsupported Claims")[0]
    unverified_section = main_section.split("### Unverified / Unsupported Claims")[1]
    conflict_section = md.split("## Conflicting Information")[1].split("## Evidence Gaps & Limitations")[0]
    assert "Verified fact A" in established_table
    assert "Partially verified fact B" in established_table
    assert "Contradicted claim C" not in main_section
    assert "Unknown status claim D" not in established_table
    assert "Missing status claim E" not in established_table
    assert "Unknown status claim D" in unverified_section
    assert "Missing status claim E" in unverified_section
    assert "Contradicted claim C" in conflict_section
    assert "https://c.example/3" in conflict_section

    # Truncation disclosures and stop reason present in MD, HTML, and JSON
    assert "2 collected source(s) were excluded from evidence extraction" in md
    assert "2 finding(s) were excluded from evidence evaluation" in md
    assert "2 verified claim(s) were excluded from final synthesis" in md
    assert "max_iterations_reached" in md
    assert "max_iterations_reached" in html_doc
    assert "Contradicted claim C" in html_doc
    em = rjson["extraction_metrics"]
    assert em["omitted_sources_count"] == 2
    assert em["omitted_findings_count"] == 2
    assert em["omitted_verified_claims_count"] == 2


def test_legacy_build_structured_report_without_wave46_kwargs_remains_compatible() -> None:
    md, html_doc, rjson = build_structured_report(
        task_id="legacy-1",
        title="Legacy Report",
        question="Legacy question",
        objective="Obj",
        methodology="Meth",
        subquestions=[],
        executive_summary="Summary",
        synthesis_notes="",
        findings=[],
        sources=[],
        contradictions=[],
        gaps=[],
        limitations=[],
        confidence_level="insufficient",
        confidence_score=0.1,
        model_name="m",
        search_provider="duckduckgo",
        iterations=1,
    )
    assert rjson["stop_reason"] == ""
    assert rjson["extraction_metrics"]["omitted_sources_count"] == 0
    assert rjson["findings_partition"] == {"established": [], "contradicted": [], "unverified": []}
    assert "Legacy Report" in md
    assert "Legacy Report" in html_doc


@pytest.mark.asyncio
async def test_report_generation_node_preserves_stop_reason_and_truncation_metrics() -> None:
    out = await make_report_generation_node(_make_deps())(
        {
            "task_id": "rg-1",
            "raw_question": "Test RG",
            "normalized_question": "Test RG",
            "model_name": "m",
            "findings": [],
            "sources": [],
            "stop_reason": "insufficient_evidence",
            "research_outcome": "insufficient",
            "completion_summary": STOP_REASON_MESSAGES["insufficient_evidence"],
            "truncation_metrics": {
                "evidence_extraction": {"eligible_count": 11, "selected_count": 10, "omitted_count": 1, "limit": 10}
            },
            "events": [],
            "stage_history": [],
        }
    )
    assert out["stop_reason"] == "insufficient_evidence"
    assert out["report_json"]["stop_reason"] == "insufficient_evidence"
    assert out["report_json"]["extraction_metrics"]["omitted_sources_count"] == 1
