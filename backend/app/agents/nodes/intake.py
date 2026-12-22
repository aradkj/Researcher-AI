"""Intake node: validate, normalize, and initialize state for a research question."""

from __future__ import annotations

from typing import Any

from app.agents.multilingual import detect_language
from app.agents.nodes.common import ResearchGraphDeps, normalize_whitespace, notify, should_abort
from app.agents.state import ResearchGraphState


def make_intake_node(deps: ResearchGraphDeps):
    async def intake_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
        raw_verbatim = state.get("raw_question", "")
        raw_norm = normalize_whitespace(raw_verbatim)
        if len(raw_norm) < 5:
            return {
                "status": "failed",
                "error_message": "Research question is too short (minimum 5 characters).",
                "current_stage": "intake",
            }
        q_lang, q_lang_conf, _q_lang_method = detect_language(raw_norm)
        ev = await notify(
            deps,
            "intake",
            "info",
            "Validated and normalized research question.",
            5,
            {"question_language": q_lang, "question_language_confidence": q_lang_conf},
        )
        return {
            "raw_question": raw_verbatim,
            "normalized_question": raw_norm,
            "question_language": q_lang,
            "question_language_confidence": q_lang_conf,
            "title": state.get("title") or raw_norm[:90],
            "current_stage": "intake",
            "progress": 5,
            "iteration": state.get("iteration", 0),
            "searches_executed": state.get("searches_executed", 0),
            "sources": state.get("sources", []),
            "evidence_items": state.get("evidence_items", []),
            "findings": state.get("findings", []),
            "verification_results": state.get("verification_results", []),
            "executed_queries": state.get("executed_queries", []),
            "executed_query_metadata": state.get("executed_query_metadata", []),
            "pending_query_metadata": state.get("pending_query_metadata", []),
            "search_errors": state.get("search_errors", []),
            "contradictions": state.get("contradictions", []),
            "gaps": state.get("gaps", []),
            "limitations": state.get("limitations", []),
            "duplicate_findings_removed": state.get("duplicate_findings_removed", 0),
            "truncated_sources_count": state.get("truncated_sources_count", 0),
            "truncation_metrics": dict(state.get("truncation_metrics") or {}),
            "extraction_failures": state.get("extraction_failures", []),
            "verbatim_exact_quotes_count": state.get("verbatim_exact_quotes_count", 0),
            "normalized_quotes_count": state.get("normalized_quotes_count", 0),
            "verified_quotes_count": state.get("verified_quotes_count", 0),
            "exact_quotes_count": state.get("exact_quotes_count", 0),
            "approximate_quotes_count": state.get("approximate_quotes_count", 0),
            "rejected_quotes_count": state.get("rejected_quotes_count", 0),
            "excerpt_retries": state.get("excerpt_retries", 0),
            "excerpt_retry_succeeded": state.get("excerpt_retry_succeeded", 0),
            "quote_metric_records": state.get("quote_metric_records", {}),
            "source_language_summary": state.get("source_language_summary", {}),
            "english_only_for_persian_question": state.get("english_only_for_persian_question", False),
            "stage_history": [*state.get("stage_history", []), "intake"],
            "events": [*state.get("events", []), ev],
            "status": "running",
        }

    return intake_node
