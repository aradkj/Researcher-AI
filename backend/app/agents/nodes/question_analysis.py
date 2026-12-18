"""Question analysis node: decompose research question into objective and subquestions."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import (
    ResearchGraphDeps,
    call_llm_json,
    normalize_whitespace,
    notify,
    should_abort,
)
from app.agents.prompts.templates import build_question_analysis_prompt
from app.agents.state import ResearchGraphState


def make_question_analysis_node(deps: ResearchGraphDeps):
    async def question_analysis_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
        max_subq = max(1, int(state.get("max_subquestions", 4)))
        prompt = build_question_analysis_prompt(state["raw_question"], max_subq)
        data = await call_llm_json(deps, state["model_name"], prompt)
        subquestions = [
            normalize_whitespace(str(s)) for s in data.get("subquestions", []) if str(s).strip()
        ][:max_subq]
        if not subquestions:
            subquestions = [state["raw_question"]]
        title = normalize_whitespace(
            str(data.get("title") or state.get("title") or state["raw_question"][:90])
        )
        normalized = normalize_whitespace(str(data.get("normalized_question") or state["raw_question"]))
        objective = normalize_whitespace(str(data.get("objective") or f"Investigate: {normalized}"))
        key_concepts = [str(c).strip() for c in data.get("key_concepts", []) if str(c).strip()][:8]
        ev = await notify(
            deps,
            "question_analysis",
            "info",
            f"Decomposed question into {len(subquestions)} subquestions.",
            15,
            {"subquestions": subquestions},
        )
        return {
            "title": title[:200],
            "normalized_question": normalized,
            "objective": objective,
            "key_concepts": key_concepts,
            "subquestions": subquestions,
            "current_stage": "question_analysis",
            "progress": 15,
            "stage_history": [*state.get("stage_history", []), "question_analysis"],
            "events": [*state.get("events", []), ev],
        }

    return question_analysis_node
