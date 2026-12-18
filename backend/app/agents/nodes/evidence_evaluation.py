"""Evidence evaluation node with deterministic confidence calibration."""

from __future__ import annotations

import re
from typing import Any

from app.agents.nodes.common import ResearchGraphDeps, call_llm_json, notify, should_abort
from app.agents.prompts.templates import build_evaluation_prompt
from app.agents.research_quality import VerificationResult, calibrate_confidence
from app.agents.state import ResearchGraphState

_FRESHNESS_RE = re.compile(
    r"\b(latest|current|recent|today|yesterday|this year|new release|202[4-9])\b",
    re.IGNORECASE,
)


def make_evidence_evaluation_node(deps: ResearchGraphDeps):
    async def evidence_evaluation_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}

        findings = list(state.get("findings", []))
        sources = list(state.get("sources", []))
        subquestions = list(state.get("subquestions", []))
        if not findings:
            limitations = list(state.get("limitations", []))
            if "No verified external evidence could be collected for this question." not in limitations:
                limitations.append("No verified external evidence could be collected for this question.")
            breakdown = calibrate_confidence(
                findings=[],
                verification_results=[],
                sources=[dict(s) for s in sources],
                subquestions_count=len(subquestions),
                unanswered_subquestions=len(subquestions),
                extraction_failures_count=len(state.get("extraction_failures", [])),
                truncated_sources_count=int(state.get("truncated_sources_count", 0)),
            )
            ev = await notify(
                deps,
                "evidence_evaluation",
                "warning",
                f"Evidence insufficient: no verified findings extracted ({breakdown.explanation}).",
                72,
            )
            return {
                "confidence_level": breakdown.level,
                "confidence_score": breakdown.score,
                "confidence_breakdown": breakdown.model_dump(),
                "contradictions": list(state.get("contradictions", [])),
                "gaps": subquestions,
                "limitations": limitations,
                "current_stage": "evidence_evaluation",
                "progress": 72,
                "stage_history": [*state.get("stage_history", []), "evidence_evaluation"],
                "events": [*state.get("events", []), ev],
            }

        findings_block = "\n".join(
            (
                f"- [{f.get('claim_type')}/{f.get('verification_status', 'unverifiable')}] "
                f"({float(f.get('confidence', 0.5)):.2f}) {f.get('claim')} [source: {f.get('source_url')}]"
            )
            for f in findings[:25]
        )
        prompt = build_evaluation_prompt(
            state["normalized_question"],
            subquestions,
            findings_block,
            state.get("search_errors", []),
        )
        data = await call_llm_json(deps, state["model_name"], prompt)

        contradictions = list(state.get("contradictions", []))
        for c in data.get("contradictions", []):
            cs = str(c).strip()
            if cs and cs not in contradictions:
                contradictions.append(cs)
        gaps = [str(g).strip() for g in data.get("gaps", []) if str(g).strip()]
        limitations = [str(lim).strip() for lim in data.get("limitations", []) if str(lim).strip()]
        for err in state.get("search_errors", []):
            if err not in limitations:
                limitations.append(err)
        for ext_err in state.get("extraction_failures", []):
            if ext_err not in limitations:
                limitations.append(ext_err)
        if int(state.get("truncated_sources_count", 0)) > 0:
            trunc_msg = (
                f"{int(state.get('truncated_sources_count', 0))} source(s) were truncated due to chunk limits."
            )
            if trunc_msg not in limitations:
                limitations.append(trunc_msg)

        # Deterministic confidence calibration OVERRIDES raw LLM confidence numbers
        ver_results = [VerificationResult.model_validate(v) for v in state.get("verification_results", [])]
        requires_freshness = bool(_FRESHNESS_RE.search(state.get("normalized_question", "")))
        breakdown = calibrate_confidence(
            findings=[dict(f) for f in findings],
            verification_results=ver_results,
            sources=[dict(s) for s in sources],
            subquestions_count=len(subquestions),
            unanswered_subquestions=min(len(subquestions), len(gaps)),
            contradictions_count=len(contradictions),
            extraction_failures_count=len(state.get("extraction_failures", [])),
            truncated_sources_count=int(state.get("truncated_sources_count", 0)),
            requires_freshness=requires_freshness,
        )

        follow_up = [str(q).strip() for q in data.get("follow_up_queries", []) if str(q).strip()][:3]
        needs_more = bool(data.get("needs_more_research", False)) or (bool(gaps) and len(findings) < 3)

        ev = await notify(
            deps,
            "evidence_evaluation",
            "info",
            f"Calibrated evidence: {breakdown.explanation}, contradictions={len(contradictions)}, gaps={len(gaps)}.",
            72,
            {
                "confidence_level": breakdown.level,
                "confidence_score": breakdown.score,
                "needs_more": needs_more,
            },
        )
        return {
            "contradictions": contradictions,
            "gaps": gaps,
            "limitations": limitations,
            "confidence_level": breakdown.level,
            "confidence_score": breakdown.score,
            "confidence_breakdown": breakdown.model_dump(),
            "pending_queries": follow_up,
            "needs_more_research": needs_more,
            "current_stage": "evidence_evaluation",
            "progress": 72,
            "stage_history": [*state.get("stage_history", []), "evidence_evaluation"],
            "events": [*state.get("events", []), ev],
        }

    return evidence_evaluation_node
