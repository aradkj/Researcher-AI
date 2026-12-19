"""Search node: execute bounded queries via the configured search provider."""

from __future__ import annotations

import contextlib
from typing import Any

from app.agents.multilingual import classify_query_origin, detect_language, normalize_query_text
from app.agents.nodes.common import ResearchGraphDeps, notify, should_abort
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
        raw_results = list(state.get("raw_search_results", []))
        errors = list(state.get("search_errors", []))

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

        new_count = 0
        duplicate_hits_skipped = 0
        seen_raw_urls: set[str] = set()
        for existing_r in raw_results:
            u = str(existing_r.get("canonical_url") or existing_r.get("url") or "").strip()
            if u:
                try:
                    seen_raw_urls.add(canonicalize_url(u))
                except Exception:
                    seen_raw_urls.add(u)
        for query in batch:
            if should_abort(state, deps):
                return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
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
            try:
                hits = await deps.search_provider.search(query, max_results=deps.search_max_results)
                outcome = "ok" if hits else "empty"
                for hit in hits:
                    canon_u = hit.canonical_url or hit.url
                    with contextlib.suppress(Exception):
                        canon_u = canonicalize_url(canon_u)
                    if canon_u and canon_u in seen_raw_urls:
                        duplicate_hits_skipped += 1
                        continue
                    if canon_u:
                        seen_raw_urls.add(canon_u)
                    raw_results.append(
                        {
                            "title": hit.title,
                            "url": hit.url,
                            "canonical_url": canon_u,
                            "domain": hit.domain,
                            "registrable_domain": extract_registrable_domain(hit.url),
                            "provider": hit.provider,
                            "query_used": query,
                            "query_language": q_lang,
                            "query_origin": q_origin,
                            "snippet": hit.snippet,
                        }
                    )
                    new_count += 1
            except Exception as exc:
                outcome = "error"
                errors.append(f"Query '{query}' failed: {exc}")
            executed.append(query)
            if q_key not in executed_meta_keys:
                executed_meta_keys.add(q_key)
                executed_meta.append(
                    {
                        "query": query,
                        "language": q_lang,
                        "origin": q_origin,
                        "subquestion": q_subq,
                        "provider": deps.search_provider.name,
                        "outcome": outcome,
                    }
                )
            searches_done += 1

        unique_reg_domains = {
            str(r.get("registrable_domain") or "") for r in raw_results if r.get("registrable_domain")
        }
        empty_queries_count = sum(1 for m in executed_meta if m.get("outcome") == "empty")
        ev = await notify(
            deps,
            "search",
            "info" if new_count > 0 else "warning",
            f"Iteration {iteration}: executed {len(batch)} searches via {deps.search_provider.name}, found {new_count} candidate results.",
            40,
            {
                "queries": batch,
                "new_results": new_count,
                "duplicate_hits_skipped": duplicate_hits_skipped,
                "unique_canonical_urls": len(seen_raw_urls),
                "unique_registrable_domains": len(unique_reg_domains),
                "empty_queries_count": empty_queries_count,
                "errors_count": len(errors),
                "query_metadata": executed_meta[-len(batch) :] if batch else [],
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
            "current_stage": "search",
            "progress": 40,
            "stage_history": [*state.get("stage_history", []), "search"],
            "events": [*state.get("events", []), ev],
        }

    return search_node
