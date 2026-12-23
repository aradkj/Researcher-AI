# Phase 7.0.7 — Database Isolation & Safety Report

- Added fail-closed `_assert_safe_isolated_pg_target()` refusing `DATABASE_URL` or any DB name not containing `test`.
- `pg_engine` (ordinary integration) and `pg_empty_migration_engine` (empty DB migration certification) are strictly separated.
- `pg_empty_migration_engine` refuses to run if `research_tasks`, `execution_events`, `task_event_sequences`, or `alembic_version` already exist and never calls `Base.metadata.create_all()`.
- CI credentials are ephemeral and scoped strictly to the `postgres:16-alpine` service container.
