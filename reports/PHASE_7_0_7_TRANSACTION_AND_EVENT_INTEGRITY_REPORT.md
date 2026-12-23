# Phase 7.0.7 — Transaction & Event Integrity Report

Verified PostgreSQL suite covers:
- Atomic `task_event_sequences` upsert (`ON CONFLICT ... DO UPDATE ... RETURNING`) inside the same DB transaction as `ExecutionEvent`.
- JSON diagnostics round-trip across `ResearchTask`, `ResearchSession`, and `ResearchTaskDetailOut` (`test_pg_diagnostics_json_roundtrip`).
- Terminal snapshot consistency on direct cancel with `final_state=None` (`test_pg_terminal_snapshot_consistency_on_cancel`).
- Queued cancellation idempotency (`test_pg_queued_cancellation_idempotency`).
- Replay ordering (`test_pg_event_sequence_uniqueness_and_replay`).
- Transaction rollback (`test_pg_transaction_rollback_preserves_prior_state`).
