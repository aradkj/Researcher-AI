"""Report generation and workflow completion nodes."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import (
    STOP_REASON_MESSAGES,
    ResearchGraphDeps,
    count_supported_or_partial_findings,
    notify,
    resolve_stop_reason_and_outcome,
    should_abort,
)
from app.agents.state import ResearchGraphState
from app.services.report_service import build_structured_report


def make_report_generation_node(deps: ResearchGraphDeps):
    async def report_generation_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
        title = state.get("title") or state.get("raw_question", "Research Report")[:90]
        plan = state.get("research_plan") or {}
        stop_reason = str(state.get("stop_reason") or "").strip()
        research_outcome = str(state.get("research_outcome") or "").strip()
        completion_summary = str(state.get("completion_summary") or "").strip()
        if not stop_reason:
            stop_reason, research_outcome, completion_summary = resolve_stop_reason_and_outcome(
                cancelled=bool(state.get("cancelled")),
                provider_configured=deps.search_provider.is_configured(),
                needs_more_research=bool(state.get("needs_more_research", False)),
                iteration=int(state.get("iteration", 0)),
                max_iterations=int(state.get("max_iterations", 2)),
                searches_executed=int(state.get("searches_executed", 0)),
                max_searches=int(state.get("max_searches", 12)),
                has_new_queries=bool(state.get("pending_queries")),
                findings_count=len(state.get("findings", [])),
                supported_or_partial_count=count_supported_or_partial_findings(state),
                confidence_level=str(state.get("confidence_level") or "insufficient"),
                has_gaps=bool(state.get("gaps")),
                has_search_errors=bool(state.get("search_errors")),
            )
        elif not completion_summary:
            completion_summary = STOP_REASON_MESSAGES.get(stop_reason, "")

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
            truncation_metrics=dict(state.get("truncation_metrics") or {}),
            extraction_failures=list(state.get("extraction_failures", [])),
            question_language=str(state.get("question_language", "unknown")),
            original_question=str(state.get("raw_question", "")),
            query_metadata=[dict(q) for q in state.get("executed_query_metadata", [])],
            source_language_summary=dict(state.get("source_language_summary") or {}),
            english_only_for_persian_question=bool(state.get("english_only_for_persian_question", False)),
            stop_reason=stop_reason,
            research_outcome=research_outcome,
            completion_summary=completion_summary,
            synthesis_validation=dict(state.get("synthesis_validation") or {}),
            source_independence_summary=dict(state.get("source_independence_summary") or {}),
            freshness_summary=dict(state.get("freshness_summary") or {}),
            research_intent=dict(state.get("research_intent") or {}),
            semantic_reasoning_summary=dict(state.get("semantic_reasoning_summary") or {}),
            contradiction_groups=list(state.get("contradiction_groups") or []),
            research_sufficiency=dict(state.get("research_sufficiency") or {}),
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
            "stop_reason": stop_reason,
            "research_outcome": research_outcome,
            "completion_summary": completion_summary,
            "current_stage": "report_generation",
            "progress": 94,
            "stage_history": [*state.get("stage_history", []), "report_generation"],
            "events": [*state.get("events", []), ev],
        }

    return report_generation_node


def make_completion_node(deps: ResearchGraphDeps):
    async def completion_node(state: ResearchGraphState) -> dict[str, Any]:
        if state.get("cancelled"):
            reason, outcome, summary = resolve_stop_reason_and_outcome(cancelled=True)
            exec_diag = dict(state.get("execution_diagnostics") or {})
            exec_diag["schema_version"] = "1.0"
            exec_diag["terminal"] = {
                "execution_status": "cancelled",
                "stop_reason": reason,
                "research_outcome": outcome,
                "completion_summary": summary,
            }
            exec_diag["execution"] = {
                "stage": "cancelled",
                "partial": True,
                "cancelled": True,
            }
            ev = await notify(
                deps,
                "completion",
                "warning",
                summary,
                100,
                {"stop_reason": reason, "research_outcome": outcome, "execution_diagnostics": exec_diag},
            )
            return {
                "status": "cancelled",
                "stop_reason": reason,
                "research_outcome": outcome,
                "completion_summary": summary,
                "execution_diagnostics": exec_diag,
                "current_stage": "cancelled",
                "stage_history": [*state.get("stage_history", []), "cancelled"],
                "events": [*state.get("events", []), ev],
            }
        existing_stop = str(state.get("stop_reason") or "").strip()
        if existing_stop:
            reason = existing_stop
            outcome = str(state.get("research_outcome") or "")
            summary = str(state.get("completion_summary") or "") or STOP_REASON_MESSAGES.get(
                reason, f"Research execution finished ({reason})."
            )
            if not outcome:
                _, outcome, _ = resolve_stop_reason_and_outcome(
                    cancelled=False,
                    provider_configured=deps.search_provider.is_configured(),
                    needs_more_research=bool(state.get("needs_more_research", False)),
                    iteration=int(state.get("iteration", 0)),
                    max_iterations=int(state.get("max_iterations", 2)),
                    searches_executed=int(state.get("searches_executed", 0)),
                    max_searches=int(state.get("max_searches", 12)),
                    has_new_queries=bool(state.get("pending_queries")),
                    findings_count=len(state.get("findings", [])),
                    supported_or_partial_count=count_supported_or_partial_findings(state),
                    confidence_level=str(state.get("confidence_level") or "insufficient"),
                    has_gaps=bool(state.get("gaps")),
                    has_search_errors=bool(state.get("search_errors")),
                )
        else:
            reason, outcome, summary = resolve_stop_reason_and_outcome(
                cancelled=False,
                provider_configured=deps.search_provider.is_configured(),
                needs_more_research=bool(state.get("needs_more_research", False)),
                iteration=int(state.get("iteration", 0)),
                max_iterations=int(state.get("max_iterations", 2)),
                searches_executed=int(state.get("searches_executed", 0)),
                max_searches=int(state.get("max_searches", 12)),
                has_new_queries=bool(state.get("pending_queries")),
                findings_count=len(state.get("findings", [])),
                supported_or_partial_count=count_supported_or_partial_findings(state),
                confidence_level=str(state.get("confidence_level") or "insufficient"),
                has_gaps=bool(state.get("gaps")),
                has_search_errors=bool(state.get("search_errors")),
            )

        severity = "info" if outcome == "sufficient" else "warning"
        exec_diag = dict(state.get("execution_diagnostics") or {})
        exec_diag["schema_version"] = "1.0"
        exec_diag["terminal"] = {
            "execution_status": "completed",
            "stop_reason": reason,
            "research_outcome": outcome,
            "completion_summary": summary,
        }
        exec_diag["execution"] = {
            "stage": "completed",
            "partial": bool(
                (exec_diag.get("search") or {}).get("partial_execution")
                or (exec_diag.get("source_collection") or {}).get("partial_acquisition")
            ),
        }
        ev = await notify(
            deps,
            "completion",
            severity,
            summary,
            100,
            {"stop_reason": reason, "research_outcome": outcome, "execution_diagnostics": exec_diag},
        )
        return {
            "status": "completed",
            "stop_reason": reason,
            "research_outcome": outcome,
            "completion_summary": summary,
            "execution_diagnostics": exec_diag,
            "current_stage": "completed",
            "progress": 100,
            "stage_history": [*state.get("stage_history", []), "completed"],
            "events": [*state.get("events", []), ev],
        }

    return completion_node
