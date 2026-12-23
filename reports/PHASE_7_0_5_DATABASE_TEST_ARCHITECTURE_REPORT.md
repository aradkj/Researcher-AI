# Phase 7.0.5 — Database Test Architecture Report

## 1. Two Explicit Test Profiles
- **OFFLINE profile (default):** SQLite isolated file/temp DBs with WAL + `busy_timeout=30000`, general backend suite (`-m "not live"`), true Windows `spawn` SQLite multiprocessing tests, real Alembic upgrade from initial schema to head, frontend Vitest + build. Does **not** claim PostgreSQL certification.
- **POSTGRESQL profile (`TEST_POSTGRES_URL`):** Fail-closed target safety guard (`_assert_safe_isolated_pg_target()` refusing `DATABASE_URL` or non-`test` DB names), real Alembic upgrade test, JSON round-trip, cancellation idempotency, event sequence uniqueness, transaction rollback, and 4-process `spawn` multiprocessing test.

## 2. Gated PostgreSQL Tests (`test_phase7_0_2_postgres_integration.py`)
- **Collected:** 6
- **Executed:** 0
- **Skipped:** 6 (`TEST_POSTGRES_URL` unset)
