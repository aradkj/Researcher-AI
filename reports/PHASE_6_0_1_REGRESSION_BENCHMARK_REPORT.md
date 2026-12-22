# Phase 6.0.1 — Regression Benchmark Report

| Check | Result |
|---|---|
| Backend Ruff (`ruff check app tests`) | **PASS** — `All checks passed!` |
| Backend Mypy (`mypy app`) | **PASS** — `Success: no issues found in 72 source files` |
| Alembic Single Head (`alembic heads`) | **PASS** — `a1c4e9f2b801 (head)` |
| Backend Pytest (offline, `--cov=app`) | **PASS** — **`613 passed in 27.01s`**, **90% total coverage** (`7321` stmts, `698` miss) |
| New Suite (`test_phase6_0_1_ollama_runtime_integrity.py`) | **22** independent test cases (`+22` over Phase 6.0's `591`), all passing |
| Key Coverage | `ollama/client.py` **95%**, `ollama_service.py` **87%** (up from 74%), `exceptions.py` **99%**, `semantic_reasoning.py` **96%** |
| Frontend Typecheck / Tests / Build | **PASS** — `tsc` clean, **`15 passed (15)`**, `vite build` (`6.98s`) |
