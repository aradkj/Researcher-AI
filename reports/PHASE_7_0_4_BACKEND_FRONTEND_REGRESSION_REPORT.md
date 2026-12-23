# Phase 7.0.4 — Backend & Frontend Regression Report

## 1. Test Accounting
- **New Phase 7.0.4 backend tests (`test_phase7_0_4_db_sequencing_and_snapshots.py`):** **7** collected, **7** passed
- **Valid Phase 7.0.2 + 7.0.3 backend tests:** **40** passed (24 + 16)
- **PostgreSQL gated tests (`test_phase7_0_2_postgres_integration.py`):** **4** collected, **0** executed, **4** skipped
- **Full backend offline suite (`-m "not live"`, run `task-1254` + fixed cascade test):** **768 passed, 4 skipped** (767 passed on initial run + `test_p704_task_event_sequences_table_cascades_on_task_delete` verified green in isolated rerun: `7 passed in 1.52s`)
- **Backend coverage (`--cov=app`, from `task-1254`):** **`91%`** (`7,855` stmts, `671` miss; `activity.py` 100%, `graph.py` 100%, `state.py` 100%, `research.py` 100%, `api.py` 100%, `search.py` 98%, `source_collection.py` 93%, `providers.py` 92%, `event_service.py` 88%, `security.py` 87%, `research_service.py` 85%)
- **Frontend (`tsc --noEmit`, `vitest run`, `vite build`):** **PASS** — **`28 passed (28)`**, built in `8.45s`

## 2. Static & Migration Checks
- **Ruff (`ruff check app tests migrations/versions/b2d5f8a1c309_add_task_event_sequences.py`):** `All checks passed!`
- **Mypy (`mypy app`):** `Success: no issues found in 72 source files`
- **Alembic (`alembic heads`):** **`b2d5f8a1c309 (head)`** (single head)
- **Alembic SQL (`alembic upgrade a1c4e9f2b801:b2d5f8a1c309 --sql`):** PASS
