# Phase 7.0.6 — PostgreSQL Fixture Architecture Report

## Defect Fixed
`test_pg_alembic_upgrade_head` previously used `pg_engine`, which executed `Base.metadata.create_all(bind=engine)` *before* running Alembic.

## New Separation
File: [test_phase7_0_2_postgres_integration.py](file:///c:/AI/resercher-agent/backend/tests/test_phase7_0_2_postgres_integration.py)
- **`pg_engine`:** ordinary isolated PG integration fixture (CRUD, JSON round-trip, sequencing, rollback, 4-process MP).
- **`pg_empty_migration_engine`:** genuinely empty isolated PG fixture that **refuses to run** if `research_tasks`, `execution_events`, `task_event_sequences`, or `alembic_version` already exist (never calls `create_all`).
- Also added `out_q.close()` + `out_q.join_thread()` and worker termination cleanup in `test_pg_four_process_concurrent_event_sequencing`.
