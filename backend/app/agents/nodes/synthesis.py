"""Synthesis node enforcing separation between verified, contradicted, and unsupported claims."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import (
    ResearchGraphDeps,
    call_llm_json,
    normalize_whitespace,
    notify,
    should_abort,
)
from app.agents.prompts.templates import build_synthesis_prompt, wrap_untrusted_text
from app.agents.research_quality import validate_synthesis_prose
from app.agents.state import ResearchGraphState

_MAX_SYNTHESIS_VERIFIED = 20
_MAX_SYNTHESIS_CONTRADICTED = 10
_MAX_SYNTHESIS_UNVERIFIED = 10


def make_synthesis_node(deps: ResearchGraphDeps):
    async def synthesis_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
        findings = list(state.get("findings", []))
        truncation_metrics: dict[str, Any] = dict(state.get("truncation_metrics") or {})
        if not findings:
            truncation_metrics["synthesis"] = {
                "stage": "synthesis",
                "verified": {"eligible_count": 0, "selected_count": 0, "omitted_count": 0, "limit": _MAX_SYNTHESIS_VERIFIED},
                "contradicted": {"eligible_count": 0, "selected_count": 0, "omitted_count": 0, "limit": _MAX_SYNTHESIS_CONTRADICTED},
                "unverified": {"eligible_count": 0, "selected_count": 0, "omitted_count": 0, "limit": _MAX_SYNTHESIS_UNVERIFIED},
            }
            summary = (
                "No verified external evidence was retrieved for this research question, "
                "so definitive conclusions could not be established."
            )
            notes = (
                "Search returned no usable sources or the search provider failed/was unconfigured. "
                "Review the Limitations section and configure a working search provider to retry."
            )
            ev = await notify(
                deps,
                "synthesis",
                "warning",
                "Synthesized honest insufficient-evidence summary.",
                86,
            )
            return {
                "executive_summary": summary,
                "synthesis_notes": notes,
                "truncation_metrics": truncation_metrics,
                "current_stage": "synthesis",
                "progress": 86,
                "stage_history": [*state.get("stage_history", []), "synthesis"],
                "events": [*state.get("events", []), ev],
            }

        verified = [
            f
            for f in findings
            if f.get("verification_status") in {"supported", "partially_supported"}
        ]
        contradicted = [f for f in findings if f.get("verification_status") == "contradicted"]
        unverified = [
            f
            for f in findings
            if f.get("verification_status") not in {"supported", "partially_supported", "contradicted"}
        ]
        sel_verified = verified[:_MAX_SYNTHESIS_VERIFIED]
        sel_contradicted = contradicted[:_MAX_SYNTHESIS_CONTRADICTED]
        sel_unverified = unverified[:_MAX_SYNTHESIS_UNVERIFIED]
        truncation_metrics["synthesis"] = {
            "stage": "synthesis",
            "verified": {
                "eligible_count": len(verified),
                "selected_count": len(sel_verified),
                "omitted_count": max(0, len(verified) - len(sel_verified)),
                "limit": _MAX_SYNTHESIS_VERIFIED,
            },
            "contradicted": {
                "eligible_count": len(contradicted),
                "selected_count": len(sel_contradicted),
                "omitted_count": max(0, len(contradicted) - len(sel_contradicted)),
                "limit": _MAX_SYNTHESIS_CONTRADICTED,
            },
            "unverified": {
                "eligible_count": len(unverified),
                "selected_count": len(sel_unverified),
                "omitted_count": max(0, len(unverified) - len(sel_unverified)),
                "limit": _MAX_SYNTHESIS_UNVERIFIED,
            },
        }

        sections: list[str] = []
        if sel_verified:
            sections.append("VERIFIED / PARTIALLY SUPPORTED CLAIMS (may ground conclusions):")
            for f in sel_verified:
                sections.append(
                    f"- [{f.get('verification_status')}] {f.get('claim')} (source: {f.get('source_url')})"
                )
        if sel_contradicted:
            sections.append("\nCONTRADICTED CLAIMS (present both sides honestly; do NOT pick one arbitrarily):")
            for f in sel_contradicted:
                sections.append(f"- [contradicted] {f.get('claim')} (source: {f.get('source_url')})")
        if sel_unverified:
            sections.append(
                "\nUNVERIFIED / UNSUPPORTED CLAIMS (DO NOT present as established facts; mention uncertainty only if relevant):"
            )
            for f in sel_unverified:
                sections.append(
                    f"- [{f.get('verification_status', 'unverifiable')}] {f.get('claim')} (source: {f.get('source_url')})"
                )
        findings_block = wrap_untrusted_text("VERIFICATION_FINDINGS", "\n".join(sections))
        safe_contradictions = [
            wrap_untrusted_text("CONTRADICTIONS", "\n".join(state.get("contradictions", [])))
        ] if state.get("contradictions") else []

        safe_gaps = (
            [wrap_untrusted_text("GAPS", "\n".join(state.get("gaps", [])))]
            if state.get("gaps")
            else []
        )
        safe_limitations = (
            [wrap_untrusted_text("LIMITATIONS", "\n".join(state.get("limitations", [])))]
            if state.get("limitations")
            else []
        )

        prompt = build_synthesis_prompt(
            state["normalized_question"],
            state.get("objective", ""),
            state.get("subquestions", []),
            findings_block,
            safe_contradictions,
            safe_gaps,
            safe_limitations,
        )
        data = await call_llm_json(deps, state["model_name"], prompt)
        exec_summary = normalize_whitespace(str(data.get("executive_summary", "")))
        notes = str(data.get("synthesis_notes", "")).strip()
        takeaways = [str(t).strip() for t in data.get("key_takeaways", []) if str(t).strip()]
        if takeaways:
            notes = f"{notes}\n\n### Key Takeaways\n" + "\n".join(f"- {t}" for t in takeaways)
        if not verified and not contradicted:
            exec_summary = (
                "Collected claims could not be verified directly against the retrieved source excerpts; "
                "no definitive factual conclusion is established. " + exec_summary
            ).strip()
        synthesis_validation = validate_synthesis_prose(
            executive_summary=exec_summary,
            synthesis_notes=notes,
            key_takeaways=takeaways,
            sources=[dict(s) for s in state.get("sources", [])],
            evidence_items=[dict(e) for e in state.get("evidence_items", [])],
            findings=[dict(f) for f in findings],
        )
        limitations = list(state.get("limitations", []))
        for warn in synthesis_validation.get("warnings", []):
            if warn not in limitations:
                limitations.append(warn)
        ev = await notify(
            deps,
            "synthesis",
            "warning" if synthesis_validation.get("warnings") else "info",
            "Synthesized cross-source research findings.",
            86,
            {"synthesis_validation_status": synthesis_validation.get("status", "ok")},
        )
        return {
            "executive_summary": exec_summary,
            "synthesis_notes": notes,
            "synthesis_validation": synthesis_validation,
            "limitations": limitations,
            "truncation_metrics": truncation_metrics,
            "current_stage": "synthesis",
            "progress": 86,
            "stage_history": [*state.get("stage_history", []), "synthesis"],
            "events": [*state.get("events", []), ev],
        }

    return synthesis_node
