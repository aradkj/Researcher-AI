"""Gap analysis, conditional routing, and additional research scheduling nodes."""

from __future__ import annotations

from typing import Any

from app.agents.multilingual import normalize_query_text
from app.agents.nodes.common import ResearchGraphDeps, notify, should_abort
from app.agents.state import ResearchGraphState


def make_gap_analysis_node(deps: ResearchGraphDeps):
    async def gap_analysis_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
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

        can_loop = (
            bool(state.get("needs_more_research", False))
            and iteration < max_iter
            and searches_done < max_searches
            and deps.search_provider.is_configured()
            and bool(new_queries)
        )
        ev = await notify(
            deps,
            "gap_analysis",
            "info",
            (
                f"Scheduling additional research iteration ({len(new_queries)} follow-up queries)."
                if can_loop
                else "Proceeding to synthesis (evidence sufficient or search/iteration limit reached)."
            ),
            78,
            {"will_iterate": can_loop, "iteration": iteration, "max_iterations": max_iter},
        )
        return {
            "needs_more_research": can_loop,
            "pending_queries": new_queries if can_loop else [],
            "pending_query_metadata": pending_meta if can_loop else [],
            "current_stage": "gap_analysis",
            "progress": 78,
            "stage_history": [*state.get("stage_history", []), "gap_analysis"],
            "events": [*state.get("events", []), ev],
        }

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
