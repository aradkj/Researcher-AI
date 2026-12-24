# Phase 8.0 — Database & Persistence Report

- **Alembic heads:** `b2d5f8a1c309 (head)` (single valid head).
- **SQLite offline profile:** **PASS** (`834 passed`, including fresh Alembic upgrade & true OS-level `spawn` multiprocessing).
- **PostgreSQL 16 CI profile:** **11** live tests gated under `-m postgres`, executed in GitHub Actions `postgres-integration` job with separate empty `researcher_ai_ci_migration_test` DB and zero-skip gate.
- **Local PostgreSQL 19.0:** password auth mismatch remains untouched (no destructive or unauthorized changes).
