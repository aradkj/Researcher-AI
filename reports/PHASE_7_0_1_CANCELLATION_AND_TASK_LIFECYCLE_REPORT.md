# Phase 7.0.1 — Cancellation & Task Lifecycle Report

## 1. Confirmed Defect Remediated
`request_task_cancellation()` transitioned queued/pending tasks to `cancelled` in the database without persisting or broadcasting the corresponding `task_cancelled` terminal SSE event.

## 2. Changes Implemented
- [research_service.py](file:///c:/AI/resercher-agent/backend/app/services/research_service.py):
  - Added `request_task_cancellation_with_event(db, task_id, *, publish_live=True)` (while keeping `request_task_cancellation(db, task_id)` backward compatible).
  - For queued/pending cancellations (`handle is None`): sets `status="cancelled"`, persists `stop_reason="cancelled"`, `research_outcome="cancelled"`, and `execution_diagnostics["terminal"]`, persists `task_cancelled` `ExecutionEvent`, and publishes to `event_broker` when `publish_live=True` on an active event loop.
  - Idempotent terminal guard in `_persist_terminal_state()`: never overwrites an already-cancelled task back to `completed` or `failed` during a race.
  - `execution_manager.shutdown()` cancels tracked tasks and resets the shared `ProviderRateLimiter`.
- [tasks.py](file:///c:/AI/resercher-agent/backend/app/api/routes/tasks.py):
  - `POST /tasks/{task_id}/cancel` is now `async def`, calls `request_task_cancellation_with_event(db, task_id, publish_live=False)`, and awaits `event_broker.publish(envelope)` so live SSE subscribers receive `task_cancelled` exactly once.
- [search.py](file:///c:/AI/resercher-agent/backend/app/agents/nodes/search.py) & [source_collection.py](file:///c:/AI/resercher-agent/backend/app/agents/nodes/source_collection.py):
  - Preserve `execution_diagnostics` on pre-loop and mid-batch cancellation; `search_node` records `cancelled_count`.
- [providers.py](file:///c:/AI/resercher-agent/backend/app/integrations/search/providers.py):
  - Cancellation during rate-limit wait, min-interval sleep, or retry backoff releases semaphore slots cleanly and propagates `asyncio.CancelledError`.

## 3. Verification
- `test_p701_queued_cancellation_persists_terminal_event_and_diagnostics`
- `test_p701_cancel_endpoint_publishes_sse_event`
- `test_p701_persist_terminal_state_saves_diagnostics_and_guards_cancelled`
- `test_p701_rate_limiter_cancel_during_wait_keeps_slot_healthy`
- `test_p701_fallback_cancel_during_retry_sleep_releases_slot`
- `test_p701_search_node_mid_batch_cancel_preserves_diagnostics`
- `test_p701_source_collection_cancel_preserves_diagnostics`
