# Phase 8.1 — Regression Report

## 1. Backend Quality Gates (Executed in Phase 8.1)

| Check | Result | Details |
|---|---|---|
| `pytest -m "not live" --cov=app` | **PASS** | `847 passed, 11 skipped, 1 warning in 42.10s` |
| Coverage (`app/`) | **92%** | `7,885` statements, `670` missed, 32 files at 100% |
| `mypy app` | **PASS** | `Success: no issues found in 72 source files` |
| `ruff check app tests` | **PASS** | `All checks passed!` |
| `ruff check .` | **3 pre-existing warnings/errors** | Inside `migrations/env.py` and `migrations/versions/6002eabf88ba_initial_schema.py` only (0 in `app/` or `tests/`) |
| `alembic heads` | **PASS** | `b2d5f8a1c309 (head)` |

## 2. Skipped Tests

- `11 skipped` — all in `tests/test_phase7_0_2_postgres_integration.py` (`TEST_POSTGRES_URL not set; PostgreSQL integration tests require an isolated PG instance.`).

## 3. Delta vs Phase 8.0

- Tests increased from `834` to **`847` passed** (`+13` new tests in [test_phase8_1_pg_catalog_certification.py](file:///C:/AI/resercher-agent/backend/tests/test_phase8_1_pg_catalog_certification.py)).
- Coverage unchanged at **`92%`**.
