"""Research planning node: formulate methodology and initial search queries."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import (
    ResearchGraphDeps,
    call_llm_json,
    normalize_whitespace,
    notify,
    should_abort,
)
from app.agents.prompts.templates import build_planning_prompt
from app.agents.state import ResearchGraphState


def make_planning_node(deps: ResearchGraphDeps):
    async def research_planning_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
        max_searches = max(1, int(state.get("max_searches", 8)))
        depth = state.get("research_depth", "standard")
        initial_budget = 2 if depth == "quick" else (4 if depth == "standard" else min(6, max_searches))
        max_queries = max(1, min(initial_budget, max_searches))
        prompt = build_planning_prompt(
            state["normalized_question"],
            state.get("objective", ""),
            state.get("subquestions", []),
            max_queries,
        )
        data = await call_llm_json(deps, state["model_name"], prompt)
        planned_queries = [
            normalize_whitespace(str(q)) for q in data.get("planned_queries", []) if str(q).strip()
        ][:max_queries]
        if not planned_queries:
            planned_queries = [state["normalized_question"]]
        methodology = normalize_whitespace(
            str(
                data.get("methodology")
                or (
                    "Iterative multi-source web research with SSRF-safe extraction, per-source "
                    "chunked evidence analysis, claim verification, and deterministic confidence calibration."
                )
            )
        )
        quality_criteria = [str(c).strip() for c in data.get("quality_criteria", []) if str(c).strip()]
        plan = {
            "objective": state.get("objective", ""),
            "methodology": methodology,
            "subquestions": state.get("subquestions", []),
            "planned_queries": planned_queries,
            "quality_criteria": quality_criteria,
        }
        ev = await notify(
            deps,
            "research_planning",
            "info",
            f"Prepared research plan with {len(planned_queries)} initial queries.",
            25,
            {"planned_queries": planned_queries},
        )
        return {
            "research_plan": plan,
            "pending_queries": planned_queries,
            "current_stage": "research_planning",
            "progress": 25,
            "stage_history": [*state.get("stage_history", []), "research_planning"],
            "events": [*state.get("events", []), ev],
        }

    return research_planning_node
