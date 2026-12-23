"""Search node: execute bounded queries via the configured search provider."""

from __future__ import annotations

import contextlib
import time
from typing import Any

from app.agents.multilingual import classify_query_origin, detect_language, normalize_query_text
from app.agents.nodes.common import ResearchGraphDeps, notify, sanitize_error_text, should_abort
from app.agents.state import ResearchGraphState
from app.core.security import canonicalize_url, extract_registrable_domain


def make_search_node(deps: ResearchGraphDeps):
    async def search_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
        iteration = int(state.get("iteration", 0)) + 1
        max_searches = max(1, int(state.get("max_searches", 12)))
        raw_question = normalize_query_text(state.get("raw_question") or state.get("normalized_question", ""))
        question_language = str(state.get("question_language") or "") or detect_language(raw_question)[0]
        # Authoritative set of queries created during initial research planning
        initial_planned_keys = {
            normalize_query_text(str(q)).lower()
            for q in (state.get("research_plan") or {}).get("planned_queries", [])
            if str(q).strip()
        }
        executed = list(state.get("executed_queries", []))
        executed_meta = list(state.get("executed_query_metadata", []))
        executed_meta_keys = {
            normalize_query_text(str(m.get("query", ""))).lower()
            for m in executed_meta
            if isinstance(m, dict) and str(m.get("query", "")).strip()
        }
        pending_meta_map: dict[str, dict[str, Any]] = {}
        for m in state.get("pending_query_metadata", []):
            if isinstance(m, dict) and str(m.get("query", "")).strip():
                mk = normalize_query_text(str(m["query"])).lower()
                if mk not in pending_meta_map:
                    pending_meta_map[mk] = dict(m)
        executed_set = {normalize_query_text(q).lower() for q in executed}
        pending = [
            normalize_query_text(q)
            for q in state.get("pending_queries", [])
            if normalize_query_text(q) and normalize_query_text(q).lower() not in executed_set
        ]
        searches_done = int(state.get("searches_executed", 0))
        remaining = max(0, max_searches - searches_done)
        batch = pending[:remaining]
        skipped_queries = pending[remaining:]
        raw_results = list(state.get("raw_search_results", []))
        errors = list(state.get("search_errors", []))
        exec_diag: dict[str, Any] = dict(state.get("execution_diagnostics") or {})
        batch_t0 = time.monotonic()

        if not deps.search_provider.is_configured():
            reason = getattr(deps.search_provider, "reason", "") or ""
            msg = (
                f"Search provider '{deps.search_provider.name}' is not configured: {reason}"
                if reason
                else f"Search provider '{deps.search_provider.name}' is not configured."
            )
            if msg not in errors:
                errors.append(msg)
            ev = await notify(deps, "search", "warning", msg, 38, {"provider": deps.search_provider.name})
            return {
                "iteration": iteration,
                "pending_queries": [],
                "pending_query_metadata": [],
                "search_errors": errors,
                "current_stage": "search",
                "progress": 38,
                "stage_history": [*state.get("stage_history", []), "search"],
                "events": [*state.get("events", []), ev],
            }

        configured_provider = deps.search_provider.name
        new_count = 0
        duplicate_hits_skipped = 0
        batch_retry_count = 0
        batch_retry_wait_ms = 0.0
        batch_max_retry_wait_ms = 0.0
        cancelled_count = 0
        batch_actual_providers: set[str] = set()
        raw_by_canon: dict[str, dict[str, Any]] = {}
        for existing_r in raw_results:
            u = str(existing_r.get("canonical_url") or existing_r.get("url") or "").strip()
            if u:
                with contextlib.suppress(Exception):
                    u = canonicalize_url(u)
                if u not in raw_by_canon:
                    raw_by_canon[u] = existing_r
        for idx_q, query in enumerate(batch):
            if should_abort(state, deps):
                cancelled_count = len(batch) - idx_q
                prev_search = dict(exec_diag.get("search") or {})
                exec_diag["search"] = {
                    **prev_search,
                    "planned_count": len(initial_planned_keys),
                    "initial_planned_count": len(initial_planned_keys),
                    "follow_up_count": sum(1 for m in executed_meta if m.get("origin") == "follow_up"),
                    "executed_count": len(executed_meta),
                    "cancelled_count": int(prev_search.get("cancelled_count", 0)) + cancelled_count,
                    "skipped_count": len(skipped_queries),
                    "partial_execution": True,
                    "coverage_complete": False,
                }
                return {
                    "cancelled": True,
                    "status": "cancelled",
                    "current_stage": "cancelled",
                    "executed_queries": executed,
                    "executed_query_metadata": executed_meta,
                    "raw_search_results": raw_results,
                    "search_errors": errors,
                    "execution_diagnostics": exec_diag,
                }
            q_key = query.lower()
            q_meta = pending_meta_map.get(q_key, {})
            q_lang = detect_language(query)[0]
            # Authoritative follow-up signal (NEVER derived from `iteration > 1`):
            # Only a query NOT in the initial research plan AND explicitly marked by
            # `evidence_evaluation` (`source_stage == "evidence_evaluation"`) is a follow-up.
            # Initial variants and English equivalents retain their provenance across iterations.
            is_genuine_follow_up = (
                q_key not in initial_planned_keys
                and str(q_meta.get("source_stage") or "") == "evidence_evaluation"
            )
            q_origin = classify_query_origin(
                query,
                raw_question=raw_question,
                question_language=question_language,
                query_language=q_lang,
                is_follow_up=is_genuine_follow_up,
            )
            q_subq = str(q_meta.get("subquestion") or "")
            outcome = "empty"
            actual_provider = ""
            provider_attempts: list[dict[str, str]] = []
            q_t0 = time.monotonic()
            try:
                hits = await deps.search_provider.search(query, max_results=deps.search_max_results)
                batch_retry_count += int(getattr(deps.search_provider, "last_retry_count", 0) or 0)
                batch_retry_wait_ms += float(getattr(deps.search_provider, "last_retry_wait_ms", 0.0) or 0.0)
                batch_max_retry_wait_ms = max(
                    batch_max_retry_wait_ms,
                    float(getattr(deps.search_provider, "last_max_retry_wait_ms", 0.0) or 0.0),
                )
                raw_attempts = getattr(deps.search_provider, "last_attempts", None)
                if isinstance(raw_attempts, list):
                    provider_attempts = [
                        {"provider": str(a.get("provider", "")), "outcome": str(a.get("outcome", ""))}
                        for a in raw_attempts
                        if isinstance(a, dict)
                    ]
                last_used = str(getattr(deps.search_provider, "last_provider_used", "") or "")
                if hits:
                    outcome = "ok"
                    actual_provider = last_used or str(hits[0].provider or "") or configured_provider
                    batch_actual_providers.add(actual_provider)
                else:
                    outcome = "empty"
                    actual_provider = last_used
                for hit in hits:
                    hit_provider = str(hit.provider or actual_provider or configured_provider)
                    batch_actual_providers.add(hit_provider)
                    canon_u = hit.canonical_url or hit.url
                    with contextlib.suppress(Exception):
                        canon_u = canonicalize_url(canon_u)
                    attribution = {
                        "query": query,
                        "language": q_lang,
                        "origin": q_origin,
                        "provider": hit_provider,
                    }
                    if canon_u and canon_u in raw_by_canon:
                        duplicate_hits_skipped += 1
                        existing_rec = raw_by_canon[canon_u]
                        mq = list(existing_rec.get("matched_queries") or [])
                        if existing_rec.get("query_used") and not mq:
                            mq.append(str(existing_rec["query_used"]))
                        if query.lower() not in {x.lower() for x in mq}:
                            mq.append(query)
                        existing_rec["matched_queries"] = mq

                        mp = list(existing_rec.get("matched_providers") or [])
                        if existing_rec.get("provider") and not mp:
                            mp.append(str(existing_rec["provider"]))
                        if hit_provider.lower() not in {x.lower() for x in mp}:
                            mp.append(hit_provider)
                        existing_rec["matched_providers"] = mp

                        qa = list(existing_rec.get("query_attributions") or [])
                        seen_qa = {
                            (str(a.get("query", "")).lower(), str(a.get("provider", "")).lower())
                            for a in qa
                            if isinstance(a, dict)
                        }
                        if (query.lower(), hit_provider.lower()) not in seen_qa:
                            qa.append(attribution)
                        existing_rec["query_attributions"] = qa
                        continue
                    record = {
                        "title": hit.title,
                        "url": hit.url,
                        "canonical_url": canon_u,
                        "domain": hit.domain,
                        "registrable_domain": extract_registrable_domain(hit.url),
                        "provider": hit_provider,
                        "query_used": query,
                        "query_language": q_lang,
                        "query_origin": q_origin,
                        "matched_queries": [query],
                        "matched_providers": [hit_provider],
                        "query_attributions": [attribution],
                        "snippet": hit.snippet,
                    }
                    raw_results.append(record)
                    if canon_u:
                        raw_by_canon[canon_u] = record
                    new_count += 1
            except Exception as exc:
                outcome = "error"
                errors.append(f"Query '{query}' failed: {sanitize_error_text(str(exc))}")
                batch_retry_count += int(getattr(deps.search_provider, "last_retry_count", 0) or 0)
                batch_retry_wait_ms += float(getattr(deps.search_provider, "last_retry_wait_ms", 0.0) or 0.0)
                batch_max_retry_wait_ms = max(
                    batch_max_retry_wait_ms,
                    float(getattr(deps.search_provider, "last_max_retry_wait_ms", 0.0) or 0.0),
                )
                raw_attempts = getattr(deps.search_provider, "last_attempts", None)
                if isinstance(raw_attempts, list):
                    provider_attempts = [
                        {"provider": str(a.get("provider", "")), "outcome": str(a.get("outcome", ""))}
                        for a in raw_attempts
                        if isinstance(a, dict)
                    ]
            executed.append(query)
            q_dur_ms = round((time.monotonic() - q_t0) * 1000, 1)
            if q_key not in executed_meta_keys:
                executed_meta_keys.add(q_key)
                meta_provider = actual_provider if outcome == "ok" else configured_provider
                meta_entry: dict[str, Any] = {
                    "query": query,
                    "language": q_lang,
                    "origin": q_origin,
                    "subquestion": q_subq,
                    "provider": meta_provider,
                    "configured_provider": configured_provider,
                    "actual_provider": actual_provider,
                    "outcome": outcome,
                    "duration_ms": q_dur_ms,
                }
                if provider_attempts:
                    meta_entry["provider_attempts"] = provider_attempts
                executed_meta.append(meta_entry)
            searches_done += 1

        unique_reg_domains = {
            str(r.get("registrable_domain") or "") for r in raw_results if r.get("registrable_domain")
        }
        ok_queries_count = sum(1 for m in executed_meta if m.get("outcome") == "ok")
        empty_queries_count = sum(1 for m in executed_meta if m.get("outcome") == "empty")
        failed_queries_count = sum(1 for m in executed_meta if m.get("outcome") == "error")
        fallback_used_count = sum(
            1
            for m in executed_meta
            if m.get("outcome") == "ok"
            and m.get("actual_provider")
            and m.get("configured_provider")
            and m.get("actual_provider") != m.get("configured_provider")
        )
        prev_search_diag = dict(exec_diag.get("search") or {})
        prev_retry_diag = dict(exec_diag.get("retry") or {})
        follow_up_count = sum(1 for m in executed_meta if m.get("origin") == "follow_up")
        limiter = getattr(deps.search_provider, "rate_limiter", None)
        task_corr_id = str(getattr(deps.search_provider, "task_id", "") or state.get("task_id") or "")
        rate_limiter_diag: dict[str, Any] | None = None
        if limiter is not None:
            if task_corr_id and hasattr(limiter, "task_diagnostics"):
                rate_limiter_diag = limiter.task_diagnostics(task_corr_id)
            elif hasattr(limiter, "diagnostics"):
                rate_limiter_diag = limiter.diagnostics()
        total_retry_count = int(prev_search_diag.get("retry_count", 0)) + batch_retry_count
        total_retry_wait_ms = round(float(prev_search_diag.get("retry_wait_ms", 0.0)) + batch_retry_wait_ms, 2)
        max_retry_wait_ms = round(
            max(float(prev_retry_diag.get("max_retry_wait_ms", 0.0)), batch_max_retry_wait_ms),
            2,
        )
        retry_diag: dict[str, Any] = {
            "retry_count": total_retry_count,
            "retry_wait_ms": total_retry_wait_ms,
            "max_retry_wait_ms": max_retry_wait_ms,
        }
        search_diag: dict[str, Any] = {
            "planned_count": len(initial_planned_keys) + follow_up_count,
            "initial_planned_count": len(initial_planned_keys),
            "follow_up_count": follow_up_count,
            "executed_count": len(executed_meta),
            "ok_count": ok_queries_count,
            "empty_count": empty_queries_count,
            "failed_count": failed_queries_count,
            "cancelled_count": int(prev_search_diag.get("cancelled_count", 0)) + cancelled_count,
            "skipped_count": len(skipped_queries),
            "skipped_queries": skipped_queries[:20],
            "duplicate_hits_skipped": int(prev_search_diag.get("duplicate_hits_skipped", 0)) + duplicate_hits_skipped,
            "unique_canonical_urls": len(raw_by_canon),
            "unique_registrable_domains": len(unique_reg_domains),
            "fallback_used_count": fallback_used_count,
            "retry_count": total_retry_count,
            "retry_wait_ms": total_retry_wait_ms,
            "configured_provider": configured_provider,
            "actual_providers": sorted(batch_actual_providers),
            "total_duration_ms": round(float(prev_search_diag.get("total_duration_ms", 0.0)) + (time.monotonic() - batch_t0) * 1000, 1),
            "coverage_complete": len(skipped_queries) == 0 and failed_queries_count == 0,
            "partial_execution": len(skipped_queries) > 0 or (ok_queries_count > 0 and failed_queries_count > 0),
        }
        if isinstance(rate_limiter_diag, dict):
            search_diag["rate_limiter"] = rate_limiter_diag
            exec_diag["rate_limiter"] = rate_limiter_diag
        exec_diag["schema_version"] = "1.0"
        exec_diag["search"] = search_diag
        exec_diag["retry"] = retry_diag
        exec_diag["execution"] = {
            "iteration": iteration,
            "stage": "search",
            "partial": bool(search_diag["partial_execution"]),
        }
        sse_diag_envelope: dict[str, Any] = {
            "schema_version": "1.0",
            "search": search_diag,
            "retry": retry_diag,
            "execution": exec_diag["execution"],
        }
        if isinstance(rate_limiter_diag, dict):
            sse_diag_envelope["rate_limiter"] = rate_limiter_diag
        actual_providers_sorted = sorted(batch_actual_providers)
        provider_label = (
            ", ".join(actual_providers_sorted) if actual_providers_sorted else configured_provider
        )
        ev = await notify(
            deps,
            "search",
            "info" if new_count > 0 else "warning",
            f"Iteration {iteration}: executed {len(batch)} searches via {provider_label}, found {new_count} candidate results.",
            40,
            {
                "queries": batch,
                "configured_provider": configured_provider,
                "actual_providers": actual_providers_sorted,
                "new_results": new_count,
                "duplicate_hits_skipped": duplicate_hits_skipped,
                "unique_canonical_urls": len(raw_by_canon),
                "unique_registrable_domains": len(unique_reg_domains),
                "empty_queries_count": empty_queries_count,
                "skipped_count": len(skipped_queries),
                "errors_count": len(errors),
                "query_metadata": executed_meta[-len(batch) :] if batch else [],
                "execution_diagnostics": sse_diag_envelope,
            },
        )
        return {
            "iteration": iteration,
            "searches_executed": searches_done,
            "executed_queries": executed,
            "executed_query_metadata": executed_meta,
            "pending_queries": [],
            "pending_query_metadata": [],
            "raw_search_results": raw_results,
            "search_errors": errors,
            "execution_diagnostics": exec_diag,
            "current_stage": "search",
            "progress": 40,
            "stage_history": [*state.get("stage_history", []), "search"],
            "events": [*state.get("events", []), ev],
        }

    return search_node
