# Phase 7.0.7 — PostgreSQL CI Architecture Report

## Added GitHub Actions Job: `postgres-integration`
File: [.github/workflows/ci.yml](file:///c:/AI/resercher-agent/.github/workflows/ci.yml)
- Official container image: `postgres:16-alpine` (matches declared PostgreSQL 16 stack).
- Ephemeral CI-only credentials (`ci_test` / `ci_test_only_ephemeral`), never touches developer `.env` or production DB.
- Health check: `pg_isready -U ci_test -d researcher_ai_ci_test` (interval 5s, timeout 5s, retries 10).
- Two distinct isolated databases:
  - `researcher_ai_ci_test` (`TEST_POSTGRES_URL`) — ordinary integration, JSON round-trip, rollback, cancellation idempotency, and true `spawn` multiprocessing.
  - `researcher_ai_ci_migration_test` (`TEST_POSTGRES_MIGRATION_URL`) — genuinely EMPTY database created cleanly before running Alembic `upgrade head`.
- Hard gate: parses `pytest-postgres-junit.xml` and **fails the job if `tests == 0`, `skipped > 0`, `failures > 0`, or `errors > 0`**.
- Preserves existing `backend-quality` (offline SQLite) and `frontend-quality` jobs untouched.
