"""Search node: execute bounded queries via the configured search provider."""

from __future__ import annotations

from typing import Any

from app.agents.multilingual import detect_language
from app.agents.nodes.common import ResearchGraphDeps, notify, should_abort
from app.agents.state import ResearchGraphState


def make_search_node(deps: ResearchGraphDeps):
    async def search_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
        iteration = int(state.get("iteration", 0)) + 1
        max_searches = max(1, int(state.get("max_searches", 12)))
        executed = list(state.get("executed_queries", []))
        executed_meta = list(state.get("executed_query_metadata", []))
        pending_meta_map: dict[str, dict[str, Any]] = {
            str(m.get("query", "")).strip().lower(): dict(m)
            for m in state.get("pending_query_metadata", [])
            if isinstance(m, dict) and str(m.get("query", "")).strip()
        }
        executed_set = {q.lower() for q in executed}
        pending = [q for q in state.get("pending_queries", []) if q.lower() not in executed_set]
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
        for query in batch:
            if should_abort(state, deps):
                return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
            q_meta = pending_meta_map.get(query.strip().lower(), {})
            q_lang = str(q_meta.get("language") or "") or detect_language(query)[0]
            q_origin = str(q_meta.get("origin") or ("follow_up" if iteration > 1 else "original_variant"))
            q_subq = str(q_meta.get("subquestion") or "")
            outcome = "empty"
            try:
                hits = await deps.search_provider.search(query, max_results=deps.search_max_results)
                outcome = "ok" if hits else "empty"
                for hit in hits:
                    raw_results.append(
                        {
                            "title": hit.title,
                            "url": hit.url,
                            "domain": hit.domain,
                            "provider": hit.provider,
                            "query_used": query,
                            "query_language": q_lang,
                            "query_origin": q_origin,
                            "snippet": hit.snippet,
                        }
                    )
                new_count += len(hits)
            except Exception as exc:
                outcome = "error"
                errors.append(f"Query '{query}' failed: {exc}")
            executed.append(query)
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

        ev = await notify(
            deps,
            "search",
            "info" if new_count > 0 else "warning",
            f"Iteration {iteration}: executed {len(batch)} searches via {deps.search_provider.name}, found {new_count} candidate results.",
            40,
            {
                "queries": batch,
                "new_results": new_count,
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
