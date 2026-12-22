# Phase 7.0 — Retry, Concurrency & Resource Control Report

## 1. `ProviderRateLimiter`
Added `ProviderRateLimiter` in `backend/app/integrations/search/providers.py`:
- Provides bounded asynchronous per-provider concurrency using `asyncio.Semaphore`.
- Enforces minimum inter-request interval using a per-provider lock.
- Cleanly releases semaphore slots on task cancellation during interval waits.
- Integrated optionally into `FallbackSearchProvider(rate_limiter=...)`.

## 2. Verification Coverage
- `test_p7_rate_limiter_enforces_max_concurrency`: verifies peak concurrent executions do not exceed the configured bound.
- `test_p7_rate_limiter_releases_slot_on_cancel_during_interval_wait`: verifies cancelling a coroutine during interval sleep releases the semaphore slot so subsequent callers proceed without deadlock.
- `test_p7_fallback_records_duration_and_uses_rate_limiter`: verifies `FallbackSearchProvider` invokes the injected `rate_limiter` and records attempt durations in `last_attempt_durations_ms`.

## 3. Search Query Budget Control
In `backend/app/agents/nodes/search.py`:
- Tracks `skipped_queries` when `len(pending) > remaining`.
- Reports `planned_count`, `executed_count`, `skipped_count`, `skipped_queries`, `total_duration_ms`, `coverage_complete`, and `partial_execution` in `execution_diagnostics["search"]`.

## 4. Source Collection Budget Control
In `backend/app/agents/nodes/source_collection.py`:
- Tracks `skipped_budget_count`, `total_duration_ms`, and `partial_acquisition` in `execution_diagnostics["source_collection"]`.

## 5. Limits & Notes
- `Retry-After` parsing currently handles numeric seconds only (capped at `60.0s`); HTTP-date strings return `None`.
- No distributed rate limiting or Redis coordination was added (single-process async scope).
