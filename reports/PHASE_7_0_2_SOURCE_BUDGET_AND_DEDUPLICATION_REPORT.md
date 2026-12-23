# Phase 7.0.2 — Source Budget & Deduplication Report

## 1. Finding Remediated
- **`P7.1-AUD-01` — Duplicate Detection After Source Budget Exhaustion** (`backend/app/agents/nodes/source_collection.py`)

## 2. Root Cause
When `active_budget_used >= max_sources`, `source_collection_node` incremented `skipped_budget_count` and hit `continue` *before* recording the canonical URL in a seen set. Repeated occurrences of the same over-budget URL therefore inflated `skipped_budget_count` multiple times.

## 3. Fix Implemented
1. Canonicalize first (invalid/malformed URLs increment only `invalid_candidates_count`).
2. Check duplicate status against BOTH `seen_canonical` AND `budget_rejected_canonical` *before* SSRF and budget checks.
3. Run `validate_external_url()` *before* budget rejection so SSRF-blocked URLs are always classified as `blocked` and never `budget_rejected`.
4. When `active_budget_used >= max_sources`, add `canon_url` to `budget_rejected_canonical` and increment `skipped_budget_count` **once** per unique URL.
5. Added `extraction_succeeded_count` to reconcile retrieval vs extraction outcomes.

## 4. Verification
- `test_p702_duplicate_after_budget_exhaustion_not_double_counted`: verifies repeated canonical duplicates after budget exhaustion increment `duplicate_sources_skipped` (2) and NOT `skipped_budget_count` (1).
- `test_p702_ssrf_blocked_after_budget_exhaustion_classified_as_blocked_not_budget`: verifies loopback URLs after budget exhaustion are classified as `blocked_count=1`, with duplicate loopback counted once in `duplicate_sources_skipped`.
- `test_p702_source_collection_extraction_succeeded_count_reconciles`.
- `test_p702_multi_provider_attribution_preserved_on_canonical_dedup`.
