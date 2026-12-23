# Phase 7.0.2 — Cancellation & Terminal State Report

## 1. Verified Behavior
- `completion_node` stamps `schema_version: "1.0"` and preserves prior `search`, `source_collection`, `rate_limiter`, and `retry` sections while writing `terminal` and `execution`.
- `_persist_terminal_state()` persists `execution_diagnostics`, `stop_reason`, and `research_outcome` in both `ResearchTask.metadata_json` and `ResearchSession.state_snapshot_json`.
- `research_service.py` finalizes and releases task-scoped rate-limiter metrics in the `finally` block of `_execute_research_task()`.
- Cancelled wait in `ProviderRateLimiter.acquire_slot()` increments `cancelled_count` strictly on the cancelled task's metrics bucket and releases acquired permits cleanly.
- Queued cancellation idempotency and race guard remain intact (verified in offline SQLite tests and gated PostgreSQL test).
