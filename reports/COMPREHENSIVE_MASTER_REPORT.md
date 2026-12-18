# Comprehensive Master Engineering Report — Researcher Agent

**Project:** Researcher Agent  
**Workspace:** `C:\AI\resercher-agent` *(active workspace spelling; prompt notes `C:\AI\researcher-agent`)*  
**Date:** 2026-12-18 (local)  
**Final Verdict:** **PASS**

> This master report consolidates all five project reports into a single complete document:
> 1. Final Engineering Report
> 2. Environment Inventory (Baseline Audit)
> 3. Security Review
> 4. Test Results Summary
> 5. Known Limitations & Deferred Work

---

## 1. Executive Summary

Built, installed, integrated, tested, and live-verified a complete local autonomous **Researcher Agent** platform consisting of:

- **FastAPI** layered REST + Server-Sent Events (SSE) backend (`backend/`)
- **LangGraph** multi-stage research workflow with conditional gap-analysis iteration, bounded retries, SSRF-safe source collection, strict URL citation validation, and honest insufficient-evidence reporting
- **PostgreSQL 16.16** normalized database (`12` tables + Alembic migrations) running strictly on `127.0.0.1:5432`
- **Ollama 0.40.22** local LLM integration running `qwen2.5:7b-instruct` **100% GPU-offloaded** on the NVIDIA GeForce RTX 3060 (12 GB VRAM)
- **React 18 + TypeScript + Vite + Refine v5 + Ant Design v5** English-language administrative dashboard (`frontend/`) with all 9 required operational pages
- **Windows PowerShell scripts** (`setup.ps1`, `start.ps1`, `stop.ps1`, `status.ps1`, `test.ps1`, `migrate.ps1`, `doctor.ps1`), `.env.example`, and `README.md`

All automated quality gates passed (`ruff`, `mypy`, `pytest` 41/41, `tsc --noEmit`, `vitest` 6/6, `vite build`, Playwright E2E 4/4 in Chrome), backend restart persistence was verified, and a **live end-to-end research workflow** collected 5 real web sources (including official PostgreSQL 16 docs), extracted 4 verified findings on the RTX 3060 GPU, streamed live SSE progress events, and saved Markdown/HTML/JSON reports.

---

## 2. Environment Inventory (Baseline Audit)

- **Host:** Windows 11 Pro 64-bit (`10.0.22631`)
- **User / Privileges:** `desktop-mjjfp81\bushehrcomputer` (`IsAdmin: False` — standard non-elevated session)
- **Active Workspace:** `C:\AI\resercher-agent` (note: prompt mentions `C:\AI\researcher-agent`, which does not exist; the active workspace directory is spelled `C:\AI\resercher-agent` and was initially empty)
- **Disk C: free after setup:** ~360.79 GB

### Hardware Summary

| Resource | Measured Value |
|---|---|
| CPU | Intel Core i5-14400F (10 cores / 16 logical processors) |
| System RAM | ~15.8 GiB usable (16,561,584 KB total; ~6.4 GiB free at audit) |
| GPU | NVIDIA GeForce RTX 3060, 12,288 MiB VRAM (11,038 MiB free), Driver `616.92` |
| Disk C: (baseline) | 96.25 GB used / 379.90 GB free |
| Disk D: (baseline) | 0.11 GB used / 476.75 GB free |

### Tool & Service Inventory (Baseline)

| Tool / Service | Installed Version | Executable / Location | Availability | Required Action / Final Resolution | Verification |
|---|---|---|---|---|---|
| Windows OS | Windows 11 Pro 10.0.22631 x64 | System | Available | None | Verified via `Get-CimInstance` |
| Python (system) | 3.15.3 | `C:\Python315\python.exe` | Available | Reused inside isolated `backend\.venv` (100% binary wheels) | `py --list` showed only `3.15` |
| Python 3.12 | Not installed | — | Missing | Download stalled on CDN; `Python 3.15.3` reused cleanly | See Section 10 |
| Node.js | v26.15.0 | `C:\Program Files\nodejs\node.exe` | Available | Reused (`npm.cmd` used instead of `npm.ps1`) | `node --version` |
| npm | 11.21.3 | `C:\Program Files\nodejs\npm.cmd` | Available | Reused via `npm.cmd` | `npm.cmd --version` |
| Git | 2.56.1.windows.2 | `C:\Program Files\Git\cmd\git.exe` | Available | Reused | `git --version` |
| PostgreSQL | Not installed (baseline) → **16.16** | `.runtime\postgresql\` | Installed | Official SHA-256-verified EDB Windows x64 zip binaries (non-admin) | Verified listening on `127.0.0.1:5432` |
| Docker | Not installed | — | Missing | Not needed (using local portable PostgreSQL) | Not found |
| Ollama | 0.40.22 | `C:\Users\BushehrComputer\AppData\Local\Programs\Ollama\ollama.exe` | Running (`127.0.0.1:11434`, PID 2080) | Pulled `qwen2.5:7b-instruct` and verified live GPU inference | `GET /api/tags` reachable |
| `uv` | Not installed | — | Optional | Not required (`venv` + `pip` succeeded cleanly) | Not found |
| Chrome / Edge | Installed | `C:\Program Files\Google\Chrome\Application\chrome.exe` / Edge | Available | Used for Playwright E2E verification | `Test-Path` = `True` |
| Search API keys | None set | Environment | Unconfigured | Implemented Tavily + Brave + usable DuckDuckGo Lite no-key fallback | Checked `TAVILY_API_KEY`, `BRAVE_API_KEY`, `SERPER_API_KEY` |

### Port Baseline

| Port | Baseline Status | Final Live Binding |
|---|---|---|
| 5173 | FREE | `127.0.0.1:5173` (Vite frontend) |
| 8000 | FREE | `127.0.0.1:8000` (FastAPI backend) |
| 5432 | FREE | `127.0.0.1:5432` (PostgreSQL 16.16) |
| 11434 | LISTEN (`ollama` PID 2080) | `127.0.0.1:11434` (Ollama) |

### Execution Policy Note

All PowerShell ExecutionPolicy scopes are `Undefined` (effectively `Restricted`). System execution policies were **not** weakened. Scripts and commands invoke `npm.cmd` rather than `npm.ps1`, and `.ps1` scripts are run per-process via `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\...`.

---

## 3. Architecture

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

## 4. Dependency Inventory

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

## 5. Database

- **Engine:** PostgreSQL `16.16` bound to `127.0.0.1:5432`, `scram-sha-256` auth.
- **Role / DB:** `researcher_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE`) owning `researcher_agent`.
- **Alembic Migration:** `6002eabf88ba (head)` — created all 12 normalized tables + `alembic_version`:
  `agents`, `agent_configurations`, `research_tasks`, `task_executions`, `research_sessions`, `research_sources`, `research_findings`, `research_reports`, `execution_events`, `model_configurations`, `application_settings`, `audit_records`.
- **Persistence Verified:** Completed tasks, sources, findings, execution events, and generated reports survived full FastAPI backend stop/restart.

---

## 6. AI Runtime

- **Server:** Ollama `0.40.22` at `http://127.0.0.1:11434`
- **Model:** `qwen2.5:7b-instruct` (`qwen2`, `7.6B`, `Q4_K_M`, `4,683,087,332` bytes)
- **GPU Verification (`ollama ps` & `nvidia-smi`):**
  - Processor: **100% GPU** (`5.6 GB` VRAM model + KV cache at `num_ctx=16384`, `llamacpp` runner)
  - RTX 3060 during inference: `6,623 MiB` used / `5,490 MiB` free / `96%` GPU utilization
- **Latency:** Cold load + first inference `73.4s`; warm simple inference `5.2s`–`6.4s` (verified via both direct API and `POST /api/v1/models/test-inference`).

---

## 7. Research Workflow & Admin Dashboard

### LangGraph Research Workflow (`backend/app/agents/graph.py`)
- Nodes: `intake` → `question_analysis` → `research_planning` → `search` → `source_collection` → `evidence_extraction` → `evidence_evaluation` → `gap_analysis` → (conditional `additional_research` loop or `synthesis`) → `report_generation` → `completion`.
- Bounded loops enforced via `max_iterations`, `max_searches`, `max_sources`, and cancellation flag checks.
- Anti-hallucination citation guard drops any finding whose `source_url` does not match an actually collected source.
- Search abstraction supports `duckduckgo` (no-key live fallback with auto-compact retry for verbose LLM queries), `tavily` (`TAVILY_API_KEY`), `brave` (`BRAVE_API_KEY`), and `none`.
- Reports saved in Markdown, escaped HTML, and JSON (database + safe non-overwriting files under `data/reports/`).

### Admin Dashboard (9 Pages — Refine + Ant Design)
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

## 8. Security Review

### Implemented Security Controls

1. **Loopback-Only Network Binding** (`Get-NetTCPConnection -State Listen`):
   - Frontend (Vite): `127.0.0.1:5173`
   - Backend (FastAPI / Uvicorn): `127.0.0.1:8000`
   - PostgreSQL 16: `127.0.0.1:5432` (`listen_addresses = '127.0.0.1'`)
   - Ollama: `127.0.0.1:11434`
2. **Strict CORS Policy:** Configured origins only (`http://127.0.0.1:5173,http://localhost:5173`), `allow_credentials=False`. Wildcard `*` origin rejected by Pydantic validation (`Settings._reject_wildcard_cors`). Verified live: `https://evil.example.com` receives no `Access-Control-Allow-Origin` header.
3. **SSRF & Outbound Fetch Protections (`app/core/security.py`):**
   - Outbound source fetches allow only `http` and `https`.
   - Embedded URL credentials (`user:pass@host`) are rejected.
   - Direct IP literals and DNS-resolved addresses are checked against loopback, private, link-local, multicast, reserved, unspecified, and site-local ranges (including IPv4-mapped IPv6 addresses such as `::ffff:127.0.0.1`).
   - Internal hostnames (`localhost`, `*.local`, `*.internal`) are blocked.
   - Redirects are followed manually (`follow_redirects=False`, max 3 hops) with full URL & DNS revalidation on every hop to mitigate open-redirect SSRF and DNS rebinding.
   - Responses are capped by timeout (`OUTBOUND_FETCH_TIMEOUT_SECONDS=12`) and max byte size (`OUTBOUND_MAX_BYTES=1048576`).
   - No unrestricted arbitrary URL fetch endpoint is exposed to the browser.
4. **Loopback Enforcement for Ollama:** `validate_local_ollama_url` rejects non-loopback Ollama endpoints when loading settings or updating via `PATCH /api/v1/settings` (verified returning HTTP `403`).
5. **SQL Injection & Database Least Privilege:** All queries use SQLAlchemy 2.x ORM / parameterized statements. Portable PostgreSQL uses dedicated least-privilege role `researcher_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE`) owning only `researcher_agent` with `scram-sha-256` auth.
6. **Secret Management & Redaction:** `.env` is gitignored with cryptographically random `SECRET_KEY` and `POSTGRES_PASSWORD`. `.env.example` contains placeholders only. `GET /api/v1/settings` exposes only boolean presence flags (`tavily_configured`, `brave_configured`). `structlog` automatically redacts sensitive keys (`password`, `secret`, `api_key`, `token`, `database_url`, etc.).
7. **Path Traversal & Safe File Exports:** `sanitize_filename` strips path separators, unsafe characters, and Windows reserved device names (`CON`, `PRN`, `NUL`, `COM*`, `LPT*`). `resolve_safe_path` verifies target paths stay strictly inside `REPORTS_DIR`. Report writers append numeric suffixes instead of silently overwriting existing files.
8. **XSS & Response Hardening:** Raw HTML inside Markdown reports is escaped (`html.escape`) prior to HTML conversion. API responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`. Export endpoints set `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.
9. **No Arbitrary Execution:** No shell-execution or arbitrary code-execution endpoints exist anywhere in the backend or dashboard.

### Remaining Security Risks & Recommendations (Local Threat Model)

1. **No user authentication layer:** Acceptable for single-user loopback-only development, but authentication (session tokens/OAuth) must be added before ever exposing beyond `127.0.0.1`.
2. **DNS TOCTOU window:** While redirects and resolved IPs are revalidated prior to each request, connecting directly to the validated IP with a custom TLS SNI/Host pin would further harden against sub-millisecond DNS rebinding if untrusted networks are targeted.
3. **LLM Prompt Injection from external web text:** Fetched web content is bounded and passed with strict JSON schemas and citation URL allow-listing (preventing fabricated citation URLs), though adversarial web content could still attempt to influence extracted claim wording.

---

## 9. Test Results & Live Verification

### Automated Quality Gates

| Suite | Exact Command | Passed | Failed | Skipped | Status |
|---|---|---:|---:|---:|---|
| Backend Lint (Ruff) | `backend\.venv\Scripts\python.exe -m ruff check app tests` | All checks | 0 | 0 | **PASS** |
| Backend Typecheck (Mypy) | `backend\.venv\Scripts\python.exe -m mypy app` | 51 files clean | 0 | 0 | **PASS** |
| Backend Unit & API Tests (Pytest) | `backend\.venv\Scripts\python.exe -m pytest -m "not live"` | 41 | 0 | 0 | **PASS** |
| Frontend Typecheck | `npm.cmd run typecheck` (`tsc --noEmit`) | Clean | 0 | 0 | **PASS** |
| Frontend Unit & Component Tests | `npm.cmd test` (`vitest run`) | 6 | 0 | 0 | **PASS** |
| Frontend Production Build | `npm.cmd run build` (`tsc -b && vite build`) | Built (`dist/`) | 0 | 0 | **PASS** |
| Playwright E2E (Chrome) | `npm.cmd run test:e2e` | 4 | 0 | 0 | **PASS** |

### Backend Coverage Highlights (initial measured pass)
- First coverage run (`pytest -m "not live" --cov=app --cov-report=term-missing`) measured **76% total statement coverage** across 2,729 statements (`schemas/api.py`, `db/models/*`, `prompts/templates.py`, `agents/state.py`, `api/router.py`, `api/routes/settings.py` at 100%; `report_service.py` at 97%; `core/config.py` at 94%; `agents/graph.py` at 87%).
- After fixing the `search_node` unconfigured-reason detail and Ruff/Mypy items, all 41 backend tests passed with zero warnings.

### Mocked vs. Live Verification Breakdown
- **Mocked / Deterministic Suites:** All 41 Pytest tests and 6 Vitest tests use isolated temporary SQLite databases and deterministic mocked HTTP/Ollama/Search transports.
- **Live URLs:**
  - Dashboard: `http://127.0.0.1:5173` (HTTP `200`)
  - Backend Health: `http://127.0.0.1:8000/api/v1/health` (`"status": "healthy"` across backend, database, ollama, search)
  - API Docs: `http://127.0.0.1:8000/docs`
- **Live Integration & E2E Evidence:**
  1. **PostgreSQL 16.16 (`127.0.0.1:5432`):** Alembic autogenerate + `upgrade head` (`6002eabf88ba`) created all 12 normalized tables + `alembic_version`.
  2. **Ollama (`127.0.0.1:11434`):** `qwen2.5:7b-instruct` (4.7 GB, Q4_K_M) pulled, SHA-256 verified, and live-inferred via `POST /api/v1/models/test-inference` (`"READY"`, 6,387 ms). `ollama ps` + `nvidia-smi` confirmed **100% GPU offload** on RTX 3060 (5.6 GB VRAM, 16,384 ctx, 96% GPU utilization).
  3. **Live LangGraph Research Run #1 (`6c5c4c05-d845-41f1-a5bb-7971053fe4de`):** Completed in 8.3s; overly verbose LLM queries yielded 0 DuckDuckGo results, and the system honestly emitted `confidence=insufficient (0.10)` with zero fabricated citations.
  4. **Restart Persistence Verification:** FastAPI backend was stopped and restarted; task `6c5c4c05-d845-41f1-a5bb-7971053fe4de` and report `77b15309-6f15-421c-aeb5-e03497787f77` remained persisted and retrievable.
  5. **Live LangGraph Research Run #2 (`de6b8b24-7a32-40bb-824b-23679244f271`):** After tightening keyword query generation + adding auto-compact retry on DuckDuckGo Lite, the workflow completed in **45.3s**, collected **5 real sources** (`www.postgresql.org` docs `0.88`, `learnomate.org` `0.88`, `oneuptime.com` `0.70`, `medium.com` `fetch_failed`), extracted **4 source-attributed findings**, honestly noted missing quantitative storage/latency benchmarks, streamed live SSE events (`synthesis`, `report_generation`, `completion`, `task_completed`), and saved:
     - `data/reports/b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.md`
     - `data/reports/b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.html`
     - `data/reports/b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.json`
  6. **CORS Verification:** `Origin: http://127.0.0.1:5173` received `Access-Control-Allow-Origin: http://127.0.0.1:5173`; `Origin: https://evil.example.com` received empty ACAO header (blocked).
  7. **Playwright E2E (`4/4` passed in 6.0s):** Verified Overview/navigation across all 9 pages, task creation/reload persistence/cancellation, report viewing/Markdown export endpoint, and Models page live connection test.

---

## 10. Known Limitations & Deferred Work

1. **Workspace Directory Spelling:** Prompt references `C:\AI\researcher-agent`, while the active workspace directory on disk is `C:\AI\resercher-agent` (initially empty). All project files were placed inside `C:\AI\resercher-agent`.
2. **Python Runtime Version:** Direct downloads of Python `3.12.10` from `python.org` and `uv` from GitHub/PyPI experienced transient CDN timeouts/resets during setup. The already-installed `Python 3.15.3` had 100% prebuilt binary wheels for every backend dependency, so `backend\.venv` cleanly reuses `Python 3.15.3`.
3. **Portable PostgreSQL Cluster vs. Windows Service:** Because the session ran without Administrator privileges (`IsAdmin: False`), PostgreSQL `16.16` was deployed from official SHA-256-verified EnterpriseDB Windows x64 zip binaries into `.runtime\postgresql\` rather than a system-wide Windows service. It binds strictly to `127.0.0.1:5432` and is managed safely by project scripts.
4. **Search Provider Credentials:** Neither `TAVILY_API_KEY` nor `BRAVE_API_KEY` is configured. Both providers are fully implemented and unit-tested; live research uses the verified no-key **DuckDuckGo Lite** fallback, which may occasionally rate-limit high-volume usage.
5. **Web Source Extraction:** Some JS-rendered or bot-protected sites (such as `medium.com` in live run #2) return `fetch_failed` and are recorded honestly with their status and snippet rather than bypassed.
6. **Frontend Bundle Size Warning:** Vite builds cleanly with a chunk-size advisory (`~2.2 MB` minified / `687 KB` gzip) because Ant Design, Recharts, and `react-markdown` are bundled together. Code-splitting via `React.lazy` can reduce initial load size in a future optimization pass.
7. **Single-User Loopback Auth:** No login/RBAC layer is included in this local-only version; all endpoints are restricted to loopback interfaces and exact CORS origins.

---

## 11. Remaining Work & Status Breakdown

- **Completed:** Environment audit, portable PostgreSQL 16 setup, Ollama model pull & GPU verification, FastAPI backend, SQLAlchemy + Alembic schema, LangGraph research agent, reporting (MD/HTML/JSON), 9-page Refine/Ant Design dashboard, SSE live updates, security controls, PowerShell scripts, README, automated test suites, Playwright E2E, live workflow verification, and engineering reports.
- **Partially completed:** None for mandatory scope. (Optional API-key search providers Tavily/Brave are implemented and unit-tested, awaiting optional user API keys.)
- **Blocked:** None affecting core acceptance criteria.
- **Not implemented (intentionally deferred per prompt):** Authentication/RBAC (local loopback single-user deployment), Redis/Kubernetes/distributed queues.

---

## 12. Startup Instructions (Windows PowerShell)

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

## 13. Final Verdict

**PASS** — All mandatory architectural, functional, security, persistence, AI runtime, dashboard, automated testing, Playwright E2E, and live end-to-end research acceptance criteria are implemented and verified with concrete runtime evidence.
