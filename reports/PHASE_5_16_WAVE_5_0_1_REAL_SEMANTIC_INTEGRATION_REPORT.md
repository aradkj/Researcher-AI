# Phase 5.16 — Wave 5.0.1: Real Semantic Engine Integration & Research Decision Correction Report

**Project:** Researcher AI  
**Repository:** `https://github.com/aradkj/Researcher-AI.git`  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `e75d19c4b47a4d3c62213dd29372f7c14ca503d2` (Wave 5.0)  
**Architecture:** Modular single-agent LangGraph research workflow  
**Database Migrations:** None (Alembic single head: `a1c4e9f2b801 (head)`)  
**New Dependencies:** None  
**Final Verdict:** **PASS WITH LIMITATIONS**

---

## 1. Executive Summary

Wave 5.0.1 closes the integration gap identified after Wave 5.0: previously, `SemanticReasoningEngine` existed as a module, but `claim_verification_node` never invoked it and returned static metadata (`mode="deterministic_hybrid_ready"`, `llm_assessed_count=0`).

In this wave, `SemanticReasoningEngine` is wired directly into the production LangGraph execution path through `ResearchGraphDeps` and `claim_verification_node`, with:

1. **Real execution-derived accounting** (no static/fabricated semantic summaries).
2. **Independent verbatim validation** of **both** `supporting_span` and `contradicting_span`.
3. **True verbatim `raw_question` preservation** in `intake_node` and `extract_research_intent()`, with separate `normalized_question` and `analysis_question`.
4. **Corrected `evaluate_research_sufficiency()`** decision precedence (contradictions no longer masked by `supported == 0 && partial == 0`; meaningful `has_search_errors`, `provider_configured`, `search_exhausted`, `max_iterations_reached`, and `semantic_status`).
5. **Honest frontend semantic status UI** distinguishing `completed`, `completed_with_fallbacks`, `partially_completed`, `disabled`, `unavailable`, and `failed`.

---

## 2. Root Causes & Exact Fixes

| Root Cause (Wave 5.0) | Fix Implemented (Wave 5.0.1) | Files |
|---|---|---|
| `claim_verification_node` never called `SemanticReasoningEngine`; emitted static summary | Wired `deps.semantic_engine` / `deps.semantic_reasoning_enabled` into `claim_verification_node`; one engine instance per task reusing `deps.ollama` and `state["model_name"]`; real accounting counters derived from returned `SemanticAssessment` objects | `backend/app/core/config.py`, `backend/app/agents/nodes/common.py`, `backend/app/services/research_service.py`, `backend/app/agents/nodes/claim_verification.py` |
| Only one span checked (`parsed.supporting_span or parsed.contradicting_span`) | Replaced with independent `_validate_span_verbatim()` checks on **both** `supporting_span` and `contradicting_span` (strict substring match, no ZWNJ/Arabic-variant/case normalization); structured `supporting_span_present/verified`, `contradicting_span_present/verified`, `span_validation_status`, `span_validation_failure_reason` | `backend/app/agents/semantic_reasoning.py` |
| `intake_node` and `extract_research_intent()` normalized `raw_question` before storing it | `intake_node` preserves `raw_question` verbatim; `ResearchIntent` preserves `original_question` verbatim and stores `normalized_question` and `analysis_question` separately | `backend/app/agents/nodes/intake.py`, `backend/app/agents/semantic_reasoning.py` |
| `evaluate_research_sufficiency()` made `contradictory` unreachable when `partial_count == 0` and ignored `has_search_errors` | Reordered decision precedence with explicit `provider_configured`, `unresolved_contradiction_groups`, `apparent_context_differences`, `search_exhausted`, `max_iterations_reached`, `semantic_status`, and full traceability (`primary_reason`, `contributing_factors`, `blockers`, `further_research_useful`, `can_continue`) | `backend/app/agents/semantic_reasoning.py`, `backend/app/agents/nodes/evidence_evaluation.py` |
| Error taxonomy collapsed connection/JSON failures | Separated `timeout`, `connection_error`, `invalid_json_or_schema`, `span_validation_failed`, `hard_constraint_enforced`; enforced `_MAX_LLM_RESPONSE_CHARS = 8000`; re-raises `asyncio.CancelledError` | `backend/app/agents/semantic_reasoning.py` |
| UI did not display real semantic reasoning status/assessments | Added `Semantic Reasoning` status row (real counts for LLM, cache, fallback, unverified skips) and optional `Semantic Evidence Assessments` card with `sup-span`/`con-span` badges | `frontend/src/pages/ReportDetailPage.tsx` |

---

## 3. Configuration & Safety Behavior

- `settings.semantic_reasoning_enabled` defaults to **`False`** (safe opt-in; no unexpected latency spike or `.env` change for existing deployments).
- `settings.semantic_reasoning_timeout_seconds` defaults to **`30`** (`ge=5, le=180`).
- `settings.semantic_reasoning_max_pairs` defaults to **`12`** (`ge=1, le=50`).
- No global mutable singletons, no new Ollama client per claim, no hardcoded model names, no remote/paid providers.
- Unverified excerpts (`excerpt_verified != True`), empty evidence, and missing linked evidence items **never** invoke the LLM.
- Model output cannot hijack `claim_id`/`evidence_id` (`extra="forbid"`), cannot pass oversized payloads (`> 8000` chars), and cannot override hard deterministic failures.

---

## 4. Quality Gate Verification

| Check | Result |
|---|---|
| Backend Ruff (`ruff check app tests`) | **PASS** — `All checks passed!` |
| Backend Mypy (`mypy app`) | **PASS** — `Success: no issues found in 72 source files` |
| Alembic Single Head (`alembic heads`) | **PASS** — `a1c4e9f2b801 (head)` |
| Backend Pytest (offline, `--cov=app`) | **PASS** — **`460 passed in 20.54s`**, **90% total coverage** (`6816` stmts, `702` miss) |
| Key Module Coverage | `graph.py` 100%, `intake.py` 100%, `semantic_reasoning.py` 96%, `research_quality.py` 94%, `report_service.py` 94%, `claim_verification.py` 84% |
| Frontend Typecheck (`npm.cmd run typecheck`) | **PASS** |
| Frontend Tests (`npm.cmd test`) | **PASS** — **`13 passed (13)`** (`19.53s`) |
| Frontend Build (`npm.cmd run build`) | **PASS** — `✓ built in 7.96s` |
| Live Ollama Full-Graph (`qwen3.5:9b`, 3 cases) | **PASS** — EN (`39,086.0 ms`), FA→EN (`27,412.6 ms`), Conflict (`21,780.8 ms`) |
| PostgreSQL (`127.0.0.1:5432`) | **NOT RUN** (unreachable: `False`) |
| GitHub Actions CI polling (`gh` CLI) | **NOT RUN** locally (`gh` CLI not installed) |

---

## 5. Known Limitations

1. **PostgreSQL (`127.0.0.1:5432`):** unreachable during this session; live DB persistence/checkpoint tests were not run.
2. **GitHub Actions CI:** `gh` CLI is not installed locally; remote workflow status must be viewed on GitHub for the pushed commit SHA.
3. **Live Ollama scope:** 3 bounded full-graph scenarios were validated against `qwen3.5:9b` (with stubbed search/fetch and non-semantic pipeline prompts so semantic assessment ran live through the compiled graph). Full live web + full live Ollama end-to-end research tasks remain a staging check.
4. **Opt-in default:** `semantic_reasoning_enabled` defaults to `False` because each `qwen3.5:9b` pair takes ~22–39s locally.

---

## 6. Final Verdict

**PASS WITH LIMITATIONS** — Production wiring, real accounting, dual verbatim span validation, verbatim raw-question preservation, corrected sufficiency logic, Benchmark V6, frontend UI transparency, full offline regression (`460 passed`, 90% coverage), frontend (`13 passed`, build green), and 3 live compiled-graph `qwen3.5:9b` validations all passed. Limitations are strictly external/environmental (unreachable PostgreSQL, missing `gh` CLI, and bounded live LLM scope).
