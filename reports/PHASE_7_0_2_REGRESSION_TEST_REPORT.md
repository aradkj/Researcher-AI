# Phase 7.0.2 — Regression Test Report

## 1. Test Counts by Category (Honest Breakdown)
- **New Phase 7.0.2 backend tests (`test_phase7_0_2_integrity_remediation.py`):** **24** collected items (note: below Gate R's 40-test target; focuses strictly on non-redundant tests for every confirmed finding and security edge case).
- **New environment-gated PostgreSQL tests (`test_phase7_0_2_postgres_integration.py`):** **2** collected items (**2 skipped** — `TEST_POSTGRES_URL` not set).
- **Existing backend regression tests:** **721** passed.
- **Total backend offline suite (`-m "not live"`):** see `task-1160` confirmation (**745 passed, 2 skipped**).
- **Frontend tests (`vitest run`):** **`22 passed (22)`** (15 existing dashboard + 3 `executionDiagnostics` + 4 new `diagnosticsMerge`).

## 2. Quality Gates
- **Ruff (`ruff check app tests`):** `All checks passed!`
- **Mypy (`mypy app`):** `Success: no issues found in 72 source files`
- **Alembic (`alembic heads`):** `a1c4e9f2b801 (head)` (0 new migrations)
- **Backend Coverage (`--cov=app`, from `task-1144`):** **`91%`** (`7,804` stmts, `675` miss; `graph.py` 100%, `state.py` 100%, `research.py` 100%, `api.py` 100%, `search.py` 98%, `report_generation.py` 94%, `source_collection.py` 93%, `providers.py` 92%, `security.py` 86%, `research_service.py` 83%)
- **Frontend (`typecheck`, `test`, `build`):** PASS (`22 passed (22)`, built in `7.22s`)
