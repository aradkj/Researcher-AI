# Phase 7.0 — Runtime Validation Report

## 1. Environment & Verified Tooling
- **OS:** Windows (PowerShell 5.1)
- **Python (backend `.venv`):** `3.15.3-final-0` (reported by pytest coverage header)
- **Backend offline suite:** `662 passed in 25.39s`, `91%` coverage
- **Static checks:** `ruff` passed, `mypy` passed (72 files), `alembic heads` at `a1c4e9f2b801 (head)`
- **Frontend:** `typecheck` PASS, `vitest` 15/15 PASS, `build` PASS (`7.33s`)

## 2. Unexecuted / Unavailable Runtime Validations (Honest Disclosure)
| Validation | Status | Reason |
|---|---|---|
| Live PostgreSQL integration (`127.0.0.1:5432`) | **NOT RUN** | PostgreSQL port `5432` was unreachable locally during this session. |
| Live search provider tests (DDG Lite, Tavily, Brave) | **NOT RUN** | Excluded by `-m "not live"`; no paid API calls performed. |
| Automated GitHub Actions CLI polling | **NOT RUN** | `gh` CLI is not installed in this environment. Remote CI must be checked on GitHub after push. |
| Live Ollama inference against `qwen3.5:9b` | **NOT RUN** | Outside Phase 7.0 deterministic execution core scope. |

## 3. Conclusion
All deterministic, offline, transport-mocked, and full-graph checks executed and passed. Live infrastructure validations remain honestly marked NOT RUN.
