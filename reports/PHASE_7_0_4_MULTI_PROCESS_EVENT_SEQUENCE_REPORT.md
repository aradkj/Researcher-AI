# Phase 7.0.4 — Multi-Process Event Sequence Report

## 1. Finding Remediated
- **`P7.3-AUD-01` — Event Sequence Generation Was Process-Local** (`backend/app/services/event_service.py`)

## 2. Final Database-Coordinated Architecture
- Removed process-local `_SEQ_LOCK`, `_TASK_EVENT_SEQ`, and `_MAX_SEQ_TASKS`.
- Added ORM model `TaskEventSequence` (`task_event_sequences` table) in [activity.py](file:///c:/AI/resercher-agent/backend/app/db/models/activity.py) and exported it in [\_\_init\_\_.py](file:///c:/AI/resercher-agent/backend/app/db/models/__init__.py).
- Added additive Alembic migration [b2d5f8a1c309_add_task_event_sequences.py](file:///c:/AI/resercher-agent/backend/migrations/versions/b2d5f8a1c309_add_task_event_sequences.py) (revises `a1c4e9f2b801`; single head `b2d5f8a1c309`).
- `_next_task_event_seq(db, task_id)` executes dialect-aware atomic:
  `INSERT INTO task_event_sequences (task_id, last_seq) VALUES (:task_id, :initial) ON CONFLICT (task_id) DO UPDATE SET last_seq = task_event_sequences.last_seq + 1 RETURNING last_seq`
  using `sqlalchemy.dialects.postgresql.insert` on PostgreSQL and `sqlalchemy.dialects.sqlite.insert` on SQLite.
- On first insert for a legacy task, seeds `initial_seq = COUNT(execution_events for task_id) + 1`.
- Allocation and `ExecutionEvent` insert occur inside the **same database transaction**; rollback rolls back both.
- Zero in-memory sequence state; survives process restarts; cascades cleanly on task delete (`ON DELETE CASCADE`).

## 3. Verification
- `test_p704_db_event_seq_survives_restart_with_zero_memory_state`: PASS
- `test_p704_db_event_seq_seeds_from_legacy_events`: PASS
- `test_p704_independent_engines_allocate_unique_monotonic_sequences`: PASS (2 independent SQLAlchemy engines, WAL mode, barrier-synchronized -> exact `1..16`, 0 errors, 0 duplicates)
- `test_p704_event_seq_rollback_does_not_commit_orphan_sequence`: PASS
- `test_p704_task_event_sequences_table_cascades_on_task_delete`: PASS (with `PRAGMA foreign_keys=ON` on SQLite)
- Alembic static PostgreSQL DDL (`alembic upgrade a1c4e9f2b801:b2d5f8a1c309 --sql`): PASS
