# Phase 6.0.2 — Regression Benchmark Report

| Check | Result |
|---|---|
| Backend Ruff (`ruff check app tests`) | **PASS** — `All checks passed!` |
| Backend Mypy (`mypy app`) | **PASS** — `Success: no issues found in 72 source files` |
| Alembic Single Head (`alembic heads`) | **PASS** — `a1c4e9f2b801 (head)` |
| Backend Pytest (offline, `--cov=app`) | **PASS** — **`637 passed in 25.23s`**, **91% total coverage** (`7325` stmts, `693` miss) |
| New Suite (`test_phase6_0_2_ollama_service_integration.py`) | **24** independent Pytest items (`+24` over Phase 6.0.1's `613`) |
| Key Coverage | `ollama_service.py` **93%** (up from 87%), `ollama/client.py` **95%**, `exceptions.py` **99%**, `semantic_reasoning.py` **96%** |
| Frontend Typecheck / Tests / Build | **PASS** — `tsc` clean, **`15 passed (15)`**, `vite build` (`6.95s`) |
