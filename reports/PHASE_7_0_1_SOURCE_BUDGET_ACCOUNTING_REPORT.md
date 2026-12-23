# Phase 7.0.1 — Source Budget Accounting Report

## 1. Confirmed Defect Remediated
In `backend/app/agents/nodes/source_collection.py`, the budget check (`if len(existing_sources) >= max_sources`) previously ran *before* invalid-URL filtering and canonical deduplication, AND counted blocked SSRF records against `max_sources`.

## 2. New Deterministic Source-Budget Contract
Order of evaluation per candidate in `source_collection_node`:
1. Empty or uncanonicalizable URL -> `invalid_candidates_count += 1` (does NOT consume active source budget).
2. Canonical URL already seen -> `duplicate_sources_skipped += 1` (does NOT consume active source budget or inflate `skipped_budget_count`).
3. New unique candidate -> added to `unique_candidates_seen`.
4. Active budget check (`active_budget_used >= max_sources`, counting only non-blocked sources) -> `skipped_budget_count += 1`.
5. SSRF check -> if blocked, `blocked_count += 1` (does NOT consume active source budget; persisted blocked records capped at `max_sources * 2` to bound memory).
6. Eligible unique external candidate -> `retrieval_attempts += 1`, fetch, append, `active_budget_used += 1`.

## 3. Verification
- `test_p701_source_budget_excludes_duplicates_invalids_and_blocked`: verifies exact counts for `raw_results_count=6`, `invalid_candidates_count=1`, `duplicate_sources_skipped=1`, `blocked_count=1`, `active_sources_count=2`, `retrieval_attempts=2`, `fetched_count=2`, `skipped_budget_count=1`.
- `test_p701_source_collection_caps_blocked_records_for_memory_safety`: verifies 10 blocked SSRF URLs with `max_sources=2` cap stored blocked records at `4` (`blocked_this_batch == 10`, `blocked_count == 4`).
- `test_p701_source_collection_cancel_preserves_diagnostics`: verifies diagnostics survive cancellation.
