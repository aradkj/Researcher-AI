"""Report generation and workflow completion nodes."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import ResearchGraphDeps, notify, should_abort
from app.agents.state import ResearchGraphState
from app.services.report_service import build_structured_report


def make_report_generation_node(deps: ResearchGraphDeps):
    async def report_generation_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
        title = state.get("title") or state.get("raw_question", "Research Report")[:90]
        plan = state.get("research_plan") or {}
        md_content, html_content, report_json = build_structured_report(
            task_id=state.get("task_id", ""),
            title=title,
            question=state.get("normalized_question") or state.get("raw_question", ""),
            objective=state.get("objective", ""),
            methodology=str(plan.get("methodology", "")),
            subquestions=list(state.get("subquestions", [])),
            executive_summary=state.get("executive_summary", ""),
            synthesis_notes=state.get("synthesis_notes", ""),
            findings=[dict(f) for f in state.get("findings", [])],
            sources=[dict(s) for s in state.get("sources", [])],
            contradictions=list(state.get("contradictions", [])),
            gaps=list(state.get("gaps", [])),
            limitations=list(state.get("limitations", [])),
            confidence_level=state.get("confidence_level", "insufficient"),
            confidence_score=float(state.get("confidence_score", 0.0)),
            model_name=state.get("model_name", ""),
            search_provider=deps.search_provider.name,
            iterations=int(state.get("iteration", 1)),
            verification_results=list(state.get("verification_results", [])),
            confidence_breakdown=dict(state.get("confidence_breakdown") or {}),
            evidence_items=[dict(e) for e in state.get("evidence_items", [])],
            duplicate_findings_removed=int(state.get("duplicate_findings_removed", 0)),
            truncated_sources_count=int(state.get("truncated_sources_count", 0)),
            extraction_failures=list(state.get("extraction_failures", [])),
            question_language=str(state.get("question_language", "unknown")),
            original_question=str(state.get("raw_question", "")),
            query_metadata=[dict(q) for q in state.get("executed_query_metadata", [])],
            source_language_summary=dict(state.get("source_language_summary") or {}),
            english_only_for_persian_question=bool(state.get("english_only_for_persian_question", False)),
            quote_metrics={
                "verbatim_exact_quotes_count": int(state.get("verbatim_exact_quotes_count", 0)),
                "normalized_quotes_count": int(state.get("normalized_quotes_count", 0)),
                "verified_quotes_count": int(state.get("verified_quotes_count", 0)),
                "exact_quotes_count": int(state.get("exact_quotes_count", 0)),
                "approximate_quotes_count": int(state.get("approximate_quotes_count", 0)),
                "rejected_quotes_count": int(state.get("rejected_quotes_count", 0)),
                "excerpt_retries": int(state.get("excerpt_retries", 0)),
                "excerpt_retry_succeeded": int(state.get("excerpt_retry_succeeded", 0)),
            },
        )
        ev = await notify(
            deps,
            "report_generation",
            "info",
            "Generated structured Markdown, HTML, and JSON reports.",
            94,
        )
        return {
            "report_title": title,
            "report_markdown": md_content,
            "report_html": html_content,
            "report_json": report_json,
            "current_stage": "report_generation",
            "progress": 94,
            "stage_history": [*state.get("stage_history", []), "report_generation"],
            "events": [*state.get("events", []), ev],
        }

    return report_generation_node


def make_completion_node(deps: ResearchGraphDeps):
    async def completion_node(state: ResearchGraphState) -> dict[str, Any]:
        if state.get("cancelled"):
            ev = await notify(deps, "completion", "warning", "Research task cancelled.", 100)
            return {
                "status": "cancelled",
                "current_stage": "cancelled",
                "stage_history": [*state.get("stage_history", []), "cancelled"],
                "events": [*state.get("events", []), ev],
            }
        ev = await notify(deps, "completion", "info", "Research workflow completed successfully.", 100)
        return {
            "status": "completed",
            "current_stage": "completed",
            "progress": 100,
            "stage_history": [*state.get("stage_history", []), "completed"],
            "events": [*state.get("events", []), ev],
        }

    return completion_node
