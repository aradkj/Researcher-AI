# Phase 7.0.2 — Rate Limiter Metrics Report

## 1. Finding Remediated
- **`P7.1-AUD-03` — Shared Rate Limiter Diagnostics Contamination** (`backend/app/integrations/search/providers.py`, `backend/app/agents/nodes/search.py`, `backend/app/services/research_service.py`)

## 2. Architecture
- Shared `ProviderRateLimiter` remains **process-wide** for real concurrency enforcement.
- Added bounded task-scoped collector `_task_stats: dict[str, dict[str, dict[str, float | int]]]` (`max_tracked_tasks=256`, oldest-key eviction).
- Each task tracks per provider: `acquisition_attempts`, `acquired_count`, `released_count`, `wait_count`, `total_wait_ms`, `max_wait_ms`, `cancelled_count`, `failed_count`, `rejected_count`, `timeout_count`.
- `task_diagnostics(task_id)` returns a non-destructive snapshot (`scope: "task"`).
- `finalize_task_metrics(task_id)` returns the final snapshot and removes the task entry from memory.
- Global `diagnostics()` is explicitly labeled `scope: "shared_process"`.
- Retry waits are recorded separately in `execution_diagnostics["retry"]` (`retry_count`, `retry_wait_ms`, `max_retry_wait_ms`).
- `research_service.py` passes `task_id=task_id` into `build_search_provider()` and calls `finalize_task_metrics(task_id)` in the `finally` block of `_execute_research_task()`.

## 3. Verification
- `test_p702_task_scoped_metrics_isolated_across_concurrent_same_provider`
- `test_p702_task_scoped_metrics_isolated_across_different_providers`
- `test_p702_task_scoped_cancel_counted_only_on_cancelled_task`
- `test_p702_retry_wait_kept_separate_from_limiter_wait`
- `test_p702_limiter_max_tracked_tasks_evicts_oldest`
- `test_p702_repeated_executions_same_process_do_not_contaminate`
