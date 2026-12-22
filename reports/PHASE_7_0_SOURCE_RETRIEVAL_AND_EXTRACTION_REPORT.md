# Phase 7.0 — Source Retrieval & Extraction Report

## 1. Changes in `backend/app/agents/nodes/source_collection.py`
1. **Per-source failure isolation:** Wrapped `fetcher(...)` exceptions so an unexpected failure on a single URL records `status="fetch_failed"` with a sanitized `error_reason` instead of aborting the entire collection batch.
2. **Blocked-source error sanitization:** `_blocked_source_record()` now passes `reason` through `sanitize_error_text()` before persisting or emitting it.
3. **Structured acquisition diagnostics:** Populates `execution_diagnostics["source_collection"]` and emits it in the node's SSE payload with:
   - `blocked_count`
   - `blocked_this_batch`
   - `fetched_count`
   - `fetch_failed_count`
   - `empty_count`
   - `duplicate_sources_skipped`
   - `skipped_budget_count`
   - `total_duration_ms`
   - `partial_acquisition`

## 2. Verification
- `test_p7_source_collection_diagnostics_ssrf_and_fetcher_error_isolation` verifies:
  - SSRF-blocked URLs are rejected and counted in `blocked_this_batch`/`blocked_count`.
  - Duplicate URLs are skipped and counted in `duplicate_sources_skipped`.
  - A raising `fetcher(...)` isolates that item as `fetch_failed` while allowing remaining URLs in the batch to succeed (`fetched_count == 2`).
- Existing `web_extractor.py` remains untouched (245 statements, 81% coverage in offline suite).
- `source_collection.py` coverage: 92 statements, 13 missed, **86%**.

## 3. Limitations
- Live webpage fetching against external domains was not executed in this offline run.
