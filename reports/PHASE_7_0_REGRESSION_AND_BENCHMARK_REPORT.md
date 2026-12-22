# Phase 7.0 — Regression & Benchmark Report

## 1. New Phase 7.0 Test Suite
File: `backend/tests/test_phase7_0_research_execution_core.py`
- **Test functions:** 16
- **Collected pytest items:** **25** (note: honestly reported as 25 items, below an aspirational 60-test target; focuses on high-signal regression coverage of every code path changed in Phase 7.0).

Collected tests:
- `_parse_retry_after` (7 parametrized cases)
- `test_p7_provider_capabilities_metadata`
- `test_p7_rate_limiter_enforces_max_concurrency`
- `test_p7_rate_limiter_releases_slot_on_cancel_during_interval_wait`
- `test_p7_ddg_compact_retry_transient_raises_instead_of_false_empty` (4 parametrized HTTP codes: 403, 429, 500, 503)
- `test_p7_tavily_invalid_json_and_auth_error_preserve_semantics`
- `test_p7_brave_invalid_json_and_429_retry_after`
- `test_p7_persian_simplify_preserves_technical_tokens`
- `test_p7_fallback_records_duration_and_uses_rate_limiter`
- `test_p7_fallback_empty_then_transient_raises`
- `test_p7_fallback_auth_error_immediate_no_secondary_call`
- `test_p7_search_node_diagnostics_budget_and_provenance`
- `test_p7_search_node_tracks_fallback_used_count`
- `test_p7_search_node_records_error_outcome_and_sanitizes_secret`
- `test_p7_source_collection_diagnostics_ssrf_and_fetcher_error_isolation`
- `test_p7_full_graph_propagates_execution_diagnostics`

## 2. Earlier Regression Fixed During Phase 7.0
- Initial pytest run (`task-945`) reported 14 failures (648 passed):
  - 13 failures in `test_wave4_5_1_fallback_provenance.py`, `test_wave4_5_2_fallback_failure_semantics.py`, and `test_wave4_5_retrieval_benchmark.py` caused by adding `"duration_ms"` into `FallbackSearchProvider.last_attempts`, breaking exact dict equality checks. **Fixed** by moving durations to `last_attempt_durations_ms`.
  - 1 failure in `test_p7_source_collection_diagnostics_ssrf_and_fetcher_error_isolation` due to `max_sources=3` truncating before checking the 4th duplicate item. **Fixed** by setting `max_sources=4` and adjusting assertions (`fetched_count == 2`, `skipped_budget_count == 0`).

## 3. Final Offline Verification Results
- **Backend pytest (`-m "not live" --cov=app`):** **`662 passed in 25.39s`**
- **Backend coverage:** **`91%` (7,445 statements, 691 missed)**
  - `app/agents/graph.py`: 100% (48/48)
  - `app/agents/state.py`: 100% (166/166)
  - `app/agents/nodes/search.py`: 97% (137/141)
  - `app/integrations/search/providers.py`: 91% (438/483)
  - `app/agents/nodes/source_collection.py`: 86% (79/92)
  - `app/agents/tools/web_extractor.py`: 81% (199/245)
- **Ruff (`ruff check app tests`):** `All checks passed!`
- **Mypy (`mypy app`):** `Success: no issues found in 72 source files`
- **Alembic (`alembic heads`):** `a1c4e9f2b801 (head)` (no new migrations)
- **Frontend (`npm.cmd run typecheck && test && build`):**
  - `typecheck`: PASS
  - `test`: **`15 passed (15)`** (`10.04s`)
  - `build`: PASS (`✓ built in 7.33s`)
