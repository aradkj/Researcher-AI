# Phase 7.0.1 — Execution Diagnostics End-to-End Report

## 1. End-to-End Lifecycle
`Provider / RateLimiter -> search_node -> source_collection_node -> completion_node -> ResearchGraphState -> SSE -> _persist_terminal_state (Task.metadata_json & ResearchSession.state_snapshot_json) -> ResearchTaskDetailOut API -> TaskDetailPage / ExecutionDiagnosticsPanel`

## 2. Diagnostics Schema
### `execution_diagnostics["search"]`
- `planned_count`, `initial_planned_count`, `follow_up_count`
- `executed_count`, `ok_count`, `empty_count`, `failed_count`, `cancelled_count`, `skipped_count`, `skipped_queries` (capped at 20)
- `duplicate_hits_skipped`, `unique_canonical_urls`, `unique_registrable_domains`
- `fallback_used_count`, `retry_count`, `retry_wait_ms`
- `configured_provider`, `actual_providers`, `total_duration_ms`
- `coverage_complete`, `partial_execution`
- `rate_limiter` (per-provider snapshot when attached)

### `execution_diagnostics["source_collection"]`
- `raw_results_count`, `invalid_candidates_count`, `unique_candidates_count`
- `total_sources`, `active_sources_count`, `new_sources`, `retrieval_attempts`
- `fetched_count`, `fetch_failed_count`, `blocked_count`, `blocked_this_batch`, `empty_count`, `truncated_count`
- `duplicate_sources_skipped`, `skipped_budget_count`, `total_duration_ms`, `partial_acquisition`

### `execution_diagnostics["terminal"]`
- `execution_status`, `stop_reason`, `research_outcome`, `completion_summary`, `duration_ms`

## 3. Zero-Migration Persistence & API Exposure
- Added read-only properties on `ResearchTask` (`backend/app/db/models/research.py`): `execution_diagnostics`, `stop_reason`, `research_outcome` reading safely from `metadata_json` (returning `{}` / `None` on legacy snapshots).
- Exposed all three fields on `ResearchTaskDetailOut` (`backend/app/schemas/api.py`, 100% coverage).
- Persisted on normal completion, partial completion, failure, and queued/running cancellation in both `ResearchTask.metadata_json` and `ResearchSession.state_snapshot_json`.
- Zero Alembic migrations required (`a1c4e9f2b801 (head)`).
