# Phase 1 — Prioritized Remediation Roadmap

**Based On:** [PHASE_1_INDEPENDENT_ENGINEERING_AUDIT.md](./PHASE_1_INDEPENDENT_ENGINEERING_AUDIT.md)  
**Date:** 2026-12-18  
**Goal:** Evolve Researcher Agent from a verified modular single-agent MVP into a hardened, evidence-grounded, reliable, and extensible research platform without unnecessary rewrites.

---

## Implementation Sequence (Dependency-Ordered)

### Wave 1 — Safety, Reliability & Integrity Blockers (Immediate Priority)
*Target findings: `AUD-H-004`, `AUD-H-005`, `AUD-H-006`, `AUD-L-001`, `AUD-L-002`, `AUD-M-009`, `AUD-M-010`, `AUD-M-001`*

1. **Initialize Git baseline (`AUD-M-001`)** *(when approved by user)* so every Wave 1–4 change is tracked and reversible.
2. **Enforce concurrency & hardware limits (`AUD-H-004`, `AUD-L-001`):**
   - Add an `asyncio.Semaphore` (default `1` active LLM research task for 16 GB RAM / 12 GB VRAM) and a bounded outbound HTTP fetch semaphore inside `research_service.py`.
   - Maintain a `queued` status distinct from `running`; only set `agent.status = "idle"` when zero active tasks reference that agent.
3. **Startup recovery & real cancellation (`AUD-H-005`, `AUD-L-002`):**
   - In `main.py` lifespan startup, sweep orphaned `status="running"` tasks/executions/agents into `failed` with `error_message="Interrupted by server restart."`.
   - Wire `cancel_task` to cancel the tracked `asyncio.Task` handle cleanly (while persisting `cancelled` state reliably in a `finally` block).
4. **Enforce agent controls & configuration (`AUD-H-006`):**
   - Reject task creation/start with `409 Conflict` when `agent.enabled` is `False`.
   - Pass `agent.default_model` and active `AgentConfiguration` (`system_prompt`, `temperature`, caps) into `ResearchGraphDeps`.
5. **Fix DB/event-loop hygiene & file atomicity (`AUD-M-009`, `AUD-M-010`):**
   - Convert sync-DB `async def` routes to `def` (or isolate DB calls via `asyncio.to_thread`).
   - Write report files **after** DB commit succeeds (with cleanup on error), and delete/archive associated report files during `DELETE /api/v1/tasks/{task_id}`.

**Exit Gate:** Restart-recovery test, disabled-agent test, concurrent-task queue test, mid-run cancellation test, and file-cleanup test all pass.

---

### Wave 2 — Search Reliability, Source Evaluation & Anti-Injection Hardening
*Target findings: `AUD-M-004`, `AUD-M-005`, `AUD-H-003`, `AUD-M-006`, `AUD-L-006`*

1. **Fix DuckDuckGo Lite parser & provider fallback (`AUD-M-004`, `AUD-L-006`):**
   - Force UTF-8 decoding (`resp.content.decode("utf-8", errors="replace")`) to eliminate `â€”` mojibake.
   - Parse each result row container structurally rather than positional `links[idx]` / `snippets[idx]`.
   - Add URL canonicalization (strip `utm_*`, fragment `#`, trailing slash) and optional fallback chain (Tavily/Brave → DuckDuckGo when configured key fails or rate-limits).
2. **Upgrade source metadata & quality scoring (`AUD-M-005`):**
   - Preserve `final_url` and actual `response.status_code` in `safe_fetch_url` / `web_extractor.py`.
   - Extract `published_date` and `author` from HTML `<meta>` / JSON-LD / `<time>` tags (leaving `null` honestly when absent).
   - Remove blanket `+0.18` bonus for arbitrary `.org` domains; apply tiered scoring distinguishing official docs / `.gov` / `.edu` / academic archives from general blogs.
3. **Prompt-injection isolation & defense-in-depth (`AUD-H-003`, `AUD-M-006`, `AUD-L-006`):**
   - Wrap retrieved web excerpts in explicit untrusted-data XML/delimiter blocks with system instructions forbidding execution of directives found inside web content.
   - Re-verify `http`/`https` scheme inside `report_service.py` Markdown link generation.
   - Evaluate IP-pinned transport in `safe_fetch_url` to close the DNS TOCTOU window.

**Exit Gate:** Encoding test, missing-snippet alignment test, redirect `final_url` test, `.org` blog vs official-docs scoring test, and adversarial prompt-injection test (`B10`) pass.

---

### Wave 3 — Research Quality Engine & Grounding Verification
*Target findings: `AUD-H-001`, `AUD-H-002`, `AUD-H-007`, `AUD-M-003`*

1. **Modularize LangGraph nodes (`AUD-M-003`):**
   - Move inline closures from `backend/app/agents/graph.py` into focused modules under `backend/app/agents/nodes/` (`intake.py`, `planning.py`, `search.py`, `extraction.py`, `verification.py`, `evaluation.py`, `synthesis.py`, `reporting.py`).
   - Validate every LLM JSON output with strict Pydantic schemas.
2. **Per-source evidence extraction & semantic deduplication (`AUD-H-001`):**
   - Extract findings **per source** (with larger chunking budget so dense official docs like `www.postgresql.org` are not drowned out by short blog paragraphs).
   - Add token/normalized similarity deduplication so paraphrased duplicates from the same source are merged instead of repeated.
3. **Dedicated Claim Verification / Grounding Node (`AUD-H-007`):**
   - Verify each extracted finding against its cited source text: confirm `evidence_excerpt` actually appears (fuzzy match) in the fetched content, and verify quantitative figures exist in source text before marking `claim_type="fact"`.
4. **Deterministic Confidence Calibration (`AUD-H-002`):**
   - Derive `confidence_level` deterministically from calibrated `confidence_score` (`≥0.80` high, `0.55–0.79` medium, `0.30–0.54` low, `<0.30` insufficient), penalizing single-source findings, unanswered subquestions, contradictions, and missing publication dates.
5. **Implement the 10-scenario Research Benchmark Suite (Phase J):**
   - Create deterministic fixture-backed Pytest suite for `B01`–`B10` plus optional `@pytest.mark.live` evaluation script using local Ollama.

**Exit Gate:** Re-running the PostgreSQL 16 B-tree vs GIN question produces findings from multiple distinct sources (including `www.postgresql.org`), zero near-duplicate claims, properly calibrated confidence, and passes all deterministic `B01`–`B10` checks.

---

### Wave 4 — Persistence, Memory Subsystem, Dashboard Completeness & Test Depth
*Target findings: `AUD-M-007`, `AUD-M-008`, `AUD-M-011`, `AUD-M-012`, `AUD-L-003`, `AUD-L-004`, `AUD-L-005`, `AUD-M-002`*

1. **PostgreSQL LangGraph Checkpointing:**
   - Adopt `langgraph-checkpoint-postgres` (or per-node checkpoint persistence in `research_sessions`) to support resumable runs.
2. **Memory Management Subsystem (`AUD-M-007`):**
   - Add `research_memories` table (migration), CRUD/search API (`/api/v1/memory`), and **Memory Management** dashboard page (inspect, search, curate, delete reusable verified facts/preferences with provenance).
3. **Dashboard & SSE Polish (`AUD-M-008`, `AUD-M-011`, `AUD-L-004`, `AUD-L-005`):**
   - Display `running_models` (VRAM / context) on `ModelsPage.tsx` and validate selected model exists in Ollama.
   - Add `Last-Event-ID` replay in `EventBroker` / SSE endpoints and fix filtered `ActivityLogsPage.tsx` counter.
   - Add dedicated **Execution Monitoring** view (active queue, semaphore state, GPU/VRAM, task attempts).
   - Mirror `/api` proxy in `vite.config.ts` `preview` config; apply `React.lazy` code splitting.
   - Standardize frontend data fetching on Refine hooks where beneficial (`useList`/`useOne`/`useTable`).
4. **Raise Test Coverage & Dependency Hygiene (`AUD-M-012`, `AUD-L-003`, `AUD-M-002`):**
   - Target `≥85%` coverage on `research_service.py`, `ollama_service.py`, `web_extractor.py`, `security.py`, `providers.py`, and `event_service.py`.
   - Remove unused `langchain-ollama`/`langchain-core`/`tenacity` (or actively adopt `tenacity` for HTTP/Ollama retries).
   - Migrate `backend\.venv` to Python `3.12`/`3.13` once official installers download reliably, so every package runs under explicitly declared Trove support.

---

### Optional Wave 5 — True Multi-Agent Evolution *(Only When Justified)*
Once Waves 1–3 prove measurable quality metrics on the `B01`–`B10` benchmark, split the single researcher into distinct specialized agents **only if benchmarks show measurable gain**:
- `PlannerAgent` (scope, ambiguity, query strategy)
- `RetrievalAgent` (search, canonicalization, fetch)
- `VerifierAgent` (grounding, contradiction, freshness audit)
- `SynthesizerAgent` (structured cited report writer)

---

## Immediate Next Steps

1. Review and approve Wave 1 priorities (and decide whether to initialize a Git repository in `C:\AI\resercher-agent`).
2. Execute **Wave 1** first so concurrency safety, restart recovery, agent enforcement, and DB/file atomicity are locked in before touching AI prompts.
3. Follow with **Wave 2** (search/encoding/SSRF/prompt-injection) and **Wave 3** (per-source extraction, verification, calibrated confidence, `B01`–`B10` benchmark).
