# Phase 7.0.3 — Backend Test Coverage Report

## 1. Accounting Breakdown
| Category | Collected | Executed | Skipped |
|---|---:|---:|---:|
| Existing valid Phase 7.0.2 tests (`test_phase7_0_2_integrity_remediation.py`) | 24 | 24 | 0 |
| New Phase 7.0.3 backend tests (`test_phase7_0_3_cancellation_and_ordering.py`) | 16 | 16 | 0 |
| **Combined Phase 7.0.2 + 7.0.3 valid backend tests (Gate J >= 40)** | **40** | **40** | **0** |
| Environment-gated PostgreSQL tests (`test_phase7_0_2_postgres_integration.py`) | 4 | 0 | 4 |
| Existing regression tests (prior waves) | 721 | 721 | 0 |
| **Total backend offline suite (`-m "not live"`)** | **765** | **761** | **4** |
| Frontend Vitest suite (4 files) | 28 | 28 | 0 |

## 2. Static & Build Gates
- **Ruff (`ruff check app tests`):** `All checks passed!`
- **Mypy (`mypy app`):** `Success: no issues found in 72 source files`
- **Alembic (`alembic heads`):** `a1c4e9f2b801 (head)` (0 new migrations)
- **Backend Coverage (`--cov=app`):** **`91%`** (`7,847` stmts, `670` miss; `research_service.py` 85%, `event_service.py` 89%, `security.py` 87%, `providers.py` 92%, `search.py` 98%, `source_collection.py` 93%)
- **Frontend (`tsc --noEmit`, `vitest run`, `vite build`):** **PASS** (`28 passed (28)`, built in `7.81s`)
