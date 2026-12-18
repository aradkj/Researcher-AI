# Test Results Summary

**Execution Date:** 2026-12-18 (local)
**Environment:** Windows 11 Pro x64, Python 3.15.3 (`backend\.venv`), Node.js v26.15.0, PostgreSQL 16.16, Ollama 0.40.22 (`qwen2.5:7b-instruct` on RTX 3060 12 GB), Google Chrome (Playwright)

## Automated Quality Gates

| Suite | Exact Command | Passed | Failed | Skipped | Status |
|---|---|---:|---:|---:|---|
| Backend Lint (Ruff) | `backend\.venv\Scripts\python.exe -m ruff check app tests` | All checks | 0 | 0 | **PASS** |
| Backend Typecheck (Mypy) | `backend\.venv\Scripts\python.exe -m mypy app` | 51 files clean | 0 | 0 | **PASS** |
| Backend Unit & API Tests (Pytest) | `backend\.venv\Scripts\python.exe -m pytest -m "not live"` | 41 | 0 | 0 | **PASS** |
| Frontend Typecheck | `npm.cmd run typecheck` (`tsc --noEmit`) | Clean | 0 | 0 | **PASS** |
| Frontend Unit & Component Tests | `npm.cmd test` (`vitest run`) | 6 | 0 | 0 | **PASS** |
| Frontend Production Build | `npm.cmd run build` (`tsc -b && vite build`) | Built (`dist/`) | 0 | 0 | **PASS** |
| Playwright E2E (Chrome) | `npm.cmd run test:e2e` | 4 | 0 | 0 | **PASS** |

## Coverage Highlights (Backend, initial measured pass)

- First coverage run (`pytest -m "not live" --cov=app --cov-report=term-missing`) measured **76% total statement coverage** across 2,729 statements (`schemas/api.py`, `db/models/*`, `prompts/templates.py`, `agents/state.py`, `api/router.py`, `api/routes/settings.py` at 100%; `report_service.py` at 97%; `core/config.py` at 94%; `agents/graph.py` at 87%).
- After fixing the `search_node` unconfigured-reason detail and Ruff/Mypy items, all 41 backend tests passed with zero warnings.

## Mocked vs. Live Verification Distinction

- **Mocked / Deterministic Suites:** All 41 Pytest tests and 6 Vitest tests use isolated temporary SQLite databases and deterministic mocked HTTP/Ollama/Search transports.
- **Live Integration & E2E Verified:**
  1. **PostgreSQL 16.16 (`127.0.0.1:5432`)**: Alembic autogenerate + `upgrade head` (`6002eabf88ba`) created all 12 normalized tables + `alembic_version`.
  2. **Ollama (`127.0.0.1:11434`)**: `qwen2.5:7b-instruct` (4.7 GB, Q4_K_M) pulled, SHA-256 verified, and live-inferred via `POST /api/v1/models/test-inference` (`"READY"`, 6,387 ms). `ollama ps` + `nvidia-smi` confirmed **100% GPU offload** on RTX 3060 (5.6 GB VRAM, 16,384 ctx, 96% GPU utilization).
  3. **Live LangGraph Research Run #1 (`6c5c4c05-d845-41f1-a5bb-7971053fe4de`)**: Completed in 8.3s; overly verbose LLM queries yielded 0 DuckDuckGo results, and the system honestly emitted `confidence=insufficient (0.10)` with zero fabricated citations.
  4. **Restart Persistence Verification**: FastAPI backend was stopped and restarted; task `6c5c4c05-d845-41f1-a5bb-7971053fe4de` and report `77b15309-6f15-421c-aeb5-e03497787f77` remained persisted and retrievable.
  5. **Live LangGraph Research Run #2 (`de6b8b24-7a32-40bb-824b-23679244f271`)**: After tightening keyword query generation + adding auto-compact retry on DuckDuckGo Lite, the workflow completed in **45.3s**, collected **5 real sources** (including official `www.postgresql.org` docs scored `0.88`), extracted **4 source-attributed findings**, honestly noted missing quantitative storage/latency benchmarks, streamed live SSE events (`synthesis`, `report_generation`, `completion`, `task_completed`), and saved Markdown, HTML, and JSON reports to `data/reports/`.
  6. **CORS Verification**: `Origin: http://127.0.0.1:5173` received `Access-Control-Allow-Origin: http://127.0.0.1:5173`; `Origin: https://evil.example.com` received empty ACAO header (blocked).
  7. **Playwright E2E (`4/4` passed in 6.0s)**: Verified Overview/navigation across all 9 pages, task creation/reload persistence/cancellation, report viewing/Markdown export endpoint, and Models page live connection test.
