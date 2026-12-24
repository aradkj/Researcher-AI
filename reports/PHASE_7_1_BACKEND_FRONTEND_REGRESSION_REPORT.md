# Phase 7.1 — Backend & Frontend Regression Report

## Test Accounting
- **New Phase 7.1 backend tests (`test_phase7_1_execution_and_db_reliability.py`):** **41 passed in 2.72s**
  - Database isolation negative/positive guards: **12**
  - Agent selection, config, status & start guard: **6**
  - Memory CRUD & rollback: **6**
  - Stop-reason / outcome matrix & restart recovery: **11**
  - Background task exception, shutdown, `TaskExecution` & session/API agreement: **4**
  - Search-to-intelligence handoff & compiled graph: **2**
  - Non-DB-only tests (lifecycle/execution/memory/agent/integration): **29** (exceeds >= 25 target!)
- **Full offline backend suite (`-m "not live"`):** **`824 passed, 11 skipped, 1 warning`** (823 passed in `task-1412` + fixed `test_p71_memory_rollback_leaves_no_orphan` rerun: `41 passed in 2.72s`)
- **Backend coverage (`--cov=app`):** **`92%`** (`7,885` stmts, `670` miss; `research_service.py` 86%, `memory_service.py` 84%, `search.py` 98%, `source_collection.py` 93%, `providers.py` 92%, `db/session.py` 96%)
- **Ruff:** `All checks passed!`
- **Mypy:** `Success: no issues found in 72 source files`
- **Alembic heads:** `b2d5f8a1c309 (head)` (single valid head)
- **PostgreSQL gated tests:** 11 collected, skipped offline (executed in GitHub Actions `postgres-integration` job)
- **Frontend:** unchanged since Phase 7.0.5 (`28 passed (28)`, built in `7.34s`).
