"""Source collection node: canonicalize, SSRF-validate, fetch metadata, and score sources."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.agents.multilingual import detect_language, summarize_source_languages
from app.agents.nodes.common import ResearchGraphDeps, notify, should_abort, stable_id, utc_iso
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


def make_source_collection_node(
    deps: ResearchGraphDeps,
    *,
    fetch_metadata_fn: FetchMetadataFn | None = None,
):
    fetcher = fetch_metadata_fn or fetch_and_extract_source_metadata

    async def source_collection_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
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

        for item in state.get("raw_search_results", []):
            if should_abort(state, deps):
                return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
            if len(existing_sources) >= max_sources:
                break
            url = str(item.get("url", "")).strip()
            if not url:
                continue
            try:
                canon_url = canonicalize_url(url)
            except Exception as exc:
                existing_sources.append(
                    CollectedSource(
                        source_id=stable_id("src", url),
                        url=url,
                        canonical_url=url,
                        final_url=url,
                        title=str(item.get("title", url))[:300],
                        domain=extract_domain(url),
                        registrable_domain=extract_registrable_domain(url),
                        provider=str(item.get("provider", deps.search_provider.name)),
                        query_used=str(item.get("query_used", "")),
                        query_language=str(item.get("query_language", "unknown")),
                        query_origin=str(item.get("query_origin", "original_variant")),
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
                        error_reason=f"Security block: {exc}",
                        retrieved_at=utc_iso(),
                    )
                )
                continue
            if canon_url in seen_canonical:
                continue
            seen_canonical.add(canon_url)

            # Strict SSRF check before any outbound fetch
            try:
                validate_external_url(url, resolve_dns=deps.resolve_dns_for_fetch)
            except Exception as exc:
                existing_sources.append(
                    CollectedSource(
                        source_id=stable_id("src", canon_url),
                        url=url,
                        canonical_url=canon_url,
                        final_url=url,
                        title=str(item.get("title", url))[:300],
                        domain=extract_domain(url),
                        registrable_domain=extract_registrable_domain(url),
                        provider=str(item.get("provider", deps.search_provider.name)),
                        query_used=str(item.get("query_used", "")),
                        query_language=str(item.get("query_language", "unknown")),
                        query_origin=str(item.get("query_origin", "original_variant")),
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
                        error_reason=f"Security block: {exc}",
                        retrieved_at=utc_iso(),
                    )
                )
                continue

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
                    status=status,
                    extraction_status="pending" if (extracted or snippet) else "empty",
                    chunks_count=0,
                    truncated=False,
                    http_status=http_status,
                    error_reason=err,
                    retrieved_at=utc_iso(),
                )
            )
            newly_added += 1

        lang_summary, only_en = summarize_source_languages([dict(s) for s in existing_sources])
        q_lang = str(state.get("question_language") or "unknown")
        english_only_for_fa = q_lang in {"fa", "mixed"} and only_en

        ev = await notify(
            deps,
            "source_collection",
            "info",
            f"Collected and validated {newly_added} new sources ({len(existing_sources)} total).",
            52,
            {
                "total_sources": len(existing_sources),
                "new_sources": newly_added,
                "source_language_summary": lang_summary,
                "english_only_for_persian_question": english_only_for_fa,
            },
        )
        return {
            "sources": existing_sources,
            "source_language_summary": lang_summary,
            "english_only_for_persian_question": english_only_for_fa,
            "current_stage": "source_collection",
            "progress": 52,
            "stage_history": [*state.get("stage_history", []), "source_collection"],
            "events": [*state.get("events", []), ev],
        }

    return source_collection_node
