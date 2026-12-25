"""Per-source chunked evidence extraction node with provenance and semantic deduplication."""

from __future__ import annotations

import contextlib
import hashlib
from typing import Any

from pydantic import ValidationError

from app.agents.nodes.common import (
    ExtractionOutput,
    QuoteRetryOutput,
    ResearchGraphDeps,
    bounded_call_timeout,
    call_llm_json,
    get_deadline_policy,
    normalize_whitespace,
    notify,
    remaining_budget_seconds,
    should_abort,
    stable_id,
    utc_iso,
)
from app.agents.prompts.templates import (
    build_evidence_extraction_prompt,
    build_exact_quote_retry_prompt,
    wrap_untrusted_sources,
)
from app.agents.research_quality import (
    SourceChunk,
    chunk_source_text,
    content_tokens,
    deduplicate_findings,
    extract_dates_and_years,
    extract_entities,
    extract_numbers_and_units,
    match_excerpt_in_source,
    select_relevant_chunks,
)
from app.agents.state import CollectedSource, EvidenceItem, ExtractedFinding, ResearchGraphState
from app.core.security import canonicalize_url
from app.integrations.ollama.client import OllamaTimeoutError

_MAX_EXCERPT_RETRIES_PER_SOURCE = 3
_MAX_EXTRACTED_SOURCES = 10


def _source_content_hash(source: CollectedSource) -> str:
    """Deterministic fingerprint of the usable text for change detection across iterations."""
    raw = str(source.get("extracted_content") or source.get("snippet") or "").strip()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _select_best_chunk(claim: str, chunks: list[SourceChunk]) -> SourceChunk:
    """Pick the single chunk from this source with highest token overlap with `claim`."""
    if len(chunks) <= 1:
        return chunks[0]
    claim_toks = content_tokens(claim)
    if not claim_toks:
        return chunks[0]
    return max(chunks, key=lambda c: len(claim_toks & content_tokens(c.text)))


def make_evidence_extraction_node(deps: ResearchGraphDeps):
    async def evidence_extraction_node(state: ResearchGraphState) -> dict[str, Any]:
        if should_abort(state, deps):
            return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}

        sources: list[CollectedSource] = [dict(s) for s in state.get("sources", [])]  # type: ignore[misc]
        usable = [
            s
            for s in sources
            if s.get("status") != "blocked"
            and (
                str(s.get("extracted_content") or "").strip()
                or str(s.get("snippet") or "").strip()
            )
        ]
        extracted_hashes: dict[str, str] = dict(state.get("extracted_source_hashes") or {})
        pending_usable: list[CollectedSource] = []
        seen_pending_keys: set[tuple[str, str]] = set()
        skipped_already_extracted = 0
        for s in usable:
            s_url = str(s.get("final_url") or s.get("url") or "").strip()
            s_canon = str(s.get("canonical_url") or s_url)
            s_id = str(s.get("source_id") or stable_id("src", s_canon))
            s["source_id"] = s_id
            s_hash = _source_content_hash(s)
            if extracted_hashes.get(s_id) == s_hash or (s_id, s_hash) in seen_pending_keys:
                skipped_already_extracted += 1
            else:
                seen_pending_keys.add((s_id, s_hash))
                pending_usable.append(s)

        truncation_metrics: dict[str, Any] = dict(state.get("truncation_metrics") or {})
        selected_usable = pending_usable[:_MAX_EXTRACTED_SOURCES]
        omitted_sources_count = max(0, len(pending_usable) - len(selected_usable))
        truncation_metrics["evidence_extraction"] = {
            "stage": "evidence_extraction",
            "eligible_count": len(usable),
            "selected_count": len(selected_usable),
            "omitted_count": omitted_sources_count,
            "limit": _MAX_EXTRACTED_SOURCES,
        }
        if not usable:
            ev = await notify(
                deps,
                "evidence_extraction",
                "warning",
                "No readable sources available for evidence extraction.",
                64,
            )
            return {
                "sources": sources,
                "extracted_source_hashes": extracted_hashes,
                "skipped_extraction_sources_count": int(
                    state.get("skipped_extraction_sources_count", 0)
                ),
                "truncation_metrics": truncation_metrics,
                "current_stage": "evidence_extraction",
                "progress": 64,
                "stage_history": [*state.get("stage_history", []), "evidence_extraction"],
                "events": [*state.get("events", []), ev],
            }

        if not selected_usable and skipped_already_extracted > 0:
            ev = await notify(
                deps,
                "evidence_extraction",
                "info",
                (
                    f"Skipped redundant evidence extraction: all {skipped_already_extracted} "
                    "usable source(s) already extracted with unchanged content."
                ),
                64,
                {
                    "extraction_skipped": True,
                    "skipped_already_extracted_count": skipped_already_extracted,
                    "new_sources_to_extract": 0,
                    "total_findings": len(state.get("findings", [])),
                },
            )
            return {
                "sources": sources,
                "extracted_source_hashes": extracted_hashes,
                "skipped_extraction_sources_count": (
                    int(state.get("skipped_extraction_sources_count", 0))
                    + skipped_already_extracted
                ),
                "truncation_metrics": truncation_metrics,
                "verbatim_exact_quotes_count": int(state.get("verbatim_exact_quotes_count", 0)),
                "normalized_quotes_count": int(state.get("normalized_quotes_count", 0)),
                "verified_quotes_count": int(state.get("verified_quotes_count", 0)),
                "exact_quotes_count": int(state.get("exact_quotes_count", 0)),
                "approximate_quotes_count": int(state.get("approximate_quotes_count", 0)),
                "rejected_quotes_count": int(state.get("rejected_quotes_count", 0)),
                "quote_metric_records": dict(state.get("quote_metric_records") or {}),
                "current_stage": "evidence_extraction",
                "progress": 64,
                "stage_history": [*state.get("stage_history", []), "evidence_extraction"],
                "events": [*state.get("events", []), ev],
            }

        existing_findings: list[ExtractedFinding] = list(state.get("findings", []))
        existing_evidence: list[EvidenceItem] = list(state.get("evidence_items", []))
        seen_evidence_ids = {str(e.get("evidence_id", "")) for e in existing_evidence if e.get("evidence_id")}
        extraction_failures: list[str] = list(state.get("extraction_failures", []))
        truncated_count = int(state.get("truncated_sources_count", 0))
        excerpt_retries = int(state.get("excerpt_retries", 0))
        excerpt_retry_succeeded = int(state.get("excerpt_retry_succeeded", 0))
        # Idempotent per-finding quote metric records prevent double counting across checkpoint resume
        quote_metric_records: dict[str, str] = dict(state.get("quote_metric_records") or {})
        # Seed from existing evidence items if resuming from a pre-Wave-4.3 checkpoint
        for existing_ev in existing_evidence:
            eid = str(existing_ev.get("evidence_id") or "")
            mtype = str(existing_ev.get("excerpt_match_type") or "")
            if eid and eid not in quote_metric_records and mtype in {"exact", "normalized", "approximate", "unverified"}:
                quote_metric_records[eid] = mtype
        events_out = list(state.get("events", []))
        added_findings_total = 0

        # Process each usable source INDEPENDENTLY so unrelated texts are never merged before provenance
        policy = get_deadline_policy(deps)
        budget_stopped_early = False
        for source in selected_usable:
            if should_abort(state, deps):
                return {"cancelled": True, "status": "cancelled", "current_stage": "cancelled"}
            rem_s = remaining_budget_seconds(deps)
            if rem_s is not None and rem_s < policy.extraction_source_reserve_s:
                budget_stopped_early = True
                warn_ev = await notify(
                    deps,
                    "evidence_extraction",
                    "warning",
                    (
                        f"Stopped evidence extraction early ({max(0, int(rem_s))}s left) to "
                        "reserve time for verification, synthesis, and report persistence."
                    ),
                    64,
                    {"time_budget_stop": True, "remaining_seconds": round(max(0.0, rem_s), 1)},
                )
                events_out.append(warn_ev)
                break

            src_url = str(source.get("final_url") or source.get("url") or "").strip()
            canon_url = str(source.get("canonical_url") or src_url)
            src_id = str(source.get("source_id") or stable_id("src", canon_url))
            source["source_id"] = src_id
            raw_text = str(source.get("extracted_content") or source.get("snippet") or "").strip()

            if not raw_text:
                source["extraction_status"] = "empty"
                source["chunks_count"] = 0
                source["truncated"] = False
                continue

            candidate_chunks, gen_truncated = chunk_source_text(
                src_id,
                raw_text,
                chunk_size=deps.chunk_size,
                overlap=deps.chunk_overlap,
                max_chunks=max(deps.max_chunks_per_source * 3, 12),
            )
            chunks, sel_truncated = select_relevant_chunks(
                candidate_chunks,
                state.get("normalized_question", ""),
                max_chunks=deps.max_chunks_per_source,
            )
            was_truncated = gen_truncated or sel_truncated
            source["chunks_count"] = len(chunks)
            source["truncated"] = was_truncated
            if was_truncated:
                truncated_count += 1

            combined_chunk_text = "\n\n---\n\n".join(c.text for c in chunks)
            single_source_payload: dict[str, Any] = {
                "title": source.get("title", src_url),
                "url": source.get("url") or src_url,
                "published_date": source.get("published_date"),
                "author": source.get("author"),
                "extracted_content": combined_chunk_text,
            }
            sources_block, _nonce = wrap_untrusted_sources(
                [single_source_payload],
                max_content_chars=max(len(combined_chunk_text), deps.chunk_size),
            )
            prompt = build_evidence_extraction_prompt(
                state["normalized_question"],
                state.get("subquestions", []),
                sources_block,
            )

            try:
                raw_data = await call_llm_json(
                    deps,
                    state["model_name"],
                    prompt,
                    reserve_s=policy.optional_analysis_reserve_s,
                )
            except (TimeoutError, OllamaTimeoutError) as exc:
                source["extraction_status"] = "failed"
                extraction_failures.append(f"Extraction timed out for {src_url}: {exc}")
                budget_stopped_early = True
                rem_after = remaining_budget_seconds(deps)
                warn_ev = await notify(
                    deps,
                    "evidence_extraction",
                    "warning",
                    (
                        f"Bounded extraction call timed out for {src_url}; stopping extraction "
                        f"to preserve remaining time ({max(0, int(rem_after or 0))}s left) for finalization."
                    ),
                    64,
                    {
                        "time_budget_stop": True,
                        "source_url": src_url,
                        "remaining_seconds": round(max(0.0, rem_after), 1) if rem_after is not None else None,
                    },
                )
                events_out.append(warn_ev)
                break
            except Exception as exc:
                source["extraction_status"] = "failed"
                extraction_failures.append(f"Extraction failed for {src_url}: {exc}")
                continue

            try:
                validated = ExtractionOutput.model_validate(raw_data)
            except ValidationError as exc:
                source["extraction_status"] = "failed"
                extraction_failures.append(
                    f"Schema validation rejected extraction for {src_url} ({exc.error_count()} issue(s))."
                )
                warn_ev = await notify(
                    deps,
                    "evidence_extraction",
                    "warning",
                    f"Rejected malformed or unexpected fields in LLM extraction output: {exc.error_count()} issue(s).",
                    64,
                    {"source_url": src_url},
                )
                events_out.append(warn_ev)
                continue

            valid_urls: set[str] = set()
            for candidate in (source.get("url"), source.get("final_url"), source.get("canonical_url")):
                if candidate:
                    valid_urls.add(str(candidate))
                    with contextlib.suppress(Exception):
                        valid_urls.add(canonicalize_url(str(candidate)))

            extracted_for_source = 0
            retries_for_source = 0
            for raw_f in validated.findings:
                cited = raw_f.source_url.strip()
                cited_ok = cited in valid_urls
                if not cited_ok:
                    with contextlib.suppress(Exception):
                        cited_ok = canonicalize_url(cited) in valid_urls
                claim = normalize_whitespace(raw_f.claim)
                # Strictly prevent fabricated or cross-source misattributed citations
                if not claim or not cited_ok:
                    continue

                excerpt = raw_f.evidence_excerpt.strip()[:600]
                match_type, excerpt_loc = match_excerpt_in_source(excerpt, raw_text)
                matched_chunk_id: str | None = chunks[0].chunk_id if chunks else None
                if excerpt:
                    for chk in chunks:
                        chk_type, chk_loc = match_excerpt_in_source(excerpt, chk.text)
                        if chk_type in {"exact", "normalized"}:
                            matched_chunk_id = chk.chunk_id
                            match_type = chk_type
                            excerpt_loc = chk_loc
                            break

                # At most ONE bounded targeted retry when initial quote is missing/paraphrased/unverified
                retry_budget = (
                    bounded_call_timeout(deps, reserve_s=policy.optional_analysis_reserve_s)
                    if match_type not in {"exact", "normalized"}
                    else 0.0
                )
                if (
                    match_type not in {"exact", "normalized"}
                    and chunks
                    and retries_for_source < _MAX_EXCERPT_RETRIES_PER_SOURCE
                    and not should_abort(state, deps)
                    and retry_budget != 0.0
                ):
                    target_chunk = _select_best_chunk(claim, chunks)
                    retries_for_source += 1
                    excerpt_retries += 1
                    chunk_block, _retry_nonce = wrap_untrusted_sources(
                        [
                            {
                                "title": source.get("title", src_url),
                                "url": source.get("url") or src_url,
                                "published_date": source.get("published_date"),
                                "author": source.get("author"),
                                "extracted_content": target_chunk.text,
                            }
                        ],
                        max_content_chars=max(len(target_chunk.text), deps.chunk_size),
                    )
                    retry_prompt = build_exact_quote_retry_prompt(claim, chunk_block)
                    try:
                        retry_raw = await call_llm_json(
                            deps,
                            state["model_name"],
                            retry_prompt,
                            temperature=0.0,
                            reserve_s=policy.optional_analysis_reserve_s,
                        )
                        retry_valid = QuoteRetryOutput.model_validate(retry_raw)
                        if retry_valid.found and retry_valid.exact_quote.strip():
                            candidate_q = retry_valid.exact_quote.strip()[:600]
                            r_type, r_loc = match_excerpt_in_source(candidate_q, target_chunk.text)
                            if r_type in {"exact", "normalized"}:
                                excerpt = candidate_q
                                match_type = r_type
                                excerpt_loc = r_loc
                                matched_chunk_id = target_chunk.chunk_id
                                excerpt_retry_succeeded += 1
                    except Exception:
                        # Retry failure fails closed cleanly without breaking extraction
                        pass

                # Only exact/normalized substring matches count as verified excerpts (NEVER approximate!)
                excerpt_verified = match_type in {"exact", "normalized"}
                ev_id = stable_id("ev", src_id, matched_chunk_id or "0", claim.lower()[:120])
                # Record quote match type idempotently by evidence_id (no double counting on resume)
                if ev_id not in quote_metric_records:
                    quote_metric_records[ev_id] = match_type
                numbers_fmt = [f"{v}{u}" for v, u in extract_numbers_and_units(f"{claim} {excerpt}")]
                dates_found = extract_dates_and_years(f"{claim} {excerpt}")
                entities_found = extract_entities(f"{claim} {excerpt}")

                if ev_id not in seen_evidence_ids:
                    seen_evidence_ids.add(ev_id)
                    existing_evidence.append(
                        EvidenceItem(
                            evidence_id=ev_id,
                            source_id=src_id,
                            source_url=src_url,
                            canonical_url=canon_url,
                            final_url=str(source.get("final_url") or src_url),
                            source_title=str(source.get("title", src_url)),
                            published_date=source.get("published_date"),
                            author=source.get("author"),
                            chunk_id=matched_chunk_id or "",
                            statement=claim,
                            exact_excerpt=excerpt,
                            excerpt_verified=excerpt_verified,
                            excerpt_match_type=match_type,
                            excerpt_location=excerpt_loc,
                            source_language=str(source.get("source_language") or "unknown"),
                            directness="direct" if excerpt_verified else ("contextual" if match_type == "approximate" else "indirect"),
                            entities=entities_found,
                            dates=dates_found,
                            numbers=numbers_fmt,
                            uncertainty=None if excerpt_verified else "Excerpt could not be matched verbatim in source.",
                            query_used=str(source.get("query_used", "")),
                            extraction_method="per_source_chunked_llm_v1",
                            extraction_status="truncated" if was_truncated else "completed",
                            extracted_at=utc_iso(),
                        )
                    )

                claim_type = raw_f.claim_type.lower()
                if claim_type not in {"fact", "assumption", "estimate", "opinion"}:
                    claim_type = "fact"
                conf = max(0.0, min(1.0, float(raw_f.confidence)))
                finding_id = stable_id("fnd", src_id, claim.lower()[:120])
                existing_findings.append(
                    ExtractedFinding(
                        finding_id=finding_id,
                        subquestion=raw_f.subquestion,
                        claim=claim,
                        evidence_excerpt=excerpt,
                        source_url=src_url,
                        source_id=src_id,
                        canonical_url=canon_url,
                        source_title=str(source.get("title", src_url)),
                        supporting_source_urls=[src_url],
                        supporting_source_ids=[src_id],
                        evidence_ids=[ev_id],
                        chunk_id=matched_chunk_id,
                        claim_type=claim_type,
                        confidence=round(conf, 2),
                        contradicts_other=False,
                        verification_status="unverifiable",
                        verification_rationale="Pending claim verification.",
                        excerpt_verified=excerpt_verified,
                        excerpt_match_type=match_type,
                    )
                )
                extracted_for_source += 1
                added_findings_total += 1

            # Attach summary strictly for this source
            summaries = validated.source_summaries
            for key_u in (source.get("url", ""), src_url, canon_url):
                if key_u and key_u in summaries and summaries[key_u].strip():
                    source["evidence_summary"] = summaries[key_u].strip()[:500]
                    break

            if was_truncated:
                source["extraction_status"] = "truncated"
            elif extracted_for_source > 0:
                source["extraction_status"] = "completed"
            else:
                source["extraction_status"] = "partial"
            extracted_hashes[src_id] = _source_content_hash(source)

        # Semantic deduplication preserving independent corroboration & NEVER merging contradictions
        deduped_raw, removed_now, det_contradictions = deduplicate_findings(
            [dict(f) for f in existing_findings]
        )
        deduped_findings: list[ExtractedFinding] = [ExtractedFinding(**d) for d in deduped_raw]  # type: ignore[typeddict-item]
        total_removed = int(state.get("duplicate_findings_removed", 0)) + removed_now
        merged_contradictions = list(state.get("contradictions", []))
        for c in det_contradictions:
            if c not in merged_contradictions:
                merged_contradictions.append(c)

        verbatim_exact_quotes_count = sum(1 for v in quote_metric_records.values() if v == "exact")
        normalized_quotes_count = sum(1 for v in quote_metric_records.values() if v == "normalized")
        verified_quotes_count = verbatim_exact_quotes_count + normalized_quotes_count
        approximate_quotes_count = sum(1 for v in quote_metric_records.values() if v == "approximate")
        rejected_quotes_count = sum(1 for v in quote_metric_records.values() if v == "unverified")

        ev = await notify(
            deps,
            "evidence_extraction",
            "info",
            (
                f"Extracted {added_findings_total} per-source finding(s) across {len(selected_usable)} source(s) "
                f"({len(deduped_findings)} unique, {removed_now} duplicate(s) merged, "
                f"{len(det_contradictions)} conflict(s) preserved)."
            ),
            64,
            {
                "findings_added": added_findings_total,
                "total_findings": len(deduped_findings),
                "duplicates_removed": removed_now,
                "truncated_sources": truncated_count,
                "omitted_sources_count": omitted_sources_count,
                "evidence_items": len(existing_evidence),
                "excerpt_retries": excerpt_retries,
                "excerpt_retry_succeeded": excerpt_retry_succeeded,
                "verbatim_exact_quotes_count": verbatim_exact_quotes_count,
                "normalized_quotes_count": normalized_quotes_count,
                "verified_quotes_count": verified_quotes_count,
                "exact_quotes_count": verified_quotes_count,
                "approximate_quotes_count": approximate_quotes_count,
                "rejected_quotes_count": rejected_quotes_count,
                "time_budget_stopped_early": budget_stopped_early,
            },
        )
        events_out.append(ev)
        return {
            "sources": sources,
            "evidence_items": existing_evidence,
            "findings": deduped_findings,
            "contradictions": merged_contradictions,
            "duplicate_findings_removed": total_removed,
            "truncated_sources_count": truncated_count,
            "truncation_metrics": truncation_metrics,
            "extracted_source_hashes": extracted_hashes,
            "skipped_extraction_sources_count": (
                int(state.get("skipped_extraction_sources_count", 0))
                + skipped_already_extracted
            ),
            "extraction_failures": extraction_failures,
            "excerpt_retries": excerpt_retries,
            "excerpt_retry_succeeded": excerpt_retry_succeeded,
            "verbatim_exact_quotes_count": verbatim_exact_quotes_count,
            "normalized_quotes_count": normalized_quotes_count,
            "verified_quotes_count": verified_quotes_count,
            "exact_quotes_count": verified_quotes_count,
            "approximate_quotes_count": approximate_quotes_count,
            "rejected_quotes_count": rejected_quotes_count,
            "quote_metric_records": quote_metric_records,
            "current_stage": "evidence_extraction",
            "progress": 64,
            "stage_history": [*state.get("stage_history", []), "evidence_extraction"],
            "events": events_out,
        }

    return evidence_extraction_node
