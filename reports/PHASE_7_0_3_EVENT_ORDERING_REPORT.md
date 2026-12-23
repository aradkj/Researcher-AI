# Phase 7.0.3 — Event Ordering Report

## 1. Finding Remediated
- **`P7.2-AUD-02` — Event Deduplication Does Not Guarantee Stale-Event Protection**

## 2. Backend Authoritative Ordering (Zero-Migration)
File: [event_service.py](file:///c:/AI/resercher-agent/backend/app/services/event_service.py)
- Added thread-safe monotonic per-task sequence generator `_next_task_event_seq(db, task_id)` (bounded `_MAX_SEQ_TASKS=512`, seeded from existing DB `COUNT` of events for that `task_id` on first emission).
- Persists `payload_json["event_seq"]` and exposes `event_seq: int | None` on `EventEnvelope` and in `to_sse_data()`.
- Replay helper `_load_replay_events()` extracts `event_seq` from `payload_json`.
- Zero DB migration required (`a1c4e9f2b801 (head)`).

## 3. Frontend Stale-Event Protection
File: [diagnostics.ts](file:///c:/AI/resercher-agent/frontend/src/utils/diagnostics.ts), [TaskDetailPage.tsx](file:///c:/AI/resercher-agent/frontend/src/pages/TaskDetailPage.tsx), [api.ts](file:///c:/AI/resercher-agent/frontend/src/types/api.ts)
- Added `DiagnosticsEventState` and `applyDiagnosticsEvent(state, event)`:
  - Ignores duplicate event IDs.
  - Rejects stale diagnostics updates when `incomingSeq < state.lastSeq` (independent of UUID sorting).
  - Falls back safely to `created_at` timestamp comparison when `event_seq` is absent (legacy events).
  - Locks terminal snapshots (`terminalLocked: true`) so late non-terminal events cannot overwrite terminal diagnostics.
  - Preserves populated nested sections during partial updates.

## 4. Verification
- Backend: `test_p703_event_seq_monotonic_per_task_and_independent_across_tasks`, `test_p703_event_replay_preserves_event_seq`, `test_p703_legacy_event_without_event_seq_remains_readable`, `test_p703_event_seq_handles_many_events_without_collision`.
- Frontend: `frontend/tests/eventOrdering.test.ts` (**6** tests), total frontend **`28 passed (28)`**.
