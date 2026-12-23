# Phase 7.0.7 — Test Profile Architecture Report

- Added explicit pytest marker `postgres` in [pyproject.toml](file:///c:/AI/resercher-agent/backend/pyproject.toml).
- **PROFILE A — OFFLINE:** `pytest -m "not live"` (SQLite, no external PG required).
- **PROFILE B — POSTGRESQL:** `pytest -m postgres -v` with `TEST_POSTGRES_URL` & `TEST_POSTGRES_MIGRATION_URL` (11 tests collected; CI enforces 0 skipped).
- **PROFILE C — FULL CI:** `backend-quality` + `frontend-quality` + `postgres-integration`.
