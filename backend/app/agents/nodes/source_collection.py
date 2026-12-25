"""Source collection node: canonicalize, SSRF-validate, fetch metadata, and score sources."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.agents.multilingual import detect_language, summarize_source_languages
from app.agents.nodes.common import (
    ResearchGraphDeps,
    notify,
    sanitize_error_text,
    should_abort,
    stable_id,
    utc_iso,
)
from app.agents.source_credibility import assess_source_credibility
from app.agents.state import CollectedSource, ResearchGraphState
from app.agents.tools.web_extractor import (
    SourceMetadata,
    evaluate_source_quality,
    fetch_and_extract_source_metadata,
)
from app.core.security import (
    canonicalize_url,
    extract_domain,
    extract_registrable_domain,
    validate_external_url,
)

FetchMetadataFn = Callable[..., Awaitable[SourceMetadata]]


def _blocked_source_record(
    item: dict[str, Any],
    *,
    url: str,
    canon_url: str,
    default_provider: str,
    reason: str,
) -> CollectedSource:
    """Build a blocked source record preserving full multi-query/provider provenance."""
    primary_provider = str(item.get("provider", default_provider))
    primary_query = str(item.get("query_used", ""))
    return CollectedSource(
        source_id=stable_id("src", canon_url or url),
        url=url,
        canonical_url=canon_url or url,
        final_url=url,
        title=str(item.get("title", url))[:300],
        domain=extract_domain(url),
        registrable_domain=extract_registrable_domain(url),
        provider=primary_provider,
        query_used=primary_query,
        query_language=str(item.get("query_language", "unknown")),
        query_origin=str(item.get("query_origin", "original_variant")),
        matched_queries=list(item.get("matched_queries") or ([primary_query] if primary_query else [])),
        matched_providers=list(item.get("matched_providers") or [primary_provider]),
        query_attributions=[
            dict(a) for a in (item.get("query_attributions") or []) if isinstance(a, dict)
        ],
        snippet=str(item.get("snippet", "")),
        extracted_content="",
        evidence_summary="",
        source_language="unknown",
        source_language_confidence="none",
        source_language_method="script_and_lexical_heuristic",
        quality_score=0.05,
        status="blocked",
        extraction_status="failed",
        chunks_count=0,
        truncated=False,
        http_status=None,
        error_reason=f"Security block: {sanitize_error_text(reason)}",
        retrieved_at=utc_iso(),
    )


def make_source_collection_node(
    deps: ResearchGraphDeps,
    *,
    fetch_metadata_fn: FetchMetadataFn | None = None,
):
    fetcher = fetch_metadata_fn or fetch_and_extract_source_metadata

    async def source_collection_node(state: ResearchGraphState) -> dict[str, Any]:
        exec_diag: dict[str, Any] = dict(state.get("execution_diagnostics") or {})
        if should_abort(state, deps):
            exec_diag["source_collection"] = {
                **dict(exec_diag.get("source_collection") or {}),
                "partial_acquisition": True,
            }
            return {
                "cancelled": True,
                "status": "cancelled",
                "current_stage": "cancelled",
                "execution_diagnostics": exec_diag,
            }
        max_sources = max(1, int(state.get("max_sources", 20)))
        existing_sources: list[CollectedSource] = list(state.get("sources", []))
        seen_canonical: set[str] = set()
        for existing in existing_sources:
            for candidate_u in (existing.get("canonical_url"), existing.get("final_url"), existing.get("url")):
                if candidate_u:
                    try:
                        seen_canonical.add(canonicalize_url(str(candidate_u)))
                    except Exception:
                        seen_canonical.add(str(candidate_u))
        newly_added = 0
        duplicate_sources_skipped = 0
        invalid_candidates_count = 0
        skipped_budget_count = 0
        blocked_count = 0
        retrieval_attempts = 0
        t0 = time.monotonic()
        max_blocked_records = max_sources * 2
        active_budget_used = sum(1 for s in existing_sources if s.get("status") != "blocked")
        existing_blocked_count = sum(1 for s in existing_sources if s.get("status") == "blocked")
        unique_candidates_seen: set[str] = set()
        budget_rejected_canonical: set[str] = set()
        extraction_succeeded_count = 0

        raw_items = list(state.get("raw_search_results", []))
        for item in raw_items:
            if should_abort(state, deps):
                exec_diag["schema_version"] = "1.0"
                exec_diag["source_collection"] = {
                    "raw_results_count": len(raw_items),
                    "total_sources": len(existing_sources),
                    "new_sources": newly_added,
                    "invalid_candidates_count": invalid_candidates_count,
                    "unique_candidates_count": len(unique_candidates_seen),
                    "duplicate_sources_skipped": duplicate_sources_skipped,
                    "blocked_count": existing_blocked_count + blocked_count,
                    "blocked_this_batch": blocked_count,
                    "retrieval_attempts": retrieval_attempts,
                    "skipped_budget_count": skipped_budget_count,
                    "partial_acquisition": True,
                }
                exec_diag["execution"] = {
                    "stage": "cancelled",
                    "partial": True,
                    "cancelled": True,
                }
                return {
                    "cancelled": True,
                    "status": "cancelled",
                    "current_stage": "cancelled",
                    "sources": existing_sources,
                    "execution_diagnostics": exec_diag,
                }
            url = str(item.get("url", "")).strip()
            if not url:
                invalid_candidates_count += 1
                continue
            try:
                canon_url = canonicalize_url(url)
            except Exception:
                # P7.1-AUD-04: Syntactically invalid/malformed URLs increment ONLY
                # invalid_candidates_count (never blocked_count, never active budget).
                invalid_candidates_count += 1
                continue
            # P7.1-AUD-01: Check duplicate status BEFORE budget check, including
            # URLs previously rejected for budget exhaustion.
            if canon_url in seen_canonical or canon_url in budget_rejected_canonical:
                duplicate_sources_skipped += 1
                continue
            unique_candidates_seen.add(canon_url)

            # Strict SSRF check BEFORE budget rejection so blocked URLs are never
            # misclassified as budget_rejected and never consume active source budget.
            try:
                validate_external_url(url, resolve_dns=deps.resolve_dns_for_fetch)
            except Exception as exc:
                seen_canonical.add(canon_url)
                blocked_count += 1
                if existing_blocked_count + blocked_count <= max_blocked_records:
                    existing_sources.append(
                        _blocked_source_record(
                            item,
                            url=url,
                            canon_url=canon_url,
                            default_provider=deps.search_provider.name,
                            reason=str(exc),
                        )
                    )
                continue

            # Enforce unique non-blocked source budget AFTER invalid, duplicate & SSRF checks.
            if active_budget_used >= max_sources:
                budget_rejected_canonical.add(canon_url)
                skipped_budget_count += 1
                continue
            seen_canonical.add(canon_url)

            retrieval_attempts += 1
            try:
                if deps.fetch_semaphore is not None:
                    async with deps.fetch_semaphore:
                        meta = await fetcher(
                            url,
                            timeout_seconds=deps.fetch_timeout_seconds,
                            max_bytes=deps.fetch_max_bytes,
                            resolve_dns=deps.resolve_dns_for_fetch,
                        )
                else:
                    meta = await fetcher(
                        url,
                        timeout_seconds=deps.fetch_timeout_seconds,
                        max_bytes=deps.fetch_max_bytes,
                        resolve_dns=deps.resolve_dns_for_fetch,
                    )
            except Exception as exc:
                meta = SourceMetadata(
                    extracted_text="",
                    final_url=url,
                    canonical_url=canon_url,
                    http_status=None,
                    content_type="",
                    error_reason=sanitize_error_text(str(exc)),
                )
            snippet = str(item.get("snippet", "")).strip()
            title = str(item.get("title", url))[:300]
            extracted = meta.extracted_text
            http_status = meta.http_status
            err = meta.error_reason
            status = "fetched" if extracted else ("fetch_failed" if err else "collected")
            score_obj = evaluate_source_quality(
                meta.final_url or url,
                has_content=bool(extracted),
                snippet_len=len(snippet),
                http_status=http_status,
                query=str(item.get("query_used") or state.get("normalized_question", "")),
                title=title,
                extracted_text=extracted,
                published_date=meta.published_date,
                author=meta.author,
            )
            src_lang, src_lang_conf, src_lang_method = detect_language(
                extracted or f"{title} {snippet}"
            )
            seen_canonical.add(meta.canonical_url)
            final_for_domain = meta.final_url or url
            credibility_obj = assess_source_credibility(
                {
                    "url": url,
                    "final_url": meta.final_url,
                    "canonical_url": meta.canonical_url,
                    "domain": extract_domain(final_for_domain),
                    "title": title,
                    "snippet": snippet,
                    "extracted_content": extracted,
                    "published_date": meta.published_date,
                    "author": meta.author,
                    "status": status,
                },
                research_question=str(state.get("normalized_question") or ""),
            )
            existing_sources.append(
                CollectedSource(
                    source_id=stable_id("src", meta.canonical_url or canon_url),
                    url=url,
                    canonical_url=meta.canonical_url,
                    final_url=meta.final_url,
                    redirect_chain=meta.redirect_chain,
                    title=title,
                    domain=extract_domain(final_for_domain),
                    registrable_domain=extract_registrable_domain(final_for_domain),
                    provider=str(item.get("provider", deps.search_provider.name)),
                    query_used=str(item.get("query_used", "")),
                    query_language=str(item.get("query_language", "unknown")),
                    query_origin=str(item.get("query_origin", "original_variant")),
                    matched_queries=list(item.get("matched_queries") or ([str(item.get("query_used", ""))] if item.get("query_used") else [])),
                    matched_providers=list(item.get("matched_providers") or ([str(item.get("provider", deps.search_provider.name))])),
                    query_attributions=[dict(a) for a in (item.get("query_attributions") or []) if isinstance(a, dict)],
                    snippet=snippet,
                    extracted_content=extracted,
                    evidence_summary=snippet[:300],
                    source_language=src_lang,
                    source_language_confidence=src_lang_conf,
                    source_language_method=src_lang_method,
                    published_date=meta.published_date,
                    author=meta.author,
                    quality_score=score_obj.total,
                    quality_breakdown=score_obj.to_dict(),
                    credibility=credibility_obj.model_dump(),  # type: ignore[typeddict-unknown-key]
                    status=status,
                    extraction_status="pending" if (extracted or snippet) else "empty",
                    chunks_count=0,
                    truncated=False,
                    http_status=http_status,
                    error_reason=err,
                    retrieved_at=utc_iso(),
                )
            )
            if extracted:
                extraction_succeeded_count += 1
            newly_added += 1
            active_budget_used += 1

        lang_summary, only_en = summarize_source_languages([dict(s) for s in existing_sources])
        q_lang = str(state.get("question_language") or "unknown")
        english_only_for_fa = q_lang in {"fa", "mixed"} and only_en
        fetched_count = sum(1 for s in existing_sources if s.get("status") == "fetched")
        fetch_failed_count = sum(1 for s in existing_sources if s.get("status") == "fetch_failed")
        empty_count = sum(1 for s in existing_sources if s.get("extraction_status") == "empty")
        total_blocked = sum(1 for s in existing_sources if s.get("status") == "blocked")
        truncated_count = sum(1 for s in existing_sources if s.get("truncated"))
        sc_diag: dict[str, Any] = {
            "raw_results_count": len(raw_items),
            "invalid_candidates_count": invalid_candidates_count,
            "unique_candidates_count": len(unique_candidates_seen),
            "total_sources": len(existing_sources),
            "active_sources_count": active_budget_used,
            "new_sources": newly_added,
            "retrieval_attempts": retrieval_attempts,
            "fetched_count": fetched_count,
            "extraction_succeeded_count": extraction_succeeded_count,
            "fetch_failed_count": fetch_failed_count,
            "blocked_count": total_blocked,
            "blocked_this_batch": blocked_count,
            "empty_count": empty_count,
            "truncated_count": truncated_count,
            "duplicate_sources_skipped": duplicate_sources_skipped,
            "skipped_budget_count": skipped_budget_count,
            "total_duration_ms": round((time.monotonic() - t0) * 1000, 1),
            "partial_acquisition": skipped_budget_count > 0 or fetch_failed_count > 0 or total_blocked > 0,
        }
        exec_diag["schema_version"] = "1.0"
        exec_diag["source_collection"] = sc_diag
        exec_diag["execution"] = {
            "stage": "source_collection",
            "partial": bool(sc_diag["partial_acquisition"] or (exec_diag.get("search") or {}).get("partial_execution")),
        }

        ev = await notify(
            deps,
            "source_collection",
            "info",
            f"Collected and validated {newly_added} new sources ({len(existing_sources)} total).",
            52,
            {
                "total_sources": len(existing_sources),
                "new_sources": newly_added,
                "blocked_count": total_blocked,
                "fetch_failed_count": fetch_failed_count,
                "skipped_budget_count": skipped_budget_count,
                "source_language_summary": lang_summary,
                "english_only_for_persian_question": english_only_for_fa,
                "execution_diagnostics": {
                    "schema_version": "1.0",
                    "source_collection": sc_diag,
                    "execution": exec_diag["execution"],
                },
            },
        )
        return {
            "sources": existing_sources,
            "source_language_summary": lang_summary,
            "english_only_for_persian_question": english_only_for_fa,
            "execution_diagnostics": exec_diag,
            "current_stage": "source_collection",
            "progress": 52,
            "stage_history": [*state.get("stage_history", []), "source_collection"],
            "events": [*state.get("events", []), ev],
        }

    return source_collection_node
