"""Modular LangGraph research workflow assembler.

Note: This is a modular single-agent LangGraph research workflow with specialized
pipeline nodes (NOT a multi-agent orchestration platform).
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.agents.nodes import (
    EvaluationOutput,
    ExtractionOutput,
    FindingItemOutput,
    QuestionAnalysisOutput,
    ResearchGraphDeps,
    ResearchPlanOutput,
    SynthesisOutput,
    make_additional_research_node,
    make_claim_verification_node,
    make_completion_node,
    make_evidence_evaluation_node,
    make_evidence_extraction_node,
    make_gap_analysis_node,
    make_intake_node,
    make_planning_node,
    make_question_analysis_node,
    make_report_generation_node,
    make_search_node,
    make_source_collection_node,
    make_synthesis_node,
    route_after_gap_analysis,
)
from app.agents.state import ResearchGraphState
from app.agents.tools.web_extractor import (
    SourceMetadata,
    fetch_and_extract_source_metadata,
)

__all__ = [
    "EvaluationOutput",
    "ExtractionOutput",
    "FindingItemOutput",
    "QuestionAnalysisOutput",
    "ResearchGraphDeps",
    "ResearchPlanOutput",
    "SynthesisOutput",
    "build_research_graph",
    "fetch_and_extract_source_metadata",
]


async def _fetch_metadata_proxy(url: str, **kwargs: Any) -> SourceMetadata:
    """Delegate through module-level reference so tests patching app.agents.graph work cleanly."""
    return await fetch_and_extract_source_metadata(url, **kwargs)


def _route_after_intake(state: ResearchGraphState) -> str:
    if state.get("status") == "failed" or state.get("cancelled"):
        return END
    return "question_analysis"


def _route_if_cancelled(next_node: str):
    def _router(state: ResearchGraphState) -> str:
        return "completion" if state.get("cancelled") else next_node

    return _router


def build_research_graph(
    deps: ResearchGraphDeps,
    *,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
):
    """Compile the modular LangGraph research workflow with dedicated claim verification."""
    graph = StateGraph(ResearchGraphState)
    graph.add_node("intake", make_intake_node(deps))
    graph.add_node("question_analysis", make_question_analysis_node(deps))
    graph.add_node("research_planning", make_planning_node(deps))
    graph.add_node("search", make_search_node(deps))
    graph.add_node(
        "source_collection",
        make_source_collection_node(deps, fetch_metadata_fn=_fetch_metadata_proxy),
    )
    graph.add_node("evidence_extraction", make_evidence_extraction_node(deps))
    graph.add_node("claim_verification", make_claim_verification_node(deps))
    graph.add_node("evidence_evaluation", make_evidence_evaluation_node(deps))
    graph.add_node("gap_analysis", make_gap_analysis_node(deps))
    graph.add_node("additional_research", make_additional_research_node(deps))
    graph.add_node("synthesis", make_synthesis_node(deps))
    graph.add_node("report_generation", make_report_generation_node(deps))
    graph.add_node("completion", make_completion_node(deps))

    graph.add_edge(START, "intake")
    graph.add_conditional_edges(
        "intake",
        _route_after_intake,
        {"question_analysis": "question_analysis", END: END},
    )
    graph.add_conditional_edges("question_analysis", _route_if_cancelled("research_planning"))
    graph.add_conditional_edges("research_planning", _route_if_cancelled("search"))
    graph.add_conditional_edges("search", _route_if_cancelled("source_collection"))
    graph.add_conditional_edges("source_collection", _route_if_cancelled("evidence_extraction"))
    graph.add_conditional_edges("evidence_extraction", _route_if_cancelled("claim_verification"))
    graph.add_conditional_edges("claim_verification", _route_if_cancelled("evidence_evaluation"))
    graph.add_conditional_edges("evidence_evaluation", _route_if_cancelled("gap_analysis"))
    graph.add_conditional_edges(
        "gap_analysis",
        route_after_gap_analysis,
        {
            "additional_research": "additional_research",
            "synthesis": "synthesis",
            "completion": "completion",
        },
    )
    graph.add_edge("additional_research", "search")
    graph.add_conditional_edges("synthesis", _route_if_cancelled("report_generation"))
    graph.add_conditional_edges("report_generation", _route_if_cancelled("completion"))
    graph.add_edge("completion", END)

    return graph.compile(checkpointer=checkpointer)
