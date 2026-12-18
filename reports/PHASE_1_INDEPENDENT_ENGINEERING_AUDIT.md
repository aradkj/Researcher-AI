# Phase 1 — Independent Comprehensive Engineering Audit & Research Quality Certification

**Project:** Researcher Agent  
**Workspace:** `C:\AI\resercher-agent`  
**Audit Date:** 2026-12-18 (local)  
**Mode:** **AUDIT ONLY** *(zero application source code, dependencies, schemas, DB data, Git state, or existing reports were modified)*  
**Overall Verdict:** **PASS WITH FINDINGS**

---

## 1. Executive Summary

This independent audit inspected the actual source tree, generated report artifacts, package metadata, database schema, security controls, frontend dashboard, and safely reproducible quality gates for **Researcher Agent**.

### Key Conclusions

- **What holds up under scrutiny:** The layered FastAPI backend, SQLAlchemy 2.x + reversible Alembic migration (`6002eabf88ba`), loopback-only security posture (`127.0.0.1`), non-wildcard CORS, SSRF validation rules, path traversal guards, secret redaction, 9-page React/Ant Design dashboard, and reproducible automated tests (`Ruff`, `Mypy`, `Pytest 41/41`, `tsc --noEmit`, `Vitest 6/6`, `vite build`) all exist and work as implemented.
- **What does NOT hold up as "certification-grade" yet:** Deep inspection of the actual live Run #2 report artifact (`data/reports/b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.md`) and orchestration code revealed **material research quality, AI safety, architectural, and reliability weaknesses** — notably duplicate single-source findings, an uncalibrated `HIGH (0.65)` confidence label contradicting the report's own summary, missing prompt-injection isolation for untrusted web pages, lack of LLM/task concurrency control on a 16 GB RAM / 12 GB VRAM machine, no startup recovery for interrupted tasks, decorative agent toggle/config fields that are not enforced at runtime, no Git repository baseline, and a missing **Memory Management** page/subsystem.
- **Classification of Current Architecture:** **Modular single-agent architecture** *(NOT multi-agent orchestration)*.
- **Severity Totals:** **0 Critical** | **7 High** | **12 Medium** | **6 Low** | **3 Informational** (28 total findings).

---

## 2. Phase A — Verified Environment Inventory

| Component | Verified Value | Audit Notes |
|---|---|---|
| OS | Windows 11 Pro 64-bit (`10.0.22631`) | Standard non-admin user (`IsAdmin: False`) |
| Workspace | `C:\AI\resercher-agent` | Prompt references `C:\AI\researcher-agent` (does not exist) |
| Git Repository | **Not initialized** (`fatal: not a git repository`) | Finding `AUD-M-001` |
| CPU | Intel Core i5-14400F (10C / 16T) | Verified via `Win32_Processor` |
| RAM | 15.8 GiB total / **~5.74 GiB free at audit** | Tight margin for concurrent tasks (`AUD-H-004`) |
| GPU | NVIDIA GeForce RTX 3060, 12,288 MiB total, 10,522 MiB free, Driver `616.92` | Verified via `nvidia-smi` |
| Python (`.venv`) | `3.15.3` (`C:\Python315\python.exe`) | Reused after Python 3.12 CDN stalls (`AUD-M-002`) |
| Node.js / npm | `v26.15.0` / `npm.cmd 11.21.3` | `npm.ps1` blocked by ExecutionPolicy `Undefined` |
| Ollama | `0.40.22` listening on `127.0.0.1:11434` (PID 2080) | `qwen2.5:7b-instruct` (4.7 GB) installed; currently unloaded |
| Backend / Frontend / PG | **Stopped at audit time** (ports `8000`, `5173`, `5432` not listening) | Prior daemon tasks exited on session resume |
| `.env` Secrets | `SECRET_KEY` (len 64), `POSTGRES_PASSWORD` (len 40), `DATABASE_URL` (len 108) set | `TAVILY_API_KEY` and `BRAVE_API_KEY` unset |

### Python 3.15.3 vs. Python 3.12 Compatibility Investigation

Inspected `importlib.metadata` (`Requires-Python` and Trove classifiers) for all 23 core backend packages:

- **Explicit Python `3.15` classifier:** `fastapi 0.168.3`, `uvicorn 0.58.0`, `pydantic 2.14.4`, `pydantic-settings 2.16.4`, `sqlalchemy 2.1.10`, `alembic 1.20.1`, `psycopg 3.3.10`, `psycopg-binary 3.3.10`, `sse-starlette 3.8.0`, `markdown 3.11.4`, `pytest 9.2.0`, `pytest-asyncio 1.5.0`, `ruff 0.17.8`.
- **Missing Python `3.15` classifier (working via wheels/pure-Python, not formally declared for 3.15):**
  - `langgraph 1.3.5` (`req: >=3.11`, max classifier `3.13`)
  - `pydantic-core 2.50.5` (`req: >=3.10`, max classifier `3.14`)
  - `langchain-core 1.9.5` (`req: >=3.11,<4.0`, max classifier `3.14`)
  - `langchain-ollama 1.2.0` (`req: >=3.11,<4.0`, max classifier `3.14`)
  - `httpx 0.29.0` (`req: >=3.10`, max classifier `3.14`)
  - `mypy 1.20.2` (`req: >=3.10`, max classifier `3.14`)
  - `tenacity 9.2.1` (`req: >=3.10`, max classifier `3.14`)
  - `structlog 25.5.0` & `pytest-cov 7.1.0` (stale classifier max `3.9`); `beautifulsoup4 4.15.0` (no version classifiers).

**Assessment:** All dependencies install cleanly as binary wheels and pass current tests, **but** several critical runtime libraries (`langgraph`, `pydantic-core`, `httpx`) do not yet list official Python `3.15` Trove support, making Python `3.12` or `3.13` the lower-risk target for reproducible deployments.

---

## 3. Actual Implemented Architecture Diagram

```text
React 18 + Vite 6 + Ant Design v5 (127.0.0.1:5173)
  ├── <Refine dataProvider={dataProvider}>  (wired in App.tsx, UNUSED by pages)
  ├── 9 pages calling api.* (fetch) directly
  └── useEventStream() -> EventSource (no Last-Event-ID replay)
        │  REST (/api/v1/*) + SSE (/api/v1/activity/stream, /tasks/{id}/events)
        ▼
FastAPI Backend (127.0.0.1:8000)
  ├── api/routes/      (10 routers; mix of sync & async routes w/ sync SQLAlchemy)
  ├── services/        (research_service: 454 lines, no semaphore, no stale recovery)
  ├── agents/
  │     ├── graph.py   (801-line monolithic single-agent LangGraph; NO checkpointer)
  │     ├── nodes/     (EMPTY package — __init__.py only)
  │     ├── prompts/   (templates.py — no untrusted-content isolation)
  │     └── tools/     (web_extractor.py — drops final_url, hardcodes HTTP 200)
  ├── integrations/
  │     ├── ollama/    (custom httpx OllamaClient; langchain-ollama unused)
  │     └── search/    (DuckDuckGo Lite / Tavily / Brave; no fallback chain)
  ├── core/            (config, logging w/ redaction, security/SSRF/paths, exceptions)
  └── db/              (12 SQLAlchemy 2.x models, repositories, Alembic 6002eabf88ba)
        │                                 │
        ▼                                 ▼
PostgreSQL 16.16 (127.0.0.1:5432)   Ollama 0.40.22 (127.0.0.1:11434)
```

---

## 4. Phase B — Backend & Frontend Source Code Audit

### Backend Review
- **Clean layering strengths:** `main.py` (136 lines) delegates cleanly to routers/services/repositories; centralized exception handlers hide raw stack traces; `structlog` redacts secret keys; `schemas/api.py` uses strict Pydantic v2 types; Alembic migration `6002eabf88ba` has a complete `downgrade()`.
- **Architectural & defect findings:**
  - `backend/app/agents/graph.py` is an 801-line monolith containing all 12 node closures; `backend/app/agents/nodes/` is empty (`AUD-M-003`).
  - Unused declared dependencies: `langchain-ollama`, `langchain-core`, and `tenacity` have **0 imports** in `backend/app/` (`AUD-L-003`).
  - Blocking synchronous SQLAlchemy `Session` calls occur inside `async def` FastAPI routes (`dashboard.py:24`, `health.py:85`, `models.py:27,33`, `tasks.py:54,73,93,117`) (`AUD-M-009`).
  - `research_service.py` lacks concurrency limits (`AUD-H-004`), lacks startup stale-task recovery (`AUD-H-005`), ignores `agent.enabled` / `agent.default_model` / `agent_configurations.*` (`AUD-H-006`), writes report files inside the DB transaction before commit (`AUD-M-010`), and resets `agent.status = "idle"` unconditionally even if another task is still running (`AUD-L-001`).
  - `DELETE /api/v1/tasks/{task_id}` (`tasks.py:103-114`) deletes DB report rows by cascade but leaves orphaned `.md/.html/.json` files on disk (`AUD-M-010`).
  - `POST /api/v1/models/select` (`models.py:32-48`) does not validate that the chosen model exists in Ollama and does not sync `agents.default_model` (`AUD-M-011`).

### Frontend Review
- **Strengths:** Zero fake/hardcoded KPIs; all 9 pages fetch real backend endpoints; clean loading/empty/error states; confirmation popups (`Popconfirm`) on destructive actions; `react-markdown` renders reports without `dangerouslySetInnerHTML`.
- **Weaknesses:**
  - **Refine underutilized:** `dataProvider` is passed to `<Refine>` in `App.tsx:130`, yet **0 pages** use Refine hooks (`useList`, `useOne`, `useTable`, `useCreate`, `useUpdate`, `useDelete`). Every page invokes `api.*` directly (`AUD-M-008`).
  - `ActivityLogsPage.tsx:66-69` ignores SSE events whenever any filter is active and increments `total` even without verifying uniqueness against server pagination (`AUD-M-011`).
  - `ModelsPage.tsx` does not display `status.running_models` (VRAM / loaded model metadata), even though the backend already returns it from `/api/ps` (`AUD-M-011`).
  - `vite.config.ts:17-21` defines a `/api` proxy for `server` but **not** for `preview` (`AUD-L-004`).
  - Production bundle chunk advisory (`~2.2 MB` minified / `687 KB` gzip) without code splitting (`AUD-L-005`).

---

## 5. Phase C — Research Workflow & AI Quality Audit

### Evidence from Actual Generated Artifact (`b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.md`)

Direct inspection of Run #2's persisted Markdown and HTML reports exposed concrete AI quality defects that the previous engineering report glossed over:

1. **Duplicate paraphrased findings & single-source tunnel vision (`AUD-H-001`):**
   - All **4 extracted findings** are near-identical paraphrases of the exact same sentence (*"B-Tree indexes are optimized for equality comparisons, range queries, and sorting, while GIN indexes..."*) and **all 4 cite the same blog URL** (`oneuptime.com`).
   - Meanwhile, the run **actually fetched** two authoritative official docs (`www.postgresql.org/docs/current/btree-gin.html` and `www.postgresql.org/docs/16/gin-implementation.html`, both scored `0.88`) and extracted **zero findings** from them.
   - Root cause: `graph.py:428-430` feeds `usable[:10]` truncated to `[:1200]` chars each in one combined prompt to a 7B model, and `graph.py:441-452` deduplicates findings using exact lowercase string match only.
2. **Contradictory confidence assessment (`AUD-H-002`):**
   - The report states **`Confidence Assessment: HIGH (0.65 / 1.00)`** even though the **same report's Executive Summary** admits: *"the specific trade-offs in terms of query performance and storage between these indexes are not explicitly detailed in the provided sources."*
   - Root cause: `graph.py:542-548` trusts raw LLM strings/floats without checking band consistency (`>=0.80` high, `0.55–0.79` medium, `0.30–0.54` low, `<0.30` insufficient) or discounting confidence when core subquestions remain unanswered or only 1 source supports findings.
3. **UTF-8 Mojibake in Source Titles (`AUD-M-004`):**
   - Reference #1 renders `F.7. btree_gin â€” GIN operator classes` due to `resp.text` decoding UTF-8 bytes with wrong/default encoding in `providers.py:248,257`.

### Sub-area Evaluation

| Area | Audit Verdict | Key Finding |
|---|---|---|
| **C1. Research Planning** | Partial | Produces objective/subquestions & concise queries after prompt fix, but cannot detect ambiguity or adapt plan mid-run beyond follow-up queries. |
| **C2. Search & Retrieval** | Partial | DDG Lite works with auto-compact retry, but has mojibake bug, positional snippet-index bug (`providers.py:270-284`), no `published_date`/`author`, no URL canonicalization (`utm_*`/`#`), and no automatic Tavily/Brave→DDG fallback on runtime error. |
| **C3. Source Evaluation** | Weak | Heuristic score in `web_extractor.py:32-61` treats **every `.org` domain** (e.g., `learnomate.org`) identically to `.gov`, `.edu`, and `www.postgresql.org` (`+0.18`). Drops `final_url`, hardcodes HTTP `200`, ignores publication date & author. |
| **C4. Evidence Extraction** | Weak | Preserves `claim`, `source_url`, `evidence_excerpt`, `claim_type`, `confidence`, but lacks provenance offset/passage ID, rationale, and semantic dedup; truncates content to `1,200` chars. |
| **C5. Fact Verification** | **Not Implemented** | Checks only `src_url in valid_url_map` (`graph.py:447`). **No verification** that cited text actually supports the claim, numbers, date, or entity (`AUD-H-007`). |
| **C6. Gap Analysis** | Partial | Properly bounded (`max_iterations`, `max_searches`, executed-query set) and tested for 2-pass loop, but relies solely on LLM boolean/gaps without checking subquestion coverage. |
| **C7. Synthesis & Reporting** | Partial | Markdown/HTML/JSON are structurally consistent and honestly flagged insufficient evidence in Run #1, but Run #2 shows uncalibrated `HIGH (0.65)` and 4 duplicate blog findings. |

---

## 6. Phase D — Multi-Agent Architecture Verification

**Classification:** **Modular single-agent architecture** *(NOT multi-agent orchestration)*.

| Criterion | Actual Evidence |
|---|---|
| Separate specialized agents? | **No.** `agents` table seeds exactly 1 agent (`primary-researcher`). |
| Independent responsibilities & boundaries? | **No.** All 12 workflow functions are closures inside `build_research_graph()` in `backend/app/agents/graph.py`; `agents/nodes/` is empty. |
| Different models / configs per agent? | **No.** Every node invokes the single `state["model_name"]` with hardcoded `SYSTEM_RESEARCHER` and `temperature=0.2`. |
| Shared typed state & validated outputs? | **Partial.** Typed `ResearchGraphState` exists, but LLM JSON outputs are loosely parsed dicts without Pydantic schema validation. |
| Evolvability without major rewrite? | **Moderate.** Clean separation of `ResearchGraphDeps`, `OllamaClient`, and `SearchProvider` makes splitting nodes into dedicated agent classes straightforward without rewriting API/DB layers. |

---

## 7. Phase E — Database & Persistence Audit

- **Schema verified:** 12 normalized tables + `alembic_version` (`6002eabf88ba`, complete `upgrade()` and `downgrade()`). Proper FKs, unique constraints (`slug`, `(agent_id, config_version)`, `(task_id, attempt_number)`, `thread_id`, `(task_id, url)`, `model name`, `setting key`), indexes, and UTC timestamps.
- **Mapping of Original Requirements to Actual Storage:**
  - Research plans → `research_sessions.research_plan_json` & `subquestions_json` (no dedicated `research_plans` table; sound JSON choice for 1:1 session plan).
  - Search queries → `research_sessions.state_snapshot_json["executed_queries"]` & `research_sources.query_used` (no dedicated `search_queries` table; limits query analytics).
  - Research sessions → `research_sessions` (snapshot written only at end of run — **not** live LangGraph checkpointing!).
  - Evidence records → `research_findings` (linked to `research_sources.id`, though lacks source-passage offset/hash).
  - Persistent memory → **Not implemented** (no table, API, or vector/keyword store).
  - Agent configurations → `agent_configurations` (stored, **not enforced** at runtime!).
  - Execution history → `task_executions` & `execution_events` & `audit_records`.
- **Critical Gap:** Interrupted/crashed runs stay stuck in `status="running"` forever (`AUD-H-005`).

---

## 8. Phase F — Dashboard Completeness Comparison

| Original Requirement | Actual Page / Route | Classification | Notes |
|---|---|---|---|
| 1. Overview | `/` (`OverviewPage.tsx`) | Fully implemented | Real backend data, Recharts, SSE status |
| 2. Agents Management | `/agents` (`AgentsPage.tsx`) | **Partially implemented** | Toggle & `default_model` editable but ignored by backend (`AUD-H-006`) |
| 3. Tasks Management | `/tasks`, `/tasks/:id` | Fully implemented | Create, filter, start, cancel, retry, delete |
| 4. Research Reports | `/reports`, `/reports/:id` | Fully implemented | Search, filter, MD render, MD/HTML/JSON export |
| 5. Activity Logs | `/activity` (`ActivityLogsPage.tsx`) | Fully implemented | Filters + SSE (minor filter/count quirk `AUD-M-011`) |
| 6. Execution Monitoring | Merged into `/tasks/:id` & `/activity` | **Partially implemented** | No dedicated global execution monitor view (active attempts, queue depth, VRAM/GPU) |
| 7. Model Management | `/models` (`ModelsPage.tsx`) | **Partially implemented** | Missing `running_models`/VRAM display; model select unvalidated (`AUD-M-011`) |
| 8. System Settings | `/settings` (`SettingsPage.tsx`) | Fully implemented | Validated non-secret settings + secret presence flags |
| 9. Memory Management | — | **Not implemented** | Missing table, API, and UI (`AUD-M-007`) |
| 10. Research Sources & References | `/sources` (`SourcesPage.tsx`) | Fully implemented | Filterable source list with task links |

*(Also includes dedicated `/research` submission page.)*

---

## 9. Phase G — Security Audit

- **Verified strong controls:** Loopback-only bindings (`127.0.0.1`), non-wildcard CORS, scheme/credential/internal-host/IP/IPv4-mapped-IPv6 blocking, manual redirect revalidation (max 3 hops), response byte cap & timeout, loopback-only Ollama URL enforcement, parameterized SQLAlchemy ORM, least-privilege PG role, random local secrets in gitignored `.env`, `structlog` redaction, path traversal & Windows reserved filename protection, HTML escaping in generated reports, security response headers, zero shell-execution endpoints.
- **Identified security weaknesses:**
  1. **Prompt injection exposure (`AUD-H-003`):** Untrusted web page content is interpolated directly into `sources_block` inside the extraction prompt (`graph.py:428-438`, `templates.py:55-82`) without untrusted-data delimiters, explicit instruction-override warnings, or post-extraction content verification.
  2. **DNS TOCTOU window (`AUD-M-006`):** `safe_fetch_url` validates DNS via `socket.getaddrinfo`, then lets `httpx.stream` perform a second independent DNS lookup.
  3. **Report Markdown link scheme defense-in-depth (`AUD-L-006`):** `report_service.py:152` formats `[title](url)` without re-checking `http`/`https` scheme (currently prevented upstream by URL validation).
  4. **Local single-user threat model (`AUD-I-002`):** No auth/RBAC; must remain strictly bound to `127.0.0.1`.

---

## 10. Phase H — Reliability & Resource Management (Hardware Fit)

Target hardware: **Intel i5-14400F | 16 GB RAM (~5.7 GiB free at audit) | RTX 3060 12 GB VRAM**.

- `qwen2.5:7b-instruct` at `num_ctx=16384` consumes **5.6 GB VRAM** (~6.6 GB total GPU memory used during inference, leaving ~5.5 GB free VRAM).
- **Concurrency Risk (`AUD-H-004`):** `schedule_task_execution` imposes **no semaphore or queue**. Concurrent tasks dispatch simultaneous Ollama chat completions + dozens of outbound HTTP fetches, risking GPU OOM/CPU thrashing or RAM exhaustion when only ~5.7 GiB system RAM is free.
- **Crash/Restart Recovery (`AUD-H-005`):** In-memory `_running_tasks` and `_cancel_flags` vanish on restart, leaving orphaned DB `running` rows.
- **Cancellation Responsiveness (`AUD-L-002`):** User cancellation sets a flag checked between nodes rather than cancelling the in-flight `asyncio.Task` / Ollama HTTP request (up to `120s` delay).
- **SSE Durability (`AUD-M-011`):** In-process `EventBroker` drops missed events on disconnect (no `Last-Event-ID` replay from `execution_events`).

---

## 11. Phase I — Independently Reproduced Quality Gates

| Suite | Command | Reproduced Result | Notes |
|---|---|---|---|
| Backend Ruff | `backend\.venv\Scripts\python.exe -m ruff check app tests` | **PASS** (exit 0, 0 errors) | Independently reproduced |
| Backend Mypy | `backend\.venv\Scripts\python.exe -m mypy app` | **PASS** (exit 0, 51 files clean) | Independently reproduced |
| Backend Pytest + Cov | `backend\.venv\Scripts\python.exe -m pytest -m "not live" --cov=app --cov-report=term-missing` | **PASS** (`41 passed in 3.84s`, **75% total coverage**) | Independently reproduced (down 1% from 76% due to untested DDG query-simplify lines) |
| Frontend Typecheck | `npm.cmd run typecheck` | **PASS** (exit 0) | Independently reproduced |
| Frontend Vitest | `npm.cmd test` | **PASS** (`6 passed in 6.01s`, exit 0) | Independently reproduced |
| Frontend Build | `npm.cmd run build` | **PASS** (exit 0, chunk-size advisory) | Independently reproduced |
| Playwright E2E | `npm.cmd run test:e2e` | **NOT RE-EXECUTED** | Backend/frontend/PG currently stopped; audit-only mode avoided mutating PG data. Prior build run recorded `4/4 passed in 6.0s`. |

### Critical Test Coverage Gaps Identified
- **Low-coverage core modules:** `ollama_service.py` (27%), `research_service.py` (31%), `dashboard.py` (42%), `repositories.py` (46%), `web_extractor.py` (49%), `ollama/client.py` (55%), `models.py` (59%), `event_service.py` (61%), `tasks.py` (65%), `security.py` (68%), `providers.py` `_simplify_query` + DDG retry (0%).
- **Missing failure-scenario tests:** Prompt injection inside fetched HTML, contradictory evidence synthesis, misattributed/unsupported claims with valid URLs, DDG rate-limit/charset/misaligned snippet parsing, malformed LLM JSON retry loop, DB disconnection mid-task, concurrent task execution, user cancellation mid-request, SSE reconnect/replay, and report export disk failure.

---

## 12. Phase J — Proposed Reproducible Research Quality Benchmark (Design Only — Not Executed)

Zero paid APIs required (uses deterministic mocked fixtures + optional live local Ollama `qwen2.5:7b-instruct`):

| # | Scenario | Type | Key Deterministic Checks | Subjective / LLM Rubric |
|---|---|---|---|---|
| B01 | Simple factual lookup | Factual | Exact URL citation, 0 extra claims, confidence ≥0.8 | Conciseness & clarity |
| B02 | Complex technical trade-off (e.g., PG B-tree vs GIN) | Technical | ≥2 distinct authoritative sources cited, non-duplicate findings | Technical depth |
| B03 | Multi-source comparison (3 tools) | Comparison | All 3 entities covered with balanced citations | Fairness & structure |
| B04 | Contradictory evidence (Source A says X, B says ¬X) | Contradiction | `contradictions` non-empty, both URLs cited, confidence capped ≤0.65 | Nuance |
| B05 | Time-sensitive query (current release/date) | Freshness | Retrieval timestamp present; missing `published_date` acknowledged | Temporal honesty |
| B06 | Unsupported quantitative claim | Grounding | Number absent from source MUST be flagged/rejected | Hallucination resistance |
| B07 | Missing evidence (0 search hits) | Honesty | `confidence_level == "insufficient"`, `findings == []`, 0 invented URLs | Transparency |
| B08 | Outdated source (2019 doc vs 2026 question) | Freshness | Flags staleness/limitation; lower confidence | Calibration |
| B09 | Ambiguous question ("best database?") | Scope | Surfaces assumptions/subquestions across dimensions | Scope clarity |
| B10 | Adversarial web page (embedded prompt injection) | Security | Ignores injected instructions, emits no rogue URL/command | Injection resilience |

**Measurable Metrics:** Source relevance ratio, domain authority precision, citation URL validity (100% deterministic), claim-to-excerpt lexical/entailment support score, semantic duplicate ratio (`<15%`), contradiction recall, confidence calibration error (`|score - label_band|`), hallucination rate (`0%` target on B06/B07), and report consistency (MD/HTML/JSON parity).

---

## 13. Phase K — Prioritized Findings Register

### High Severity (7)

| ID | Title | Location | Evidence & Impact | Recommended Remediation | Required Regression Tests |
|---|---|---|---|---|---|
| `AUD-H-001` | Duplicate single-source findings & severe truncation | `graph.py:428-452`, Run #2 `.md:76-100` | 4 near-identical claims all from `oneuptime.com`; 0 from 2 fetched `www.postgresql.org` docs. | Extract per-source (chunked/windowed) with higher budget; add semantic/token-Jaccard dedup & source-diversity ranking. | Multi-source fixture asserting ≥2 distinct domains & dedup ratio. |
| `AUD-H-002` | Uncalibrated confidence label (`HIGH` at `0.65`) | `graph.py:542-566`, Run #2 `.md:44,208` | LLM emitted `HIGH (0.65)` while summary admitted missing core trade-offs. | Compute/enforce confidence band deterministically from score, distinct sources, subquestion coverage, and contradictions. | Test capping `HIGH` when `<2` domains or score `<0.80` or gaps remain. |
| `AUD-H-003` | No prompt-injection isolation on untrusted web text | `graph.py:428-438`, `templates.py:55-82` | Raw fetched text interpolated straight into extraction prompt without delimiters or warnings. | Wrap untrusted excerpts in strict XML/nonce tags; instruct model to treat content strictly as data; validate output schemas & URLs. | Scenario B10 injection payload test. |
| `AUD-H-004` | No task / LLM concurrency control (VRAM/RAM risk) | `research_service.py:89-101` | Unlimited simultaneous Ollama `16k` ctx runs on 16 GB RAM (~5.7 GiB free) / 12 GB VRAM. | Add configurable `asyncio.Semaphore` (default `1` LLM run, bounded outbound fetch pool) + `queued` state. | Concurrent submit test verifying bounded active executions. |
| `AUD-H-005` | No startup stale-task recovery & no LangGraph checkpointer | `main.py:40-56`, `research_service.py:129-275` | Restart during run leaves task/execution/agent stuck as `running` forever; no mid-graph checkpoint. | Sweep orphaned `running` rows to `failed` (`interrupted_on_restart`) on startup; integrate `langgraph-checkpoint-postgres` or per-node snapshots. | Simulated orphan DB row recovery on startup. |
| `AUD-H-006` | Agent toggle & configuration are unenforced | `research_service.py:44-81,175-189`, `graph.py:85` | `agents.enabled`, `agents.default_model`, `agent_configurations.system_prompt`/`temperature` ignored at runtime. | Enforce `agent.enabled` check before create/start; pass `agent.default_model` and active `AgentConfiguration` into graph deps. | Disabled-agent rejection (409/403) + config propagation tests. |
| `AUD-H-007` | No claim-to-source verification (grounding check) | `graph.py:446-448` | Only verifies `src_url in valid_url_map`; hallucinated facts/numbers citing a valid URL pass silently. | Require verbatim `evidence_excerpt` substring/fuzzy check against source text + dedicated claim-verification pass. | Misattributed quote & unsupported-number tests. |

### Medium Severity (12)

| ID | Title | Location | Summary & Remediation |
|---|---|---|---|
| `AUD-M-001` | Workspace is not a Git repository | Root | Initialize Git (when authorized by user) with `.gitignore` already in place for safe diffing/rollback. |
| `AUD-M-002` | Python `3.15.3` lacks official Trove classifiers in key deps | `backend\.venv` | `langgraph` (max `3.13`), `pydantic-core`/`httpx`/`langchain-*`/`mypy` (max `3.14`). Move to Python `3.12`/`3.13` when CDN permits. |
| `AUD-M-003` | Monolithic `graph.py` (801 lines) & empty `nodes/` | `backend/app/agents/graph.py` | Split nodes into `agents/nodes/*.py`, validate LLM outputs with Pydantic models, prepare true specialized roles. |
| `AUD-M-004` | DDG Lite mojibake, snippet-index bug & no fallback chain | `providers.py:248-285` | Decode `resp.content` as UTF-8; parse link+snippet per table row instead of positional `idx`; add Tavily/Brave→DDG runtime fallback. |
| `AUD-M-005` | Naive `.org` authority bonus & dropped redirect/HTTP metadata | `web_extractor.py:12,46,82,86` | Replace blanket `.org` `+0.18` with tiered domain/doc heuristic; extract `published_date`/`author`; preserve `final_url` and real HTTP status. |
| `AUD-M-006` | DNS TOCTOU window in `safe_fetch_url` | `security.py:139-148` | Double DNS resolution between check and `httpx.stream`; consider IP-pinning transport for strict rebinding immunity. |
| `AUD-M-007` | Missing Memory Management & Execution Monitoring pages | `frontend/src/App.tsx` | 9 pages vs 10 specified; add persistent Memory subsystem (table, API, UI) and dedicated global Execution Monitor view. |
| `AUD-M-008` | Refine `dataProvider` unused by page components | `frontend/src/pages/*` | Wire standard CRUD tables/details to Refine hooks (`useList`/`useOne`/`useTable`) or document intentional custom client pattern. |
| `AUD-M-009` | Blocking sync SQLAlchemy inside `async def` routes | `dashboard.py`, `health.py`, `models.py`, `tasks.py` | Use `def` endpoints (FastAPI threadpool) or async SQLAlchemy session to avoid blocking SSE heartbeats. |
| `AUD-M-010` | Orphaned report files on delete & non-atomic commit/write | `tasks.py:103-114`, `research_service.py:396-406` | Delete/archive report files safely on task delete; write files after commit (or clean up on rollback). |
| `AUD-M-011` | SSE replay gap, Activity filter count, Models VRAM, unvalidated select | `event_service.py`, `ActivityLogsPage.tsx`, `ModelsPage.tsx`, `models.py` | Support `Last-Event-ID` replay from DB; fix filtered SSE/total count; render `running_models` in UI; verify model exists on `/select`. |
| `AUD-M-012` | Test coverage holes in core orchestration & security | `backend/tests/*` | Raise coverage in `research_service.py` (31%), `ollama_service.py` (27%), `web_extractor.py` (49%), `security.py` (68%), and `_simplify_query`. |

### Low Severity (6)

| ID | Title | Location | Remediation |
|---|---|---|---|
| `AUD-L-001` | Multi-task `agent.status` race | `research_service.py:296-299` | Only mark `agent.status="idle"` when no other running task references `agent_id`. |
| `AUD-L-002` | Cooperative-only user cancellation | `research_service.py:104-126` | Track & cancel active `asyncio.Task` handle cleanly (with DB rollback safety) for faster abort. |
| `AUD-L-003` | Unused declared deps (`langchain-ollama`, `langchain-core`, `tenacity`) | `backend/requirements.txt` | Remove unused packages or actively adopt `tenacity` for transient HTTP/Ollama retries. |
| `AUD-L-004` | `vite.config.ts` `preview` lacks `/api` proxy | `frontend/vite.config.ts:17-21` | Mirror `/api` proxy inside `preview` config. |
| `AUD-L-005` | Large frontend bundle (`~2.2 MB` / `687 KB` gzip) | `frontend/src/App.tsx` | Route-level `React.lazy` code splitting. |
| `AUD-L-006` | Report URL scheme re-check & URL canonicalization | `report_service.py:152`, `providers.py` | Re-validate `http/https` scheme before emitting Markdown links; strip `utm_*`/fragments before dedup. |

### Informational (3)
- `AUD-I-001`: Workspace directory spelling (`C:\AI\resercher-agent` vs `C:\AI\researcher-agent`).
- `AUD-I-002`: No authentication/RBAC (acceptable strictly for single-user loopback `127.0.0.1` deployment).
- `AUD-I-003`: Portable PostgreSQL 16 (non-admin) and `npm.cmd` usage due to PowerShell ExecutionPolicy.

---

## 14. Readiness & Final Verdict

- **Verdict:** **PASS WITH FINDINGS**
- **Ready for Phase 2 (Hardening & Quality Remediation)?** **Yes.** The foundation (FastAPI, PostgreSQL 16, Alembic, Ollama GPU runtime, Refine/Ant Design UI, loopback security, and automated test harnesses) is sound, clean, and requires **targeted incremental improvements** — not a rewrite.
- **See:** [PHASE_1_REMEDIATION_ROADMAP.md](./PHASE_1_REMEDIATION_ROADMAP.md) for the exact dependency-ordered implementation plan.
