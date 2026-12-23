# Phase 7.0.1 — Provider Rate Limiting Integration Report

## 1. Starting Baseline & Remediation Scope
- **Starting Baseline HEAD:** `b7e85fab613318d5ff4e978d4da0a554b267bfac`
- **Confirmed Defect:** `ProviderRateLimiter` existed in `backend/app/integrations/search/providers.py`, but `build_search_provider()` and `research_service.py` did not inject a shared limiter into the runtime execution path.

## 2. Implemented Architecture
**Runtime Scope:** Single-process runtime scope owned by `ResearchExecutionManager` in `backend/app/services/research_service.py`.
- Added `self._rate_limiter = ProviderRateLimiter(max_concurrency=2, min_interval_seconds=0.0, max_waiters=32, max_wait_seconds=30.0)` and `get_rate_limiter()`.
- `execution_manager.shutdown()` and `reset_for_tests()` call `self._rate_limiter.reset()` cleanly.
- `_execute_research_task()` injects `rate_limiter=execution_manager.get_rate_limiter()` into `build_search_provider()`.
- `build_search_provider()` wraps single providers (`duckduckgo`, `tavily` w/ `enable_fallback=False`, `brave` w/ `enable_fallback=False`) in `FallbackSearchProvider` when `rate_limiter` is supplied or `max_retries_per_provider > 0`, while preserving exact backward compatibility when neither is supplied.

## 3. Limiter Enhancements (`ProviderRateLimiter`)
- Per-provider isolation via separate semaphores and locks (unrelated providers never block each other).
- Event-loop rebinding safety (`_ensure_loop()`).
- Bounded queue (`max_waiters`) raising `ProviderRateLimitError(reason="queue_full")`.
- Bounded wait timeout (`max_wait_seconds`) raising `ProviderRateLimitError(reason="wait_timeout")`.
- Cancellation-safe slot release during both semaphore wait and min-interval sleep.
- Cumulative per-provider diagnostics (`acquired_count`, `wait_count`, `rejected_count`, `timeout_count`, `total_wait_ms`, `active_count`, `waiting_count`) via `diagnostics()`.
- Injectable `clock_fn` and `sleep_fn` for deterministic testing.

## 4. Verification
Covered in `backend/tests/test_phase7_0_1_integration_remediation.py`:
- `test_p701_build_search_provider_wraps_with_rate_limiter` (ddg, tavily, brave)
- `test_p701_build_search_provider_with_fallback_injects_limiter` (tavily, brave)
- `test_p701_build_search_provider_backwards_compatible_without_limiter`
- `test_p701_rate_limiter_isolates_unrelated_providers`
- `test_p701_rate_limiter_enforces_same_provider_concurrency_and_tracks_waits`
- `test_p701_rate_limiter_fifo_fairness_order`
- `test_p701_rate_limiter_rejects_when_queue_full`
- `test_p701_rate_limiter_wait_timeout_raises_typed_error`
- `test_p701_rate_limiter_cancel_during_wait_keeps_slot_healthy`
- `test_p701_rate_limiter_min_interval_tracks_wait_stats`
- `test_p701_execution_manager_owns_and_resets_shared_rate_limiter`
