"""Evidence evaluation node with deterministic confidence calibration."""

from __future__ import annotations

from typing import Any

from app.agents.multilingual import (
    classify_query_origin,
    detect_language,
    normalize_query_text,
)
from app.agents.nodes.common import (
    ResearchGraphDeps,
    bounded_call_timeout,
    call_llm_json,
    get_deadline_policy,
    notify,
    remaining_budget_seconds,
    should_abort,
)
from app.agents.prompts.templates import build_evaluation_prompt, wrap_untrusted_text
from app.agents.research_quality import (
    VerificationResult,
    calibrate_confidence,
    detect_syndicated_sources,
    detect_temporal_intent,
    evaluate_source_freshness,
)
from app.agents.semantic_reasoning import evaluate_research_sufficiency
from app.agents.state import ResearchGraphState
from app.integrations.ollama.client import OllamaTimeoutError

_MAX_EVALUATED_FINDINGS = 25


def make_evidence_evaluation_node(deps: ResearchGraphDeps):
    async def evidence_evaluation_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}

        findings = list(state.get("findings", []))
        sources = list(state.get("sources", []))
        subquestions = list(state.get("subquestions", []))
        truncation_metrics: dict[str, Any] = dict(state.get("truncation_metrics") or {})
        selected_findings = findings[:_MAX_EVALUATED_FINDINGS]
        omitted_findings_count = max(0, len(findings) - len(selected_findings))
        truncation_metrics["evidence_evaluation"] = {
            "stage": "evidence_evaluation",
            "eligible_count": len(findings),
            "selected_count": len(selected_findings),
            "omitted_count": omitted_findings_count,
            "limit": _MAX_EVALUATED_FINDINGS,
        }
        if not findings:
            limitations = list(state.get("limitations", []))
            if "No verified external evidence could be collected for this question." not in limitations:
                limitations.append("No verified external evidence could be collected for this question.")
            breakdown = calibrate_confidence(
                findings=[],
                verification_results=[],
                sources=[dict(s) for s in sources],
                subquestions_count=len(subquestions),
                unanswered_subquestions=len(subquestions),
                extraction_failures_count=len(state.get("extraction_failures", [])),
                truncated_sources_count=int(state.get("truncated_sources_count", 0)),
            )
            sufficiency_empty = evaluate_research_sufficiency(
                subquestions_count=len(subquestions),
                gaps_count=len(subquestions),
                supported_count=0,
                partial_count=0,
                contradicted_count=0,
                independent_domains=0,
                confidence_level=breakdown.level,
                has_search_errors=bool(state.get("search_errors")),
                provider_configured=deps.search_provider.is_configured(),
                search_exhausted=int(state.get("searches_executed", 0)) >= max(1, int(state.get("max_searches", 12))),
                max_iterations_reached=int(state.get("iteration", 0)) >= max(1, int(state.get("max_iterations", 2))),
                semantic_status=str((state.get("semantic_reasoning_summary") or {}).get("status") or ""),
            )
            ev = await notify(
                deps,
                "evidence_evaluation",
                "warning",
                f"Evidence insufficient: no verified findings extracted ({breakdown.explanation}).",
                72,
            )
            return {
                "confidence_level": breakdown.level,
                "confidence_score": breakdown.score,
                "confidence_breakdown": breakdown.model_dump(),
                "research_sufficiency": sufficiency_empty,
                "truncation_metrics": truncation_metrics,
                "contradictions": list(state.get("contradictions", [])),
                "gaps": subquestions,
                "limitations": limitations,
                "current_stage": "evidence_evaluation",
                "progress": 72,
                "stage_history": [*state.get("stage_history", []), "evidence_evaluation"],
                "events": [*state.get("events", []), ev],
            }

        findings_block = wrap_untrusted_text(
            "EXTRACTED_FINDINGS",
            "\n".join(
                (
                    f"- [{f.get('claim_type')}/{f.get('verification_status', 'unverifiable')}] "
                    f"({float(f.get('confidence', 0.5)):.2f}) {f.get('claim')} [source: {f.get('source_url')}]"
                )
                for f in selected_findings
            ),
        )
        safe_errors = (
            [wrap_untrusted_text("SEARCH_ERRORS", "\n".join(state.get("search_errors", [])))]
            if state.get("search_errors")
            else []
        )
        prompt = build_evaluation_prompt(
            state["normalized_question"],
            subquestions,
            findings_block,
            safe_errors,
        )
        policy = get_deadline_policy(deps)
        eval_budget_note: str | None = None
        eval_timeout = bounded_call_timeout(deps, reserve_s=policy.finalization_reserve_s)
        if eval_timeout == 0.0:
            rem_now = remaining_budget_seconds(deps)
            data: dict[str, Any] = {}
            eval_budget_note = (
                f"LLM evidence evaluation was skipped ({max(0, int(rem_now or 0))}s left) to "
                "reserve time for synthesis and final report generation; deterministic calibration was preserved."
            )
        else:
            try:
                data = await call_llm_json(
                    deps,
                    state["model_name"],
                    prompt,
                    reserve_s=policy.finalization_reserve_s,
                )
            except (TimeoutError, OllamaTimeoutError):
                rem_now = remaining_budget_seconds(deps)
                data = {}
                eval_budget_note = (
                    f"LLM evidence evaluation timed out ({max(0, int(rem_now or 0))}s left); "
                    "deterministic confidence calibration and collected findings were preserved."
                )

        contradictions = list(state.get("contradictions", []))
        for c in data.get("contradictions", []):
            cs = str(c).strip()
            if cs and cs not in contradictions:
                contradictions.append(cs)
        gaps = [str(g).strip() for g in data.get("gaps", []) if str(g).strip()]
        limitations = [str(lim).strip() for lim in data.get("limitations", []) if str(lim).strip()]
        if eval_budget_note and eval_budget_note not in limitations:
            limitations.append(eval_budget_note)
        for err in state.get("search_errors", []):
            if err not in limitations:
                limitations.append(err)
        for ext_err in state.get("extraction_failures", []):
            if ext_err not in limitations:
                limitations.append(ext_err)
        if int(state.get("truncated_sources_count", 0)) > 0:
            trunc_msg = (
                f"{int(state.get('truncated_sources_count', 0))} source(s) were truncated due to chunk limits."
            )
            if trunc_msg not in limitations:
                limitations.append(trunc_msg)

        # Deterministic confidence calibration OVERRIDES raw LLM confidence numbers
        ver_results = [VerificationResult.model_validate(v) for v in state.get("verification_results", [])]
        temporal_intent = detect_temporal_intent(state.get("normalized_question", ""))
        requires_freshness = temporal_intent in {"current", "recent"}
        source_freshness = [
            evaluate_source_freshness(
                s.get("published_date"),
                temporal_intent=temporal_intent,
            )
            for s in sources
        ]
        freshness_summary = {
            "temporal_intent": temporal_intent,
            "fresh_count": sum(1 for f in source_freshness if f["status"] == "fresh"),
            "stale_count": sum(1 for f in source_freshness if f["status"] == "stale"),
            "unknown_count": sum(1 for f in source_freshness if f["status"] == "unknown"),
        }
        source_independence_summary = detect_syndicated_sources([dict(s) for s in sources])
        breakdown = calibrate_confidence(
            findings=[dict(f) for f in findings],
            verification_results=ver_results,
            sources=[dict(s) for s in sources],
            subquestions_count=len(subquestions),
            unanswered_subquestions=min(len(subquestions), len(gaps)),
            contradictions_count=len(contradictions),
            extraction_failures_count=len(state.get("extraction_failures", [])),
            truncated_sources_count=int(state.get("truncated_sources_count", 0)),
            requires_freshness=requires_freshness,
            temporal_intent=temporal_intent,
        )

        raw_question = normalize_query_text(state.get("raw_question") or state.get("normalized_question", ""))
        question_language = str(state.get("question_language") or "") or detect_language(raw_question)[0]
        initial_planned_keys = {
            normalize_query_text(str(q)).lower()
            for q in (state.get("research_plan") or {}).get("planned_queries", [])
            if str(q).strip()
        }
        follow_up: list[str] = []
        follow_up_meta: list[dict[str, Any]] = []
        seen_fu: set[str] = set()
        for raw_q in data.get("follow_up_queries", []):
            q = normalize_query_text(str(raw_q))
            if not q or q.lower() in seen_fu:
                continue
            seen_fu.add(q.lower())
            q_lang = detect_language(q)[0]
            # Only queries NOT already in the initial research plan are genuine follow-ups
            is_new_follow_up = q.lower() not in initial_planned_keys
            origin = classify_query_origin(
                q,
                raw_question=raw_question,
                question_language=question_language,
                query_language=q_lang,
                is_follow_up=is_new_follow_up,
            )
            follow_up.append(q)
            follow_up_meta.append(
                {
                    "query": q,
                    "language": q_lang,
                    "origin": origin,
                    "source_stage": "evidence_evaluation" if is_new_follow_up else "research_planning",
                    "subquestion": "",
                    "provider": deps.search_provider.name,
                }
            )
            if len(follow_up) >= 3:
                break
        needs_more = bool(data.get("needs_more_research", False)) or (bool(gaps) and len(findings) < 3)
        c_groups = list(state.get("contradiction_groups") or [])
        unresolved_groups = sum(
            1 for g in c_groups if isinstance(g, dict) and g.get("resolution_status") == "unresolved"
        )
        apparent_diffs = sum(
            1
            for g in c_groups
            if isinstance(g, dict) and g.get("resolution_status") == "apparent_context_difference"
        )
        sem_summary = dict(state.get("semantic_reasoning_summary") or {})
        unverifiable_count = sum(
            1 for f in findings if f.get("verification_status") == "unverifiable"
        )
        sufficiency = evaluate_research_sufficiency(
            subquestions_count=len(subquestions),
            gaps_count=len(gaps),
            supported_count=breakdown.supported_claims,
            partial_count=breakdown.partial_claims,
            contradicted_count=breakdown.contradicted_claims,
            independent_domains=breakdown.independent_domains,
            confidence_level=breakdown.level,
            stale_count=int(freshness_summary["stale_count"]),
            fresh_count=int(freshness_summary["fresh_count"]),
            temporal_intent=temporal_intent,
            has_search_errors=bool(state.get("search_errors")),
            unresolved_contradiction_groups=unresolved_groups,
            apparent_context_differences=apparent_diffs,
            provider_configured=deps.search_provider.is_configured(),
            search_exhausted=int(state.get("searches_executed", 0)) >= max(1, int(state.get("max_searches", 12))),
            max_iterations_reached=int(state.get("iteration", 0)) >= max(1, int(state.get("max_iterations", 2))),
            semantic_status=str(sem_summary.get("status") or ""),
            unverifiable_count=unverifiable_count,
        )

        ev = await notify(
            deps,
            "evidence_evaluation",
            "info",
            f"Calibrated evidence: {breakdown.explanation}, contradictions={len(contradictions)}, gaps={len(gaps)}.",
            72,
            {
                "confidence_level": breakdown.level,
                "confidence_score": breakdown.score,
                "needs_more": needs_more,
            },
        )
        return {
            "contradictions": contradictions,
            "gaps": gaps,
            "limitations": limitations,
            "confidence_level": breakdown.level,
            "confidence_score": breakdown.score,
            "confidence_breakdown": breakdown.model_dump(),
            "freshness_summary": freshness_summary,
            "source_independence_summary": source_independence_summary,
            "research_sufficiency": sufficiency,
            "truncation_metrics": truncation_metrics,
            "pending_queries": follow_up,
            "pending_query_metadata": follow_up_meta,
            "needs_more_research": needs_more,
            "current_stage": "evidence_evaluation",
            "progress": 72,
            "stage_history": [*state.get("stage_history", []), "evidence_evaluation"],
            "events": [*state.get("events", []), ev],
        }

    return evidence_evaluation_node
