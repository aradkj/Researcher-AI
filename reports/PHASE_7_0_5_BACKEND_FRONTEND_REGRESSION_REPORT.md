# Phase 7.0.5 — Backend & Frontend Regression Report

## 1. Test Counts
- **New Phase 7.0.5 backend tests (`test_phase7_0_5_multiprocess_and_integrity.py`):** **15 passed** (including **7** true OS-level multiprocessing scenarios using 2–4 distinct Windows `spawn` processes)
- **PostgreSQL gated tests (`test_phase7_0_2_postgres_integration.py`):** **6 collected, 0 executed, 6 skipped**
- **Full backend offline suite (`-m "not live"`):** **`783 passed, 6 skipped, 2 warnings in 43.69s`**
- **Backend coverage (`--cov=app`):** **`91%`** (`7,881` stmts, `680` miss; `db/session.py` 96%, `activity.py` 100%, `graph.py` 100%, `state.py` 100%, `research.py` 100%, `api.py` 100%, `search.py` 98%, `source_collection.py` 93%, `providers.py` 92%, `research_service.py` 85%, `event_service.py` 83%)
- **Frontend (`tsc --noEmit`, `vitest run`, `vite build`):** **PASS** — **`28 passed (28)`**, built in `7.34s`

## 2. Static & Migration Checks
- **Ruff:** `All checks passed!`
- **Mypy:** `Success: no issues found in 72 source files`
- **Alembic heads:** `b2d5f8a1c309 (head)` (single valid head)
- **Honest note:** New Phase 7.0.5 backend count is 15 high-signal tests (not 30); combined Phase 7.0.2–7.0.5 new backend tests = `24 + 16 + 7 + 15 = 62` passed offline.
