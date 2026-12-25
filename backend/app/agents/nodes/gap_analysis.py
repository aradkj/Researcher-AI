"""Gap analysis, conditional routing, and additional research scheduling nodes."""

from __future__ import annotations

from typing import Any

from app.agents.multilingual import normalize_query_text
from app.agents.nodes.common import (
    ResearchGraphDeps,
    count_supported_or_partial_findings,
    get_deadline_policy,
    notify,
    remaining_budget_seconds,
    resolve_stop_reason_and_outcome,
    should_abort,
)
from app.agents.state import ResearchGraphState


def make_gap_analysis_node(deps: ResearchGraphDeps):
    async def gap_analysis_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            reason, outcome, summary = resolve_stop_reason_and_outcome(cancelled=True)
            return {
                "cancelled": True,
                "status": "cancelled",
                "stop_reason": reason,
                "research_outcome": outcome,
                "completion_summary": summary,
                "current_stage": "cancelled",
            }
        iteration = int(state.get("iteration", 0))
        max_iter = max(1, int(state.get("max_iterations", 2)))
        searches_done = int(state.get("searches_executed", 0))
        max_searches = max(1, int(state.get("max_searches", 12)))
        pending = [normalize_query_text(str(q)) for q in state.get("pending_queries", []) if str(q).strip()]
        executed_lower = {normalize_query_text(str(q)).lower() for q in state.get("executed_queries", [])}
        new_queries = [q for q in pending if q.lower() not in executed_lower]
        new_keys = {q.lower() for q in new_queries}
        pending_meta = [
            dict(m)
            for m in state.get("pending_query_metadata", [])
            if isinstance(m, dict) and normalize_query_text(str(m.get("query", ""))).lower() in new_keys
        ]
        wants_more = bool(state.get("needs_more_research", False))
        provider_configured = deps.search_provider.is_configured()

        can_loop = (
            wants_more
            and iteration < max_iter
            and searches_done < max_searches
            and provider_configured
            and bool(new_queries)
        )
        policy = get_deadline_policy(deps)
        remaining_s = remaining_budget_seconds(deps)
        budget_exhausted = (
            can_loop
            and remaining_s is not None
            and remaining_s < policy.follow_up_iteration_reserve_s
        )
        if budget_exhausted:
            can_loop = False

        existing_stop = str(state.get("stop_reason") or "").strip()
        stop_reason = ""
        research_outcome = ""
        completion_summary = ""
        if not can_loop:
            if budget_exhausted:
                stop_reason = "time_budget_reached"
                sup_count = count_supported_or_partial_findings(state)
                research_outcome = "partial" if sup_count > 0 else "insufficient"
                rem_int = max(0, int(remaining_s or 0))
                completion_summary = (
                    f"Stopped before follow-up iteration because only {rem_int}s remained in "
                    "the task time budget; preserving verified evidence collected so far."
                )
            elif existing_stop:
                # Never overwrite an already established terminal stop_reason
                stop_reason = existing_stop
                research_outcome = str(state.get("research_outcome") or "")
                completion_summary = str(state.get("completion_summary") or "")
            else:
                findings_list = list(state.get("findings", []))
                stop_reason, research_outcome, completion_summary = resolve_stop_reason_and_outcome(
                    cancelled=False,
                    provider_configured=provider_configured,
                    needs_more_research=wants_more,
                    iteration=iteration,
                    max_iterations=max_iter,
                    searches_executed=searches_done,
                    max_searches=max_searches,
                    has_new_queries=bool(new_queries),
                    findings_count=len(findings_list),
                    supported_or_partial_count=count_supported_or_partial_findings(state),
                    confidence_level=str(state.get("confidence_level") or "insufficient"),
                    has_gaps=bool(state.get("gaps")),
                    has_search_errors=bool(state.get("search_errors")),
                )

        ev = await notify(
            deps,
            "gap_analysis",
            "info" if (can_loop or research_outcome == "sufficient") else "warning",
            (
                f"Scheduling additional research iteration ({len(new_queries)} follow-up queries)."
                if can_loop
                else f"Proceeding to synthesis (stop_reason={stop_reason})."
            ),
            78,
            {
                "will_iterate": can_loop,
                "iteration": iteration,
                "max_iterations": max_iter,
                "stop_reason": stop_reason or None,
                "research_outcome": research_outcome or None,
            },
        )
        result: dict[str, Any] = {
            "needs_more_research": can_loop,
            "pending_queries": new_queries if can_loop else [],
            "pending_query_metadata": pending_meta if can_loop else [],
            "current_stage": "gap_analysis",
            "progress": 78,
            "stage_history": [*state.get("stage_history", []), "gap_analysis"],
            "events": [*state.get("events", []), ev],
        }
        if not can_loop:
            result["stop_reason"] = stop_reason
            if research_outcome:
                result["research_outcome"] = research_outcome
            if completion_summary:
                result["completion_summary"] = completion_summary
        return result

    return gap_analysis_node


def route_after_gap_analysis(state: ResearchGraphState) -> str:
    if state.get("cancelled"):
        return "completion"
    if state.get("needs_more_research"):
        return "additional_research"
    return "synthesis"


def make_additional_research_node(deps: ResearchGraphDeps):
    async def additional_research_node(state: ResearchGraphState) -> dict[str, Any]:
        ev = await notify(
            deps,
            "additional_research",
            "info",
            f"Starting targeted follow-up research pass #{int(state.get('iteration', 0)) + 1}.",
            45,
            {"queries": state.get("pending_queries", [])},
        )
        return {
            "current_stage": "additional_research",
            "stage_history": [*state.get("stage_history", []), "additional_research"],
            "events": [*state.get("events", []), ev],
        }

    return additional_research_node
