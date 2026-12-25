"""Dedicated claim-verification node with multi-evidence semantic reasoning & cross-source aggregation."""

from __future__ import annotations

from typing import Any

from app.agents.nodes.common import (
    ResearchGraphDeps,
    get_deadline_policy,
    notify,
    remaining_budget_seconds,
    should_abort,
    stable_id,
)
from app.agents.research_quality import _is_excerpt_verified, verify_claim_against_evidence
from app.agents.semantic_reasoning import (
    SemanticReasoningEngine,
    aggregate_claim_assessments,
    build_contradiction_groups,
)
from app.agents.state import ExtractedFinding, ResearchGraphState

# Explicit presentation storage cap (independent from exact execution counters).
_MAX_STORED_ASSESSMENTS = 50


def _resolve_linked_evidence_pairs(
    finding: dict[str, Any],
    result: Any,
    evidence_items: list[dict[str, Any]],
) -> list[tuple[dict[str, Any], str]]:
    """Resolve ALL deterministically linked evidence items for one finding.

    Priority order (stable within each tier):
    1. Explicit `contradicting_evidence_ids` (role: `contradicting`)
    2. Explicit `supporting_evidence_ids` (role: `supporting`)
    3. Explicit `finding.evidence_ids` (role: `linked`)
    4. Strict exact URL match ONLY when zero explicit IDs resolved (role: `url_matched`)
    Deduplicates by stable `evidence_id`.
    """
    ev_by_id: dict[str, dict[str, Any]] = {}
    for e in evidence_items:
        if isinstance(e, dict):
            eid = str(e.get("evidence_id") or "").strip()
            if eid and eid not in ev_by_id:
                ev_by_id[eid] = e

    resolved: list[tuple[dict[str, Any], str]] = []
    seen_ids: set[str] = set()

    def _add_ids(ids: Any, role: str) -> None:
        for raw_id in list(ids or []):
            eid = str(raw_id or "").strip()
            if not eid or eid in seen_ids:
                continue
            ev = ev_by_id.get(eid)
            if ev is not None:
                seen_ids.add(eid)
                resolved.append((ev, role))

    _add_ids(getattr(result, "contradicting_evidence_ids", []), "contradicting")
    _add_ids(getattr(result, "supporting_evidence_ids", []), "supporting")
    _add_ids(finding.get("evidence_ids", []), "linked")

    if not resolved:
        cited_url = str(finding.get("source_url") or "").strip()
        if cited_url:
            for ev in evidence_items:
                if not isinstance(ev, dict):
                    continue
                eid = str(ev.get("evidence_id") or "").strip()
                if not eid or eid in seen_ids:
                    continue
                if cited_url in {
                    str(ev.get("source_url") or ""),
                    str(ev.get("canonical_url") or ""),
                    str(ev.get("final_url") or ""),
                }:
                    seen_ids.add(eid)
                    resolved.append((ev, "url_matched"))

    return resolved


def _resolve_semantic_readiness(
    deps: ResearchGraphDeps,
    model_name: str,
) -> tuple[bool, str, SemanticReasoningEngine | None]:
    """Determine `(enabled, readiness_state, engine)` without invoking any LLM request."""
    enabled = bool(deps.semantic_engine is not None or deps.semantic_reasoning_enabled)
    if not enabled:
        return False, "disabled", None
    if deps.semantic_engine is not None:
        return True, "ready", deps.semantic_engine
    if not model_name:
        return True, "missing_model_name", None
    if deps.ollama is None:
        return True, "missing_client", None
    return (
        True,
        "ready",
        SemanticReasoningEngine(
            ollama=deps.ollama,
            model_name=model_name,
            timeout_seconds=deps.semantic_reasoning_timeout_seconds,
        ),
    )


def _derive_semantic_status(
    *,
    enabled: bool,
    readiness: str,
    eligible_pairs: int,
    pairs_assessed: int,
    budget_skipped_pairs: int,
    llm_assessed_count: int,
    cache_hits: int,
    fallback_count: int,
    timeout_failures: int,
    connection_failures: int,
    connect_timeout_failures: int,
    http_client_failures: int,
    http_server_failures: int,
    invalid_response_failures: int,
    span_validation_failures: int,
    unexpected_provider_failures: int,
    llm_attempted_count: int,
) -> str:
    if not enabled:
        return "disabled"
    if readiness in {"missing_model_name", "missing_client"}:
        return "unavailable"
    if eligible_pairs == 0:
        return "not_needed"
    total_validated = llm_assessed_count + cache_hits
    if total_validated == 0 and fallback_count > 0:
        unavail_count = connection_failures + connect_timeout_failures
        if unavail_count > 0 and unavail_count == fallback_count:
            return "unavailable"
        if (
            timeout_failures
            + connection_failures
            + http_client_failures
            + http_server_failures
            + invalid_response_failures
            + span_validation_failures
            + unexpected_provider_failures
        ) == fallback_count:
            return "failed"
        return "completed_with_fallbacks"
    if total_validated > 0 and fallback_count > 0:
        return "completed_with_fallbacks"
    if budget_skipped_pairs > 0 or (total_validated > 0 and pairs_assessed < eligible_pairs):
        return "partially_completed"
    if total_validated > 0:
        return "completed"
    return "ready"


def _empty_summary(
    *,
    enabled: bool,
    readiness: str,
    model_name: str,
) -> dict[str, Any]:
    if not enabled:
        status = "disabled"
    elif readiness in {"missing_model_name", "missing_client"}:
        status = "unavailable"
    else:
        status = "not_needed"
    return {
        "status": status,
        "readiness": readiness,
        "enabled": enabled,
        "mode": "hybrid_llm" if enabled else "disabled",
        "model_name": (model_name or None) if enabled else None,
        "eligible_pairs": 0,
        "pairs_assessed": 0,
        "pairs_skipped": 0,
        "skipped_pairs": 0,
        "budget_skipped_pairs": 0,
        "incomplete_claims": [],
        "hard_constraint_rejected": 0,
        "unverified_excerpt_skips": 0,
        "llm_attempted_count": 0,
        "llm_assessed_count": 0,
        "cache_hits": 0,
        "cache_misses": 0,
        "fallback_count": 0,
        "timeout_failures": 0,
        "connect_timeout_failures": 0,
        "read_timeout_failures": 0,
        "write_timeout_failures": 0,
        "pool_timeout_failures": 0,
        "connection_failures": 0,
        "http_client_failures": 0,
        "http_server_failures": 0,
        "invalid_response_failures": 0,
        "span_validation_failures": 0,
        "unexpected_provider_failures": 0,
        "hard_constraint_enforced_count": 0,
        "unresolved_count": 0,
        "contradiction_groups_count": 0,
        "assessments_total_count": 0,
        "assessments_stored_count": 0,
        "assessments_omitted_count": 0,
        "assessments_storage_limit": _MAX_STORED_ASSESSMENTS,
        "max_pairs_budget": 1,
        "claim_aggregations": [],
        "assessments": [],
    }


def make_claim_verification_node(deps: ResearchGraphDeps):
    async def claim_verification_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}

        findings: list[ExtractedFinding] = [dict(f) for f in state.get("findings", [])]  # type: ignore[misc]
        evidence_items = [dict(e) for e in state.get("evidence_items", [])]
        model_name = str(state.get("model_name") or "").strip()
        semantic_enabled, readiness, engine = _resolve_semantic_readiness(deps, model_name)
        max_pairs = max(1, int(deps.semantic_reasoning_max_pairs))

        if not findings:
            ev = await notify(
                deps,
                "claim_verification",
                "warning",
                "No candidate findings to verify.",
                68,
            )
            summary = _empty_summary(enabled=semantic_enabled, readiness=readiness, model_name=model_name)
            summary["max_pairs_budget"] = max_pairs
            return {
                "verification_results": [],
                "semantic_reasoning_summary": summary,
                "current_stage": "claim_verification",
                "progress": 68,
                "stage_history": [*state.get("stage_history", []), "claim_verification"],
                "events": [*state.get("events", []), ev],
            }

        # Step 1: Run deterministic claim verification and gather ALL linked evidence pairs
        det_results: list[Any] = []
        per_finding_eligible: list[list[tuple[dict[str, Any], str]]] = []
        per_finding_total_linked: list[int] = []
        per_finding_unverified_skips: list[int] = []
        per_finding_budget_skips: list[int] = [0] * len(findings)

        unverified_excerpt_skips = 0
        eligible_pairs = 0

        for idx, finding in enumerate(findings, start=1):
            claim_text = str(finding.get("claim", "")).strip()
            claim_id = str(finding.get("finding_id") or stable_id("fnd", str(idx), claim_text[:64]))
            finding["finding_id"] = claim_id
            result = verify_claim_against_evidence(
                claim_id=claim_id,
                claim=claim_text,
                evidence_items=evidence_items,
                cited_source_url=str(finding.get("source_url", "")),
            )
            det_results.append(result)

            linked = _resolve_linked_evidence_pairs(dict(finding), result, evidence_items)
            per_finding_total_linked.append(len(linked))
            eligible_for_finding: list[tuple[dict[str, Any], str]] = []
            unv_for_finding = 0
            for ev_item, role in linked:
                if not _is_excerpt_verified(ev_item):
                    unv_for_finding += 1
                    unverified_excerpt_skips += 1
                    continue
                if not str(ev_item.get("exact_excerpt") or ev_item.get("statement") or "").strip():
                    continue
                eligible_for_finding.append((ev_item, role))
            per_finding_unverified_skips.append(unv_for_finding)
            per_finding_eligible.append(eligible_for_finding)
            eligible_pairs += len(eligible_for_finding)

        # Step 2: Fair round-robin scheduling across findings within global `max_pairs` budget
        scheduled: list[tuple[int, dict[str, Any], str]] = []
        budget_skipped_pairs = 0
        if engine is not None and semantic_enabled and readiness == "ready":
            max_depth = max((len(lst) for lst in per_finding_eligible), default=0)
            for depth in range(max_depth):
                for f_idx, lst in enumerate(per_finding_eligible):
                    if depth >= len(lst):
                        continue
                    if len(scheduled) < max_pairs:
                        ev_item, role = lst[depth]
                        scheduled.append((f_idx, ev_item, role))
                    else:
                        per_finding_budget_skips[f_idx] += 1
                        budget_skipped_pairs += 1

        # Step 3: Execute real SemanticReasoningEngine assessments with independent counters
        pairs_assessed = 0
        hard_constraint_rejected = 0
        llm_attempted_count = 0
        llm_assessed_count = 0
        cache_hits = 0
        cache_misses = 0
        fallback_count = 0
        timeout_failures = 0
        connect_timeout_failures = 0
        read_timeout_failures = 0
        write_timeout_failures = 0
        pool_timeout_failures = 0
        connection_failures = 0
        http_client_failures = 0
        http_server_failures = 0
        invalid_response_failures = 0
        span_validation_failures = 0
        unexpected_provider_failures = 0
        hard_constraint_enforced_count = 0
        unresolved_count = 0
        stored_assessments: list[dict[str, Any]] = []
        per_finding_assessments: list[list[dict[str, Any]]] = [[] for _ in findings]
        claim_language = str(state.get("question_language") or "unknown")

        policy = get_deadline_policy(deps)
        for f_idx, linked_ev, link_role in scheduled:
            if should_abort(state, deps):
                return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
            rem_s = remaining_budget_seconds(deps)
            if rem_s is not None and rem_s < policy.optional_analysis_reserve_s:
                per_finding_budget_skips[f_idx] += 1
                budget_skipped_pairs += 1
                continue
            assert engine is not None  # guaranteed when `scheduled` is non-empty
            finding = findings[f_idx]
            claim_id = str(finding["finding_id"])
            claim_text = str(finding.get("claim", "")).strip()

            assessment = await engine.assess_pair(
                claim_id=claim_id,
                claim_text=claim_text,
                evidence_record=linked_ev,
                claim_language=claim_language,
                use_llm=True,
            )
            pairs_assessed += 1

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
                if fr == "connect_timeout":
                    timeout_failures += 1
                    connect_timeout_failures += 1
                elif fr == "read_timeout":
                    timeout_failures += 1
                    read_timeout_failures += 1
                elif fr == "write_timeout":
                    timeout_failures += 1
                    write_timeout_failures += 1
                elif fr == "pool_timeout":
                    timeout_failures += 1
                    pool_timeout_failures += 1
                elif fr == "timeout":
                    timeout_failures += 1
                    read_timeout_failures += 1
                elif fr == "connection_error":
                    connection_failures += 1
                elif fr == "http_client_error":
                    http_client_failures += 1
                elif fr == "http_server_error":
                    http_server_failures += 1
                elif fr == "span_validation_failed":
                    span_validation_failures += 1
                elif fr in {"invalid_json", "invalid_schema", "empty_response", "invalid_json_or_schema"}:
                    invalid_response_failures += 1
                else:
                    unexpected_provider_failures += 1

            if assessment.relationship in {
                "unverifiable",
                "insufficient_evidence",
                "irrelevant",
                "scope_mismatch",
                "temporal_mismatch",
            }:
                unresolved_count += 1

            rec = assessment.model_dump()
            rec["source_id"] = str(linked_ev.get("source_id") or "")
            rec["source_url"] = str(linked_ev.get("source_url") or finding.get("source_url") or "")
            rec["link_role"] = link_role
            per_finding_assessments[f_idx].append(rec)
            if len(stored_assessments) < _MAX_STORED_ASSESSMENTS:
                stored_assessments.append(rec)

        # Step 4: Build contradiction groups first so claim aggregation can reference conflict IDs
        contradiction_groups = build_contradiction_groups([dict(f) for f in findings])
        conflicts_by_claim: dict[str, list[str]] = {}
        for grp in contradiction_groups:
            if grp.get("resolution_status") == "unresolved":
                gid = str(grp.get("group_id") or "")
                for cid in grp.get("claim_ids") or []:
                    if cid and gid:
                        conflicts_by_claim.setdefault(str(cid), []).append(gid)

        # Step 5: Aggregate cross-source assessments per claim & update finding status conservatively
        results_dump: list[dict[str, Any]] = []
        contradictions = list(state.get("contradictions", []))
        counts: dict[str, int] = {
            "supported": 0,
            "partially_supported": 0,
            "unsupported": 0,
            "contradicted": 0,
            "unverifiable": 0,
        }
        claim_aggregations: list[dict[str, Any]] = []
        incomplete_claims: list[str] = []

        for f_idx, finding in enumerate(findings):
            claim_id = str(finding["finding_id"])
            claim_text = str(finding.get("claim", "")).strip()
            result = det_results[f_idx]
            pair_list = per_finding_assessments[f_idx]

            if per_finding_budget_skips[f_idx] > 0:
                incomplete_claims.append(claim_id)

            if semantic_enabled and readiness == "ready" and (pair_list or per_finding_budget_skips[f_idx] > 0):
                agg = aggregate_claim_assessments(
                    claim_id=claim_id,
                    claim_text=claim_text,
                    pair_assessments=pair_list,
                    total_linked_pairs=per_finding_total_linked[f_idx],
                    skipped_unverified_count=per_finding_unverified_skips[f_idx],
                    skipped_budget_count=per_finding_budget_skips[f_idx],
                    unresolved_conflict_ids=conflicts_by_claim.get(claim_id, []),
                )
                claim_aggregations.append(agg)
                finding["semantic_aggregation"] = agg  # type: ignore[typeddict-unknown-key]
                if pair_list:
                    finding["semantic_assessment"] = pair_list[0]  # type: ignore[typeddict-unknown-key]

                # Apply conservative mapping only when at least one validated LLM assessment ran
                has_validated = any(a.get("assessment_source") == "hybrid_llm_validated" for a in pair_list)
                if has_validated:
                    det_hard = result.verification_status in {"contradicted", "unsupported"}
                    agg_status = agg["aggregated_status"]
                    if agg_status == "contradicted":
                        result.verification_status = "contradicted"
                        result.rationale = f"{result.rationale} [semantic: {agg['aggregation_reason']}]".strip()
                    elif agg_status == "contested":
                        finding["contradicts_other"] = True
                        if not det_hard:
                            result.verification_status = "partially_supported"
                        result.rationale = f"{result.rationale} [semantic: contested — {agg['aggregation_reason']}]".strip()
                    elif not det_hard:
                        if agg_status == "supported":
                            all_spans_ok = all(bool(a.get("span_verified")) for a in pair_list if a.get("relationship") == "supported")
                            result.verification_status = "supported" if all_spans_ok else "partially_supported"
                        elif agg_status == "partially_supported":
                            result.verification_status = "partially_supported"
                        elif agg_status in {"scope_or_temporal_difference", "unverifiable", "insufficient_evidence"}:
                            result.verification_status = "unverifiable"
                        result.rationale = f"{result.rationale} [semantic: {agg['aggregation_reason']}]".strip()

            finding["verification_status"] = result.verification_status
            finding["verification_rationale"] = result.rationale
            if result.verification_status == "contradicted":
                finding["contradicts_other"] = True
                note = f"Contradicted claim '{claim_text[:120]}' ({result.rationale})"
                if note not in contradictions:
                    contradictions.append(note)
            counts[result.verification_status] = counts.get(result.verification_status, 0) + 1
            results_dump.append(result.model_dump())

        sem_status = _derive_semantic_status(
            enabled=semantic_enabled,
            readiness=readiness,
            eligible_pairs=eligible_pairs,
            pairs_assessed=pairs_assessed,
            budget_skipped_pairs=budget_skipped_pairs,
            llm_assessed_count=llm_assessed_count,
            cache_hits=cache_hits,
            fallback_count=fallback_count,
            timeout_failures=timeout_failures,
            connection_failures=connection_failures,
            connect_timeout_failures=connect_timeout_failures,
            http_client_failures=http_client_failures,
            http_server_failures=http_server_failures,
            invalid_response_failures=invalid_response_failures,
            span_validation_failures=span_validation_failures,
            unexpected_provider_failures=unexpected_provider_failures,
            llm_attempted_count=llm_attempted_count,
        )
        total_skipped = (
            unverified_excerpt_skips + budget_skipped_pairs
            if (semantic_enabled and readiness == "ready")
            else unverified_excerpt_skips + eligible_pairs
        )
        omitted_count = max(0, pairs_assessed - len(stored_assessments))

        semantic_summary: dict[str, Any] = {
            "status": sem_status,
            "readiness": readiness,
            "enabled": semantic_enabled,
            "mode": "hybrid_llm" if semantic_enabled else "disabled",
            "model_name": (model_name or None) if semantic_enabled else None,
            "eligible_pairs": eligible_pairs,
            "pairs_assessed": pairs_assessed,
            "pairs_skipped": total_skipped,
            "skipped_pairs": total_skipped,  # backward-compatible alias
            "budget_skipped_pairs": budget_skipped_pairs,
            "incomplete_claims": incomplete_claims,
            "hard_constraint_rejected": hard_constraint_rejected,
            "unverified_excerpt_skips": unverified_excerpt_skips,
            "llm_attempted_count": llm_attempted_count,
            "llm_assessed_count": llm_assessed_count,
            "cache_hits": cache_hits,
            "cache_misses": cache_misses,
            "fallback_count": fallback_count,
            "timeout_failures": timeout_failures,
            "connect_timeout_failures": connect_timeout_failures,
            "read_timeout_failures": read_timeout_failures,
            "write_timeout_failures": write_timeout_failures,
            "pool_timeout_failures": pool_timeout_failures,
            "connection_failures": connection_failures,
            "http_client_failures": http_client_failures,
            "http_server_failures": http_server_failures,
            "invalid_response_failures": invalid_response_failures,
            "span_validation_failures": span_validation_failures,
            "unexpected_provider_failures": unexpected_provider_failures,
            "hard_constraint_enforced_count": hard_constraint_enforced_count,
            "unresolved_count": unresolved_count,
            "contradiction_groups_count": len(contradiction_groups),
            "assessments_total_count": pairs_assessed,
            "assessments_stored_count": len(stored_assessments),
            "assessments_omitted_count": omitted_count,
            "assessments_storage_limit": _MAX_STORED_ASSESSMENTS,
            "max_pairs_budget": max_pairs,
            "claim_aggregations": claim_aggregations,
            "assessments": stored_assessments,
        }

        ev = await notify(
            deps,
            "claim_verification",
            "info" if counts["supported"] > 0 else "warning",
            (
                f"Verified {len(findings)} claim(s): "
                f"supported={counts['supported']}, partial={counts['partially_supported']}, "
                f"unsupported={counts['unsupported']}, contradicted={counts['contradicted']}, "
                f"unverifiable={counts['unverifiable']} | semantic={sem_status} ({readiness}) "
                f"(assessed={pairs_assessed}/{eligible_pairs}, llm={llm_assessed_count}, "
                f"cache={cache_hits}, fallback={fallback_count}, budget_skipped={budget_skipped_pairs})."
            ),
            68,
            {**counts, "semantic_status": sem_status, "semantic_readiness": readiness},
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
