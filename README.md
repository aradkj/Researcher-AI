# Researcher Agent

Local autonomous multi-stage research system powered by **FastAPI**, **LangGraph**, **PostgreSQL 16**, **Ollama**, and a **React + TypeScript + Vite + Refine + Ant Design** administrative dashboard.

All services bind strictly to loopback interfaces (`127.0.0.1` / `localhost`).

## Architecture

- **Frontend (`frontend/`)**: React 18, TypeScript, Vite, Refine v5, Ant Design v5, React Router v7, Recharts, `react-markdown`, Server-Sent Events (SSE) live updates.
- **Backend (`backend/`)**: FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, psycopg v3, LangGraph, structlog, `sse-starlette`, httpx, BeautifulSoup4.
- **Database**: PostgreSQL 16 (`127.0.0.1:5432`) storing agents, configurations, research tasks, execution attempts, LangGraph session state, sources, findings, reports, events, models, settings, and audit records.
- **Local AI Runtime**: Ollama (`http://127.0.0.1:11434`) discovered dynamically; default model `qwen2.5:7b-instruct` (configurable).
- **Search Providers**: Configurable abstraction supporting **DuckDuckGo Lite** (no-key fallback), **Tavily** (`TAVILY_API_KEY`), **Brave Search** (`BRAVE_API_KEY`), or disabled (`none`).

## LangGraph Research Workflow

1. `intake` — normalize and validate question
2. `question_analysis` — identify objective and decompose into subquestions
3. `research_planning` — formulate methodology and targeted search queries
4. `search` — execute searches via the configured provider (no fabricated results)
5. `source_collection` — deduplicate, SSRF-validate, fetch, and score sources
6. `evidence_extraction` — extract factual claims strictly tied to collected URLs
7. `evidence_evaluation` — detect contradictions, assess confidence, identify gaps
8. `gap_analysis` — conditional routing to `additional_research` (bounded by iteration/search limits) or `synthesis`
9. `synthesis` — produce evidence-backed executive summary and uncertainty notes
10. `report_generation` — build Markdown, HTML, and JSON artifacts
11. `completion` — persist results and emit final SSE event

## Quick Start (Windows PowerShell)

Note: If Windows PowerShell script execution policy is `Restricted` / `Undefined`, run scripts per-process without altering system policy:

```powershell
# 1. Setup environment, .env, venv, node_modules, and portable PostgreSQL (idempotent)
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1

# 2. Start PostgreSQL (if portable), apply Alembic migrations, launch backend & frontend
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1

# 3. Inspect service health and ports
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\status.ps1

# 4. Run diagnostics
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\doctor.ps1

# 5. Stop ONLY project-started processes
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop.ps1
```

## Service URLs (Loopback Only)

| Service | URL |
|---|---|
| Admin Dashboard | http://127.0.0.1:5173 |
| Backend Health API | http://127.0.0.1:8000/api/v1/health |
| OpenAPI / Swagger Docs | http://127.0.0.1:8000/docs |
| PostgreSQL | `127.0.0.1:5432` |
| Ollama | `http://127.0.0.1:11434` |

## Configuration

Copy `.env.example` to `.env` (done automatically by `scripts\setup.ps1` with strong locally generated secrets). Key variables:

- `DATABASE_URL` / `POSTGRES_*` — PostgreSQL loopback connection
- `OLLAMA_BASE_URL` — must be loopback (`127.0.0.1`, `localhost`, or `::1`)
- `OLLAMA_DEFAULT_MODEL` — e.g. `qwen2.5:7b-instruct`
- `SEARCH_PROVIDER` — `duckduckgo`, `tavily`, `brave`, or `none`
- `TAVILY_API_KEY` / `BRAVE_API_KEY` — optional API keys (never returned by the API or logged)
- `CORS_ORIGINS` — exact frontend origins (wildcard `*` is rejected)

## Testing

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\test.ps1
# Include Playwright E2E (with stack running):
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\test.ps1 -IncludeE2E
```

## Security Model

- All services bind strictly to `127.0.0.1` / `localhost`.
- CORS allows only configured local origins (no wildcards).
- Outbound source fetches enforce HTTP/HTTPS only, reject embedded credentials, block loopback/private/link-local/reserved IPs (including IPv4-mapped IPv6), revalidate every redirect hop (max 3), and cap response sizes and timeouts.
- File exports and report persistence use safe filename sanitization and `resolve_safe_path` traversal guards; existing report files are never silently overwritten.
- Secrets are redacted in structured logs and never exposed in API responses.
- No arbitrary shell execution endpoints exist.
- See `reports/SECURITY_REVIEW.md` for full details.

## Troubleshooting

- **`npm.ps1` blocked by execution policy**: Use `npm.cmd` directly.
- **Ollama unreachable**: Confirm Ollama desktop/service is listening on `127.0.0.1:11434` and at least one model is pulled (`ollama list`).
- **Search rate-limited**: DuckDuckGo Lite may rate-limit automated queries; configure `TAVILY_API_KEY` or `BRAVE_API_KEY` in `.env` for reliable high-volume search.
