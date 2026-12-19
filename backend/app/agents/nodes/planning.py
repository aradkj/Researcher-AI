"""Research planning node: formulate methodology and bounded multilingual search queries."""

from __future__ import annotations

from typing import Any

from app.agents.multilingual import (
    QueryMetadata,
    QueryOrigin,
    dedupe_query_metadata,
    detect_language,
)
from app.agents.nodes.common import (
    ResearchGraphDeps,
    call_llm_json,
    normalize_whitespace,
    notify,
    should_abort,
)
from app.agents.prompts.templates import build_planning_prompt
from app.agents.state import ResearchGraphState

_VALID_ORIGINS = {"original", "original_variant", "english_equivalent", "follow_up"}


def make_planning_node(deps: ResearchGraphDeps):
    async def research_planning_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
        max_searches = max(1, int(state.get("max_searches", 8)))
        depth = state.get("research_depth", "standard")
        initial_budget = 2 if depth == "quick" else (4 if depth == "standard" else min(6, max_searches))
        max_queries = max(1, min(initial_budget, max_searches))
        raw_question = normalize_whitespace(state.get("raw_question") or state.get("normalized_question", ""))
        question_language = str(state.get("question_language") or "") or detect_language(raw_question)[0]
        subquestions = list(state.get("subquestions", []))
        default_subq = subquestions[0] if subquestions else raw_question

        prompt = build_planning_prompt(
            state["normalized_question"],
            state.get("objective", ""),
            subquestions,
            max_queries,
            question_language=question_language,
        )
        try:
            data = await call_llm_json(deps, state["model_name"], prompt)
        except Exception:
            # Safe fallback to the preserved original question if planning LLM fails
            data = {}

        raw_planned = [
            normalize_whitespace(str(q)) for q in (data.get("planned_queries") or []) if str(q).strip()
        ]
        meta_by_query: dict[str, dict[str, Any]] = {}
        for item in data.get("query_metadata") or []:
            if isinstance(item, dict) and str(item.get("query", "")).strip():
                kq = normalize_whitespace(str(item["query"])).lower()
                meta_by_query[kq] = item

        candidates: list[QueryMetadata] = []
        is_persian = question_language in {"fa", "mixed"}

        # For Persian/mixed questions, ALWAYS preserve and search the original Persian query first
        # (unless the LLM already emitted an exact Persian query and budget is 1).
        if is_persian and raw_question:
            has_persian_in_llm = any(detect_language(q)[0] in {"fa", "mixed"} for q in raw_planned)
            if not has_persian_in_llm:
                candidates.append(
                    QueryMetadata(
                        query=raw_question,
                        language="fa" if question_language == "fa" else "mixed",
                        origin="original",
                        subquestion=default_subq,
                        provider=deps.search_provider.name,
                    )
                )

        for q in raw_planned:
            detected_lang, _conf, _method = detect_language(q)
            llm_meta = meta_by_query.get(q.lower()) or {}
            origin_raw = str(llm_meta.get("origin") or "").strip().lower()
            origin: QueryOrigin
            if origin_raw in _VALID_ORIGINS:
                origin = origin_raw  # type: ignore[assignment]
            elif is_persian and detected_lang == "en":
                origin = "english_equivalent"
            elif q.lower() == raw_question.lower():
                origin = "original"
            else:
                origin = "original_variant"

            # Avoid generating unnecessary Persian queries for English questions
            if not is_persian and detected_lang in {"fa"}:
                continue

            subq = str(llm_meta.get("subquestion") or default_subq)
            candidates.append(
                QueryMetadata(
                    query=q,
                    language=detected_lang,
                    origin=origin,
                    subquestion=subq,
                    provider=deps.search_provider.name,
                )
            )

        if not candidates and raw_question:
            fallback_lang, _c, _m = detect_language(raw_question)
            candidates.append(
                QueryMetadata(
                    query=raw_question,
                    language=fallback_lang,
                    origin="original",
                    subquestion=default_subq,
                    provider=deps.search_provider.name,
                )
            )

        deduped_meta = dedupe_query_metadata(candidates, max_queries=max_queries)
        planned_queries = [m.query for m in deduped_meta]
        meta_dicts = [m.model_dump() for m in deduped_meta]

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
            "subquestions": subquestions,
            "planned_queries": planned_queries,
            "query_metadata": meta_dicts,
            "quality_criteria": quality_criteria,
        }
        ev = await notify(
            deps,
            "research_planning",
            "info",
            f"Prepared research plan with {len(planned_queries)} initial queries.",
            25,
            {
                "planned_queries": planned_queries,
                "question_language": question_language,
                "query_metadata": meta_dicts,
            },
        )
        return {
            "research_plan": plan,
            "pending_queries": planned_queries,
            "pending_query_metadata": meta_dicts,
            "question_language": question_language,
            "current_stage": "research_planning",
            "progress": 25,
            "stage_history": [*state.get("stage_history", []), "research_planning"],
            "events": [*state.get("events", []), ev],
        }

    return research_planning_node
