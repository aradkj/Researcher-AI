# Final Engineering Report — Researcher Agent

**Project:** Researcher Agent
**Workspace:** `C:\AI\resercher-agent` *(active workspace spelling; prompt notes `C:\AI\researcher-agent`)*
**Date:** 2026-12-18 (local)
**Final Verdict:** **PASS**

---

## A. Executive Summary

Built, installed, integrated, tested, and live-verified a complete local autonomous **Researcher Agent** platform consisting of:

- **FastAPI** layered REST + Server-Sent Events (SSE) backend (`backend/`)
- **LangGraph** multi-stage research workflow with conditional gap-analysis iteration, bounded retries, SSRF-safe source collection, strict URL citation validation, and honest insufficient-evidence reporting
- **PostgreSQL 16.16** normalized database (`12` tables + Alembic migrations) running strictly on `127.0.0.1:5432`
- **Ollama 0.40.22** local LLM integration running `qwen2.5:7b-instruct` **100% GPU-offloaded** on the NVIDIA GeForce RTX 3060 (12 GB VRAM)
- **React 18 + TypeScript + Vite + Refine v5 + Ant Design v5** English-language administrative dashboard (`frontend/`) with all 9 required operational pages
- **Windows PowerShell scripts** (`setup.ps1`, `start.ps1`, `stop.ps1`, `status.ps1`, `test.ps1`, `migrate.ps1`, `doctor.ps1`), `.env.example`, and `README.md`

All automated quality gates passed (`ruff`, `mypy`, `pytest` 41/41, `tsc --noEmit`, `vitest` 6/6, `vite build`, Playwright E2E 4/4 in Chrome), backend restart persistence was verified, and a **live end-to-end research workflow** collected 5 real web sources (including official PostgreSQL 16 docs), extracted 4 verified findings on the RTX 3060 GPU, streamed live SSE progress events, and saved Markdown/HTML/JSON reports.

---

## B. Environment Inventory

Full baseline details are documented in [ENVIRONMENT_INVENTORY.md](./ENVIRONMENT_INVENTORY.md).

- **OS:** Microsoft Windows 11 Pro 64-bit (`10.0.22631`), standard user (`IsAdmin: False`)
- **CPU / RAM / GPU:** Intel Core i5-14400F (10C/16T) / 16 GB RAM / NVIDIA GeForce RTX 3060 12 GB (Driver `616.92`)
- **Disk C: free after setup:** ~360.79 GB
- **Python:** `3.15.3` (`C:\Python315\python.exe`, isolated in `backend\.venv`)
- **Node.js / npm:** `v26.15.0` / `npm.cmd 11.21.3`
- **Git:** `2.56.1.windows.2`
- **PostgreSQL:** `16.16` (official EDB Windows x64 zip binaries, SHA-256 verified, portable `.runtime\postgresql\`)
- **Ollama:** `0.40.22` (`127.0.0.1:11434`, model `qwen2.5:7b-instruct` pulled & verified)
- **Browser:** Google Chrome (used by Playwright E2E)

---

## C. Architecture

```text
React + Vite + Refine + Ant Design (127.0.0.1:5173)
        │  REST (/api/v1/*) + SSE (/api/v1/activity/stream, /tasks/{id}/events)
        ▼
FastAPI Backend (127.0.0.1:8000)
  ├── api/routes/       (health, dashboard, agents, tasks, research, reports, sources, activity, models, settings)
  ├── services/         (research_service, ollama_service, settings_service, report_service, event_service)
  ├── agents/           (LangGraph state machine, prompts, SSRF-safe web extractor)
  ├── integrations/     (OllamaClient, SearchProvider: DuckDuckGo Lite / Tavily / Brave)
  ├── core/             (config, logging w/ redaction, security/SSRF/paths, exceptions)
  └── db/               (SQLAlchemy 2.x models, repositories, session, Alembic migrations)
        │                                 │                              │
        ▼                                 ▼                              ▼
PostgreSQL 16.16                   Ollama 0.40.22               Web Search Providers
(127.0.0.1:5432)                 (127.0.0.1:11434)           (DDG Lite active; Tavily/Brave ready)
```

---

## D. Dependency Inventory

### Backend (`backend\.venv`, Python `3.15.3`)
- `fastapi 0.168.3`, `uvicorn 0.58.0`, `pydantic 2.14.4`, `pydantic-settings 2.16.4`, `python-dotenv 1.2.4`
- `langgraph 1.3.5`, `langchain-core 1.9.5`, `langchain-ollama 1.2.0`
- `sqlalchemy 2.1.10`, `alembic 1.20.1`, `psycopg 3.3.10`, `psycopg-binary 3.3.10`
- `httpx 0.29.0`, `sse-starlette 3.8.0`, `python-multipart 0.0.37`, `structlog 25.5.0`, `tenacity 9.2.1`
- `beautifulsoup4 4.15.0`, `markdown 3.11.4`
- `pytest 9.2.0`, `pytest-asyncio 1.5.0`, `pytest-cov 7.1.0`, `ruff 0.17.8`, `mypy 1.20.2`

### Frontend (`frontend/package.json`)
- `react ^18.3.1`, `react-dom ^18.3.1`, `typescript ^5.8.2`, `vite ^6.2.2` (resolved `6.4.6`)
- `@refinedev/core ^5.0.12`, `@refinedev/antd ^6.0.3`, `@refinedev/react-router ^2.0.4`, `@tanstack/react-query ^5.81.5`, `react-router ^7.4.0`
- `antd ^5.24.6`, `@ant-design/icons ^5.6.1`, `dayjs ^1.11.13`
- `recharts ^2.15.1`, `react-markdown ^9.0.3`, `remark-gfm ^4.0.1`
- `vitest ^3.0.9`, `@testing-library/react ^16.2.0`, `@testing-library/jest-dom ^6.6.3`, `@playwright/test ^1.51.1`

---

## E. Database

- **Engine:** PostgreSQL `16.16` bound to `127.0.0.1:5432`, `scram-sha-256` auth.
- **Role / DB:** `researcher_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE`) owning `researcher_agent`.
- **Alembic Migration:** `6002eabf88ba (head)` — created all 12 normalized tables + `alembic_version`:
  `agents`, `agent_configurations`, `research_tasks`, `task_executions`, `research_sessions`, `research_sources`, `research_findings`, `research_reports`, `execution_events`, `model_configurations`, `application_settings`, `audit_records`.
- **Persistence Verified:** Completed tasks, sources, findings, execution events, and generated reports survived full FastAPI backend stop/restart.

---

## F. AI Runtime

- **Server:** Ollama `0.40.22` at `http://127.0.0.1:11434`
- **Model:** `qwen2.5:7b-instruct` (`qwen2`, `7.6B`, `Q4_K_M`, `4,683,087,332` bytes)
- **GPU Verification (`ollama ps` & `nvidia-smi`):**
  - Processor: **100% GPU** (`5.6 GB` VRAM model + KV cache at `num_ctx=16384`, `llamacpp` runner)
  - RTX 3060 during inference: `6,623 MiB` used / `5,490 MiB` free / `96%` GPU utilization
- **Latency:** Cold load + first inference `73.4s`; warm simple inference `5.2s`–`6.4s` (verified via both direct API and `POST /api/v1/models/test-inference`).

---

## G. Research Workflow

Implemented in `backend/app/agents/graph.py` with typed state (`ResearchGraphState`):
- Nodes: `intake` → `question_analysis` → `research_planning` → `search` → `source_collection` → `evidence_extraction` → `evidence_evaluation` → `gap_analysis` → (conditional `additional_research` loop or `synthesis`) → `report_generation` → `completion`.
- Bounded loops enforced via `max_iterations`, `max_searches`, `max_sources`, and cancellation flag checks.
- Anti-hallucination citation guard drops any finding whose `source_url` does not match an actually collected source.
- Search abstraction supports `duckduckgo` (no-key live fallback with auto-compact retry for verbose LLM queries), `tavily` (`TAVILY_API_KEY`), `brave` (`BRAVE_API_KEY`), and `none`.
- Reports saved in Markdown, escaped HTML, and JSON (database + safe non-overwriting files under `data/reports/`).

---

## H. Dashboard

All 9 required English-language pages implemented with Refine + Ant Design and connected strictly to real backend APIs:
1. **Overview** (`/`) — live system/DB/Ollama/search status, active model, real KPIs, Recharts bar chart, recent reports, recent activity, live SSE status indicator
2. **Agents** (`/agents`) — listing, config inspection drawer, enable/disable toggle, run history
3. **Tasks** (`/tasks`, `/tasks/:id`) — search/filter table, create modal, cancel/retry/delete with confirmation, full tabbed task details & live SSE timeline
4. **Research** (`/research`) — dedicated research submission UI with live model list, search provider status, depth/search/source limits
5. **Reports** (`/reports`, `/reports/:id`) — search/confidence filter, `react-markdown` rendering, Markdown/HTML/JSON export buttons
6. **Sources** (`/sources`) — filterable collected source records with domain, status, quality score, task link
7. **Activity Logs** (`/activity`) — persisted execution events with live SSE feed and filters (severity, event type, task ID, time range)
8. **Models** (`/models`) — Ollama status, discovered models table, default selector, Test Connection, Test Inference
9. **Settings** (`/settings`) — validated form persisting non-secret overrides; read-only security & API-key presence indicators

---

## I. Security

See [SECURITY_REVIEW.md](./SECURITY_REVIEW.md). Key verified controls: loopback-only bindings, strict non-wildcard CORS, SSRF + redirect revalidation + DNS/IP filtering, loopback-only Ollama enforcement, parameterized ORM queries, least-privilege DB user, secret redaction in logs/API, safe filenames & path traversal prevention, HTML escaping, security headers, and no arbitrary shell execution endpoints.

---

## J. Test Results

See [TEST_RESULTS.md](./TEST_RESULTS.md) for full details and mocked-vs-live breakdown:
- Ruff: **PASS** (0 errors)
- Mypy: **PASS** (51 source files clean)
- Pytest: **PASS** (`41 passed, 0 failed, 0 skipped`)
- Frontend `typecheck`: **PASS**
- Frontend Vitest: **PASS** (`6 passed, 0 failed`)
- Frontend production build: **PASS**
- Playwright E2E (Google Chrome): **PASS** (`4 passed, 0 failed`)

---

## K. Live Verification

- Dashboard: `http://127.0.0.1:5173` (HTTP `200`)
- Backend Health: `http://127.0.0.1:8000/api/v1/health` (`"status": "healthy"` across backend, database, ollama, search)
- API Docs: `http://127.0.0.1:8000/docs`
- Live Run #1 (`6c5c4c05-d845-41f1-a5bb-7971053fe4de`): honest `insufficient (0.10)` report when initial verbose queries got 0 hits; survived backend restart.
- Live Run #2 (`de6b8b24-7a32-40bb-824b-23679244f271`): **45.3s**, **5 real sources** (`www.postgresql.org` docs `0.88`, `learnomate.org` `0.88`, `oneuptime.com` `0.70`, `medium.com` `fetch_failed`), **4 verified findings**, live SSE events streamed, reports persisted to:
  - `data/reports/b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.md`
  - `data/reports/b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.html`
  - `data/reports/b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.json`

---

## L. Remaining Work

- **Completed:** Environment audit, portable PostgreSQL 16 setup, Ollama model pull & GPU verification, FastAPI backend, SQLAlchemy + Alembic schema, LangGraph research agent, reporting (MD/HTML/JSON), 9-page Refine/Ant Design dashboard, SSE live updates, security controls, PowerShell scripts, README, automated test suites, Playwright E2E, live workflow verification, and engineering reports.
- **Partially completed:** None for mandatory scope. (Optional API-key search providers Tavily/Brave are implemented and unit-tested, awaiting optional user API keys.)
- **Blocked:** None affecting core acceptance criteria. See [KNOWN_LIMITATIONS.md](./KNOWN_LIMITATIONS.md) for Python 3.12 CDN reset and non-admin portable PostgreSQL details.
- **Not implemented (intentionally deferred per prompt):** Authentication/RBAC (local loopback single-user deployment), Redis/Kubernetes/distributed queues.

---

## M. Startup Instructions (Windows PowerShell)

```powershell
# Diagnostics
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\doctor.ps1

# Setup (idempotent)
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1

# Start stack (PostgreSQL if needed, migrations, backend 127.0.0.1:8000, frontend 127.0.0.1:5173)
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1

# Status
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\status.ps1

# Tests (add -IncludeE2E when stack is running)
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\test.ps1

# Stop ONLY project-started processes
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop.ps1
```

---

## N. Final Verdict

**PASS** — All mandatory architectural, functional, security, persistence, AI runtime, dashboard, automated testing, Playwright E2E, and live end-to-end research acceptance criteria are implemented and verified with concrete runtime evidence.
