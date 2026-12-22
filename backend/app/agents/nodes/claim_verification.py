"""Dedicated claim-verification node validating findings against extracted source evidence."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import ResearchGraphDeps, notify, should_abort, stable_id
from app.agents.research_quality import _is_excerpt_verified, verify_claim_against_evidence
from app.agents.semantic_reasoning import (
    SemanticReasoningEngine,
    build_contradiction_groups,
)
from app.agents.state import ExtractedFinding, ResearchGraphState


def _select_linked_evidence(
    finding: dict[str, Any],
    result: Any,
    evidence_items: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve the single primary verified/linked evidence record for a finding (strict ID match)."""
    ev_by_id = {
        str(e.get("evidence_id")): e
        for e in evidence_items
        if isinstance(e, dict) and str(e.get("evidence_id") or "").strip()
    }
    candidate_ids: list[str] = [
        *list(getattr(result, "supporting_evidence_ids", []) or []),
        *list(getattr(result, "contradicting_evidence_ids", []) or []),
        *list(finding.get("evidence_ids") or []),
    ]
    for eid in candidate_ids:
        ev = ev_by_id.get(str(eid))
        if ev is not None:
            return ev
    cited_url = str(finding.get("source_url") or "").strip()
    if cited_url:
        for ev in evidence_items:
            if not isinstance(ev, dict):
                continue
            if cited_url in {
                str(ev.get("source_url") or ""),
                str(ev.get("canonical_url") or ""),
                str(ev.get("final_url") or ""),
            }:
                return ev
    return None


def _derive_semantic_status(
    *,
    enabled: bool,
    eligible_pairs: int,
    llm_assessed_count: int,
    cache_hits: int,
    fallback_count: int,
    timeout_failures: int,
    connection_failures: int,
    invalid_response_failures: int,
    span_validation_failures: int,
    llm_attempted_count: int,
) -> str:
    if not enabled:
        return "disabled"
    if eligible_pairs == 0:
        return "not_needed"
    total_validated = llm_assessed_count + cache_hits
    if total_validated == 0 and fallback_count > 0:
        if connection_failures > 0 and connection_failures == fallback_count:
            return "unavailable"
        if (timeout_failures + connection_failures + invalid_response_failures + span_validation_failures) == fallback_count:
            return "failed"
        return "completed_with_fallbacks"
    if total_validated > 0 and fallback_count > 0:
        return "completed_with_fallbacks"
    if total_validated > 0 and (llm_attempted_count + cache_hits) < eligible_pairs:
        return "partially_completed"
    if total_validated > 0:
        return "completed"
    return "not_needed"


def make_claim_verification_node(deps: ResearchGraphDeps):
    async def claim_verification_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}

        findings: list[ExtractedFinding] = [dict(f) for f in state.get("findings", [])]  # type: ignore[misc]
        evidence_items = [dict(e) for e in state.get("evidence_items", [])]

        semantic_enabled = bool(deps.semantic_engine is not None or deps.semantic_reasoning_enabled)
        model_name = str(state.get("model_name") or "").strip()
        engine: SemanticReasoningEngine | None = None
        if deps.semantic_engine is not None:
            engine = deps.semantic_engine
        elif deps.semantic_reasoning_enabled and model_name:
            engine = SemanticReasoningEngine(
                ollama=deps.ollama,
                model_name=model_name,
                timeout_seconds=deps.semantic_reasoning_timeout_seconds,
            )

        if not findings:
            ev = await notify(
                deps,
                "claim_verification",
                "warning",
                "No candidate findings to verify.",
                68,
            )
            return {
                "verification_results": [],
                "semantic_reasoning_summary": {
                    "status": "disabled" if not semantic_enabled else "not_needed",
                    "enabled": semantic_enabled,
                    "mode": "hybrid_llm" if semantic_enabled else "disabled",
                    "model_name": model_name if semantic_enabled else None,
                    "eligible_pairs": 0,
                    "skipped_pairs": 0,
                    "hard_constraint_rejected": 0,
                    "unverified_excerpt_skips": 0,
                    "llm_attempted_count": 0,
                    "llm_assessed_count": 0,
                    "cache_hits": 0,
                    "cache_misses": 0,
                    "fallback_count": 0,
                    "timeout_failures": 0,
                    "connection_failures": 0,
                    "invalid_response_failures": 0,
                    "span_validation_failures": 0,
                    "hard_constraint_enforced_count": 0,
                    "pairs_assessed": 0,
                    "unresolved_count": 0,
                    "contradiction_groups_count": 0,
                    "assessments": [],
                },
                "current_stage": "claim_verification",
                "progress": 68,
                "stage_history": [*state.get("stage_history", []), "claim_verification"],
                "events": [*state.get("events", []), ev],
            }

        results_dump: list[dict[str, Any]] = []
        contradictions = list(state.get("contradictions", []))
        counts: dict[str, int] = {
            "supported": 0,
            "partially_supported": 0,
            "unsupported": 0,
            "contradicted": 0,
            "unverifiable": 0,
        }

        # Real execution-derived accounting counters
        eligible_pairs = 0
        skipped_pairs = 0
        hard_constraint_rejected = 0
        unverified_excerpt_skips = 0
        llm_attempted_count = 0
        llm_assessed_count = 0
        cache_hits = 0
        cache_misses = 0
        fallback_count = 0
        timeout_failures = 0
        connection_failures = 0
        invalid_response_failures = 0
        span_validation_failures = 0
        hard_constraint_enforced_count = 0
        unresolved_count = 0
        assessments_log: list[dict[str, Any]] = []
        max_pairs = max(1, int(deps.semantic_reasoning_max_pairs))
        claim_language = str(state.get("question_language") or "unknown")

        for idx, finding in enumerate(findings, start=1):
            if should_abort(state, deps):
                return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}

            claim_text = str(finding.get("claim", "")).strip()
            claim_id = str(finding.get("finding_id") or stable_id("fnd", str(idx), claim_text[:64]))
            finding["finding_id"] = claim_id
            result = verify_claim_against_evidence(
                claim_id=claim_id,
                claim=claim_text,
                evidence_items=evidence_items,
                cited_source_url=str(finding.get("source_url", "")),
            )

            # Decide whether to invoke SemanticReasoningEngine on this claim/evidence pair
            linked_ev = _select_linked_evidence(dict(finding), result, evidence_items)
            if engine is not None and semantic_enabled:
                if linked_ev is None:
                    skipped_pairs += 1
                elif not _is_excerpt_verified(linked_ev):
                    unverified_excerpt_skips += 1
                    skipped_pairs += 1
                elif (
                    not str(linked_ev.get("exact_excerpt") or linked_ev.get("statement") or "").strip()
                    or eligible_pairs >= max_pairs
                ):
                    skipped_pairs += 1
                else:
                    eligible_pairs += 1
                    assessment = await engine.assess_pair(
                        claim_id=claim_id,
                        claim_text=claim_text,
                        evidence_record=linked_ev,
                        claim_language=claim_language,
                        use_llm=True,
                    )
                    if assessment.assessment_source == "hybrid_llm_validated":
                        if assessment.cache_hit:
                            cache_hits += 1
                        else:
                            llm_attempted_count += 1
                            cache_misses += 1
                            llm_assessed_count += 1
                        if assessment.fallback_reason == "hard_constraint_enforced":
                            hard_constraint_enforced_count += 1
                            hard_constraint_rejected += 1
                    elif assessment.assessment_source == "deterministic_fallback":
                        llm_attempted_count += 1
                        cache_misses += 1
                        fallback_count += 1
                        fr = assessment.fallback_reason or ""
                        if fr == "timeout":
                            timeout_failures += 1
                        elif fr == "connection_error":
                            connection_failures += 1
                        elif fr == "span_validation_failed":
                            span_validation_failures += 1
                        elif fr == "invalid_json_or_schema":
                            invalid_response_failures += 1

                    # Map validated semantic assessment conservatively onto claim verification result
                    if assessment.relationship in {"unverifiable", "insufficient_evidence", "irrelevant", "scope_mismatch", "temporal_mismatch"}:
                        unresolved_count += 1
                    if assessment.assessment_source == "hybrid_llm_validated":
                        det_hard = result.verification_status in {"contradicted", "unsupported"}
                        if assessment.relationship == "contradicted":
                            result.verification_status = "contradicted"
                            result.rationale = f"{result.rationale} [semantic: {assessment.explanation}]".strip()
                        elif not det_hard:
                            if assessment.relationship == "supported":
                                result.verification_status = (
                                    "supported" if assessment.span_verified else "partially_supported"
                                )
                                result.rationale = f"{result.rationale} [semantic: {assessment.explanation}]".strip()
                            elif assessment.relationship == "partially_supported":
                                result.verification_status = "partially_supported"
                                result.rationale = f"{result.rationale} [semantic: {assessment.explanation}]".strip()
                            elif assessment.relationship == "unverifiable":
                                result.verification_status = "unverifiable"
                                result.rationale = f"{result.rationale} [semantic: {assessment.explanation}]".strip()

                    rec = assessment.model_dump()
                    rec["source_id"] = str(linked_ev.get("source_id") or "")
                    rec["source_url"] = str(linked_ev.get("source_url") or finding.get("source_url") or "")
                    finding["semantic_assessment"] = rec  # type: ignore[typeddict-unknown-key]
                    if len(assessments_log) < 40:
                        assessments_log.append(rec)
            else:
                skipped_pairs += 1

            finding["verification_status"] = result.verification_status
            finding["verification_rationale"] = result.rationale
            if result.verification_status == "contradicted":
                finding["contradicts_other"] = True
                note = f"Contradicted claim '{claim_text[:120]}' ({result.rationale})"
                if note not in contradictions:
                    contradictions.append(note)
            counts[result.verification_status] = counts.get(result.verification_status, 0) + 1
            results_dump.append(result.model_dump())

        contradiction_groups = build_contradiction_groups([dict(f) for f in findings])
        sem_status = _derive_semantic_status(
            enabled=semantic_enabled,
            eligible_pairs=eligible_pairs,
            llm_assessed_count=llm_assessed_count,
            cache_hits=cache_hits,
            fallback_count=fallback_count,
            timeout_failures=timeout_failures,
            connection_failures=connection_failures,
            invalid_response_failures=invalid_response_failures,
            span_validation_failures=span_validation_failures,
            llm_attempted_count=llm_attempted_count,
        )
        semantic_summary: dict[str, Any] = {
            "status": sem_status,
            "enabled": semantic_enabled,
            "mode": "hybrid_llm" if semantic_enabled else "disabled",
            "model_name": model_name if semantic_enabled else None,
            "eligible_pairs": eligible_pairs,
            "skipped_pairs": skipped_pairs,
            "hard_constraint_rejected": hard_constraint_rejected,
            "unverified_excerpt_skips": unverified_excerpt_skips,
            "llm_attempted_count": llm_attempted_count,
            "llm_assessed_count": llm_assessed_count,
            "cache_hits": cache_hits,
            "cache_misses": cache_misses,
            "fallback_count": fallback_count,
            "timeout_failures": timeout_failures,
            "connection_failures": connection_failures,
            "invalid_response_failures": invalid_response_failures,
            "span_validation_failures": span_validation_failures,
            "hard_constraint_enforced_count": hard_constraint_enforced_count,
            "pairs_assessed": len(assessments_log) if semantic_enabled else 0,
            "unresolved_count": unresolved_count,
            "contradiction_groups_count": len(contradiction_groups),
            "assessments": assessments_log,
        }

        ev = await notify(
            deps,
            "claim_verification",
            "info" if counts["supported"] > 0 else "warning",
            (
                f"Verified {len(findings)} claim(s): "
                f"supported={counts['supported']}, partial={counts['partially_supported']}, "
                f"unsupported={counts['unsupported']}, contradicted={counts['contradicted']}, "
                f"unverifiable={counts['unverifiable']} | semantic={sem_status} "
                f"(llm={llm_assessed_count}, cache={cache_hits}, fallback={fallback_count})."
            ),
            68,
            {**counts, "semantic_status": sem_status},
        )
        return {
            "findings": findings,
            "verification_results": results_dump,
            "contradictions": contradictions,
            "contradiction_groups": contradiction_groups,
            "semantic_reasoning_summary": semantic_summary,
            "current_stage": "claim_verification",
            "progress": 68,
            "stage_history": [*state.get("stage_history", []), "claim_verification"],
            "events": [*state.get("events", []), ev],
        }

    return claim_verification_node
