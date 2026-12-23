# Phase 7.0.2 — Diagnostics Schema Report

## 1. Finding Remediated
- **`P7.1-AUD-02` — Diagnostics Structure Mismatch Between SSE and Frontend**

## 2. Authoritative Versioned Envelope (`schema_version: "1.0"`)
```json
{
  "schema_version": "1.0",
  "search": { "planned_count", "initial_planned_count", "follow_up_count", "executed_count", "ok_count", "empty_count", "failed_count", "cancelled_count", "skipped_count", "duplicate_hits_skipped", "unique_canonical_urls", "unique_registrable_domains", "fallback_used_count", "retry_count", "retry_wait_ms", "configured_provider", "actual_providers", "total_duration_ms", "coverage_complete", "partial_execution" },
  "source_collection": { "raw_results_count", "invalid_candidates_count", "unique_candidates_count", "total_sources", "active_sources_count", "new_sources", "retrieval_attempts", "fetched_count", "extraction_succeeded_count", "fetch_failed_count", "blocked_count", "blocked_this_batch", "empty_count", "truncated_count", "duplicate_sources_skipped", "skipped_budget_count", "total_duration_ms", "partial_acquisition" },
  "rate_limiter": { "scope": "task", "task_id", "max_concurrency", "min_interval_seconds", "providers": {} },
  "retry": { "retry_count", "retry_wait_ms", "max_retry_wait_ms" },
  "execution": { "iteration", "stage", "partial", "cancelled" },
  "terminal": { "execution_status", "stop_reason", "research_outcome", "completion_summary", "duration_ms" }
}
```
- Backward-compatible nested keys (`search.rate_limiter`, `search.retry_count`, `search.retry_wait_ms`) are retained for existing Phase 7.0.1 consumers.
- Zero Alembic migrations required (`a1c4e9f2b801 (head)`).
