"""Dedicated claim-verification node validating findings against extracted source evidence."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import ResearchGraphDeps, notify, should_abort, stable_id
from app.agents.research_quality import verify_claim_against_evidence
from app.agents.semantic_reasoning import build_contradiction_groups
from app.agents.state import ExtractedFinding, ResearchGraphState


def make_claim_verification_node(deps: ResearchGraphDeps):
    async def claim_verification_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}

        findings: list[ExtractedFinding] = [dict(f) for f in state.get("findings", [])]  # type: ignore[misc]
        evidence_items = [dict(e) for e in state.get("evidence_items", [])]

        if not findings:
            ev = await notify(
                deps,
                "claim_verification",
                "warning",
                "No candidate findings to verify.",
                68,
            )
            return {
                "verification_results": [],
                "current_stage": "claim_verification",
                "progress": 68,
                "stage_history": [*state.get("stage_history", []), "claim_verification"],
                "events": [*state.get("events", []), ev],
            }

        results_dump: list[dict[str, Any]] = []
        contradictions = list(state.get("contradictions", []))
        counts: dict[str, int] = {
            "supported": 0,
            "partially_supported": 0,
            "unsupported": 0,
            "contradicted": 0,
            "unverifiable": 0,
        }

        for idx, finding in enumerate(findings, start=1):
            claim_text = str(finding.get("claim", "")).strip()
            claim_id = str(finding.get("finding_id") or stable_id("fnd", str(idx), claim_text[:64]))
            finding["finding_id"] = claim_id
            result = verify_claim_against_evidence(
                claim_id=claim_id,
                claim=claim_text,
                evidence_items=evidence_items,
                cited_source_url=str(finding.get("source_url", "")),
            )
            finding["verification_status"] = result.verification_status
            finding["verification_rationale"] = result.rationale
            if result.verification_status == "contradicted":
                finding["contradicts_other"] = True
                note = f"Contradicted claim '{claim_text[:120]}' ({result.rationale})"
                if note not in contradictions:
                    contradictions.append(note)
            counts[result.verification_status] = counts.get(result.verification_status, 0) + 1
            results_dump.append(result.model_dump())

        ev = await notify(
            deps,
            "claim_verification",
            "info" if counts["supported"] > 0 else "warning",
            (
                f"Verified {len(findings)} claim(s): "
                f"supported={counts['supported']}, partial={counts['partially_supported']}, "
                f"unsupported={counts['unsupported']}, contradicted={counts['contradicted']}, "
                f"unverifiable={counts['unverifiable']}."
            ),
            68,
            counts,
        )
        contradiction_groups = build_contradiction_groups([dict(f) for f in findings])
        semantic_summary = {
            "mode": "deterministic_hybrid_ready",
            "pairs_assessed": len(findings),
            "llm_assessed_count": 0,
            "fallback_count": 0,
            "contradiction_groups_count": len(contradiction_groups),
        }
        return {
            "findings": findings,
            "verification_results": results_dump,
            "contradictions": contradictions,
            "contradiction_groups": contradiction_groups,
            "semantic_reasoning_summary": semantic_summary,
            "current_stage": "claim_verification",
            "progress": 68,
            "stage_history": [*state.get("stage_history", []), "claim_verification"],
            "events": [*state.get("events", []), ev],
        }

    return claim_verification_node
