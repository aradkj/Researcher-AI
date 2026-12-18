# Phase 2 — Wave 1 Implementation Report
## Safety, Reliability & Data Integrity Remediation

**Project:** Researcher Agent  
**Workspace:** `C:\AI\resercher-agent`  
**Date:** 2026-12-18 (local)  
**Scope:** Wave 1 ONLY (`AUD-H-004`, `AUD-H-005`, `AUD-H-006`, `AUD-M-009`, `AUD-M-010`, `AUD-L-001`, `AUD-L-002`)  
**Verdict:** **PASS**

---

## A. Executive Summary

Wave 1 of the Phase 1 remediation roadmap has been implemented, verified, and regression-tested with zero changes to the database schema, zero Git operations, zero dependency upgrades, and zero premature work on Wave 2 or Wave 3.

### Highlights
- All **7 in-scope findings** are **RESOLVED**.
- Added **`12` new deterministic test functions** covering every scenario in matrix **`W1-01` through `W1-22`**.
- Backend test suite: **`53 passed, 0 failed, 0 skipped`** (`ruff`: 0 errors; `mypy`: 51 files clean).
- Backend coverage improved from **75% → 83%** (`research_service.py`: **31% → 86%**, `dashboard.py`: **42% → 100%**).
- Frontend checks: **`tsc --noEmit` exit 0**, **Vitest `6/6` passed**, **`vite build` exit 0**.
- Real production bug caught and fixed during Wave 1 testing: SQLAlchemy `autoflush=False` prevented `recompute_agent_status` from seeing newly updated task statuses in the same transaction; fixed with explicit `db.flush()` and direct DB query for active `AgentConfiguration`.

### Remaining Limitations
- PostgreSQL integration tests were not re-run live in this step because portable PostgreSQL (`5432`) remained stopped from Phase 1; deterministic SQLite tests validated all lifecycle logic, and no schema migrations were added.
- Waves 2 & 3 items (DDG encoding/parsing, `.org` scoring, prompt injection, claim verification, confidence calibration, node modularization, memory subsystem, etc.) remain intentionally untouched for future waves.

---

## B. Finding-by-Finding Resolution

| Finding | Original Issue | Root Cause Confirmed | Files Changed | Implementation Details | Regression Tests | Status |
|---|---|---|---|---|---|---|
| **AUD-H-004** | Unlimited concurrent LLM & outbound fetch tasks | Module-level `_running_tasks` had no semaphores | `core/config.py`, `schemas/api.py`, `services/settings_service.py`, `services/research_service.py`, `agents/graph.py` | Added `ResearchExecutionManager` owning shared loop-bound `asyncio.Semaphore`s: `max_concurrent_research_tasks` (default `1`, range `1–4`) and `max_concurrent_outbound_fetches` (default `3`, range `1–10`). Waiting tasks stay `queued` until slot acquisition; `finally` always releases capacity. | `test_w1_01_02`, `test_w1_03`, `test_w1_04_14_15_16` | **RESOLVED** |
| **AUD-H-005** | Stuck `running` tasks/executions/agents after restart | No startup recovery sweep in `main.py` lifespan | `services/research_service.py`, `main.py` | Implemented idempotent `recover_interrupted_tasks()` called during FastAPI lifespan startup before serving requests. Marks only `running` tasks/executions as `failed` with `"Interrupted by server restart."` and recomputes affected agent statuses. Leaves `pending`/`queued`/`completed`/`cancelled` untouched. | `test_w1_06_07_08` | **RESOLVED** |
| **AUD-H-006** | Agent enabled flag, default model & active config ignored | `create_research_task`, `start_task`, and `_call_llm_json` ignored DB agent/config | `services/research_service.py`, `agents/graph.py` | Added service-layer `ensure_agent_runnable` (HTTP `409 Conflict` when disabled), `resolve_effective_agent_runtime` querying active `AgentConfiguration` directly (`system_prompt`, validated `temperature` `[0.0, 2.0]`, caps), deterministic model precedence (`explicit task override > agent.default_model > settings default`), and `_validate_model_available` against Ollama `/api/tags` with actionable failure and no silent fallback. | `test_w1_09`, `test_w1_10_11_12`, `test_w1_13` | **RESOLVED** |
| **AUD-M-009** | Blocking sync SQLAlchemy calls inside `async def` routes | `health.py`, `dashboard.py`, `models.py`, `tasks.py`, `research.py` called sync ORM directly on event loop | `api/routes/health.py`, `api/routes/dashboard.py`, `api/routes/models.py`, `api/routes/tasks.py`, `api/routes/research.py`, `services/ollama_service.py` | Converted `get_readiness` to `def` (threadpool). Moved all sync DB reads/writes inside async routes into `asyncio.to_thread(...)` using fresh thread-local `db_session()` instances (never sharing a sync `Session` across threads). Added `_already_validated` flag on `schedule_task_execution` to prevent sync DB access on the loop. | `test_w1_17` + full API suite | **RESOLVED** |
| **AUD-M-010** | Report files written before commit & orphaned on delete | `_persist_final` wrote files inside DB txn; `delete_task` skipped disk cleanup | `services/report_service.py`, `services/research_service.py`, `api/routes/tasks.py` | Implemented two-step persistence: commit DB rows first (0 orphans on rollback), then write MD/HTML/JSON via `_atomic_write_text` (temp file + `fsync` + `os.replace` + partial-write cleanup), then update DB paths (compensating file cleanup if path update fails, or `metadata_json["report_file_error"]` if disk write fails). Implemented `delete_task_with_cleanup` using `delete_report_files_safely` (traversal check, `REPORTS_DIR` containment, shared-reference protection, benign missing files). | `test_w1_18`, `test_w1_19`, `test_w1_20_21` | **RESOLVED** |
| **AUD-L-001** | Agent flipped `idle` while another task ran | Unconditional `agent.status = "idle"` in `_persist_final` | `services/research_service.py` | Replaced with transactional `recompute_agent_status(db, agent_id)` calling `db.flush()` then counting persisted `status == "running"` tasks for that agent. | `test_w1_05` | **RESOLVED** |
| **AUD-L-002** | Flag-only cooperative cancellation | `request_task_cancellation` never cancelled asyncio handle | `services/research_service.py` | Tracked task handles inside `execution_manager`, called `handle.cancel()` for active queued/running tasks, caught `asyncio.CancelledError`, skipped LLM execution when cancelled while queued, shielded final DB persistence (`asyncio.shield`), and made repeated cancel requests idempotent. | `test_w1_04_14_15_16` | **RESOLVED** |

---

## C. Architecture & Lifecycle Changes

### Task State Lifecycle
```text
pending ──(start/auto_start)──▶ queued ──(acquire research_sem)──▶ running ──▶ completed
                                   │                                  │
                                   └──(cancel)──▶ cancelled ◀─────────┘
                                                                      └──(error / timeout / restart recovery)──▶ failed
```

### Key Design Decisions
- **Semaphore Ownership:** Owned by `ResearchExecutionManager` (`execution_manager` singleton), lazily created per running event loop, resized only if config changes, never created per task. Defaults: `max_concurrent_research_tasks=1`, `max_concurrent_outbound_fetches=3`.
- **Agent Configuration Precedence:**
  1. Model: explicit `task.metadata_json["explicit_model_override"]` → `agent.default_model` → `settings.ollama_default_model`
  2. Prompt & temperature: active `AgentConfiguration` → `SYSTEM_RESEARCHER` / `0.2`
  3. Caps: explicit task fields → active `AgentConfiguration` → effective settings
- **DB ↔ Filesystem Consistency Strategy:**
  1. Commit task/execution/report rows first (`*_path = None`).
  2. Atomically write `.md`, `.html`, `.json` via same-directory temp file + `fsync` + `os.replace`. On failure, remove any files created during the attempt and record `metadata_json["report_file_error"]`.
  3. Persist file paths in a second short transaction; if that transaction fails, remove the written files (compensating cleanup).
- **Minimal Frontend Compatibility:** Added `"queued"` filter option & cancel-button support in `TasksPage.tsx` and `TaskDetailPage.tsx`, plus optional `queued_tasks` / `max_concurrent_*` types in `types/api.ts`.

---

## D. Test Evidence

### Backend Quality Gates
```powershell
cd C:\AI\resercher-agent\backend
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app
.\.venv\Scripts\python.exe -m pytest -m "not live" --cov=app --cov-report=term-missing
```
- **Ruff:** `All checks passed!` (exit 0)
- **Mypy:** `Success: no issues found in 51 source files` (exit 0)
- **Pytest:** **`53 passed, 0 failed, 0 skipped`** in `5.57s` (exit 0)
- **Tests added:** `12` new test functions in `backend/tests/test_wave1_reliability.py` covering `W1-01` through `W1-22`
- **Coverage:** **75% → 83%** (`3142` statements, `541` missed)
  - `app/services/research_service.py`: `31%` → **`86%`**
  - `app/api/routes/dashboard.py`: `42%` → **`100%`**
  - `app/api/routes/tasks.py`: `65%` → **`77%`**
  - `app/db/repositories/repositories.py`: `46%` → **`65%`**
  - `app/services/event_service.py`: `61%` → **`72%`**
  - `app/services/report_service.py`: **`93%`**

### Frontend Quality Gates
```powershell
cd C:\AI\resercher-agent\frontend
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
```
- **Typecheck (`tsc --noEmit`):** exit 0
- **Vitest (`vitest run`):** **`6 passed, 0 failed`** in `5.81s` (exit 0)
- **Build (`tsc -b && vite build`):** exit 0 (`dist/` built in `12.21s`; expected chunk-size advisory unchanged)

### Not Executed
- **Live PostgreSQL / Ollama / Playwright E2E:** Portable PostgreSQL (`5432`) and app servers (`8000`, `5173`) were stopped from Phase 1; Wave 1 did not alter schemas or live UI flows and avoided mutating existing application data.

---

## E. Compatibility & Data Safety

- **API compatibility:** Fully preserved. Existing endpoints, status codes, pagination, and response payloads remain backward-compatible (`queued_tasks` and `max_concurrent_*` are additive fields with defaults).
- **Database schema:** **Unchanged.** Only migration `6002eabf88ba_initial_schema.py` exists (`status` columns are `String(32)`, supporting `"queued"` without migration).
- **Existing data & reports:** All 6 pre-existing files in `data/reports/` (`2e5a0202` and `77b15309` sets) remain intact and untouched.
- **Windows compatibility:** Uses `npm.cmd`, `os.replace` on same-directory temp files, and `fsync`; system ExecutionPolicy unchanged.
- **Git safety:** `.git` directory does **not** exist; **zero Git commands** were executed.

---

## F. Remaining Risks (Outside Wave 1 Scope)

- All Phase 1 Wave 2–4 findings (`AUD-H-001`, `AUD-H-002`, `AUD-H-003`, `AUD-H-007`, `AUD-M-001`–`AUD-M-008`, `AUD-M-011`, `AUD-M-012`, `AUD-L-003`–`AUD-L-006`) remain open as scheduled.
- On cancellation during a blocking HTTP call in Ollama itself, cancelling the asyncio task closes the client socket promptly, though Ollama's server-side token generation may briefly finish its current batch before noticing disconnect.

---

## G. Final Verdict

**PASS** — All 7 in-scope Wave 1 findings are resolved with deterministic regression coverage, zero regressions, and intact data/schema safety.

## H. Next Phase Recommendation

**Wave 2 is ready to begin** (search provider UTF-8/snippet parser fixes, redirect provenance & tiered source scoring, prompt-injection delimiters, DNS TOCTOU review, and URL canonicalization). **Wave 2 has NOT been started.**
