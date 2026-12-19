# PHASE 5.5 — WAVE 4.4.1: QUERY PROVENANCE ITERATION CORRECTION, SEARCH-LIFECYCLE AUDIT & REGRESSION CERTIFICATION

**Project:** Researcher AI  
**Repository:** `https://github.com/aradkj/Researcher-AI.git`  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `ac027ff8e5c4d951e9f4eccfb19d3e81f33614e7`  
**Final Local HEAD:** `ac027ff8e5c4d951e9f4eccfb19d3e81f33614e7` *(no commit or push performed)*  
**Architecture:** Modular single-agent LangGraph research workflow (NOT multi-agent orchestration)  
**Date:** 2026-12-19  
**Final Verdict:** **`PASS`**

---

## 1. Baseline HEAD & Final HEAD
- Verified baseline HEAD: `ac027ff8e5c4d951e9f4eccfb19d3e81f33614e7` (`main...origin/main`, clean before Wave 4.4.1).
- Final local HEAD: `ac027ff8e5c4d951e9f4eccfb19d3e81f33614e7` (unchanged; zero Git write operations performed).

---

## 2. Exact Files Changed
- **Modified (3 files, `+69 / -5`):**
  - `backend/app/agents/nodes/evidence_evaluation.py` (`+44 / -1`)
  - `backend/app/agents/nodes/gap_analysis.py` (`+10 / -2`)
  - `backend/app/agents/nodes/search.py` (`+15 / -2`)
- **Created (2 files):**
  - `backend/tests/test_wave4_4_1_iteration_provenance.py` (5 integration-level test functions covering scenarios 1–14)
  - `reports/PHASE_5_5_WAVE_4_4_1_QUERY_PROVENANCE_ITERATION_CORRECTION_REPORT.md`

---

## 3. Root Cause of the Iteration-Based Provenance Defect
1. In `backend/app/agents/nodes/search.py:79`, Wave 4.4 passed `is_follow_up=iteration > 1` into `classify_query_origin()`. Any non-original query executed during `iteration >= 2` — even an initial `original_variant` or `english_equivalent` from `research_planning` — was silently reclassified as `follow_up`.
2. In `backend/app/agents/nodes/evidence_evaluation.py:132`, the only node that generates genuine follow-up queries wrote `pending_queries` without writing `pending_query_metadata` or any trusted stage provenance marker.
3. In `backend/app/agents/nodes/gap_analysis.py:44`, `pending_queries` was filtered without filtering or clearing `pending_query_metadata`.
4. **Why Wave 4.4 tests missed it:** `test_wave4_4_provenance_and_keys.py::test_case9_and_case10` invoked `search_node` only once at `iteration=0` (so `iteration` became `1`, leaving `iteration > 1` False) and tested `follow_up` only by calling `classify_query_origin(..., is_follow_up=True)` in isolation.

---

## 4. Actual Query Lifecycle Discovered
```
intake -> question_analysis -> research_planning (initial queries -> pending_queries + pending_query_metadata; stored in research_plan["planned_queries"])
  -> search (executes pending_queries -> executed_queries + executed_query_metadata; clears pending_*)
  -> source_collection -> evidence_extraction -> claim_verification
  -> evidence_evaluation (ONLY creator of genuine follow-ups via EvaluationOutput.follow_up_queries: list[str])
  -> gap_analysis (filters pending_* against executed_queries; clears pending_* when not looping)
  -> additional_research -> search (executes filtered follow-ups)
```

---

## 5. Authoritative Follow-Up Signal & Why It Is Trustworthy
- `research_plan["planned_queries"]` is persisted in `ResearchGraphState` during initial `research_planning` and defines the authoritative set of initial planned queries (`initial_planned_keys`).
- `EvaluationOutput.follow_up_queries` is `list[str]` (no LLM-supplied `origin` field exists). `evidence_evaluation.py` itself sets `"source_stage": "evidence_evaluation"` only for normalized queries **not** present in `initial_planned_keys` (`"research_planning"` otherwise).
- `gap_analysis.py` keeps `pending_query_metadata` synchronized with `new_queries` and clears it to `[]` when `not can_loop`.
- `search.py` no longer uses `iteration > 1`. A query is treated as a genuine follow-up **only** when:
  `q_key not in initial_planned_keys and str(q_meta.get("source_stage") or "") == "evidence_evaluation"`.

---

## 6. Final Provenance Precedence Rules
1. Normalized exact match to `raw_question` → **`"original"`** (never downgraded across iterations or resume).
2. `q_key in initial_planned_keys` → **never** `"follow_up"`; deterministically `"english_equivalent"` (for `fa`/`mixed` question + `en` query) or `"original_variant"`.
3. `q_key not in initial_planned_keys` AND `source_stage == "evidence_evaluation"` → **`"follow_up"`**.
4. Otherwise → deterministically `"english_equivalent"` (for `fa`/`mixed` + `en`) or `"original_variant"`.
5. Previously recorded entries in `executed_query_metadata` are **never** reclassified or duplicated across subsequent iterations or checkpoint resume.
6. LLM-supplied `origin` labels are never trusted.

---

## 7. Regression Test Scenarios & Actual Outcomes (`test_wave4_4_1_iteration_provenance.py`)

| Test Function | Scenarios Covered | Result |
|---|---|---|
| `test_w441_full_lifecycle_initial_vs_genuine_followup_across_iterations` | 1, 2, 3, 5, 10, 11 (real `intake` → `planning` → `search` [iter 1] → `evidence_evaluation` → `gap_analysis` → `search` [iter 2]) | PASS |
| `test_w441_second_iteration_initial_queries_are_not_follow_ups` | 4, 6, 7, 8 (real `search_node` executed twice with different pending sets + tampered `origin`/`source_stage` + repeated execution idempotency) | PASS |
| `test_w441_checkpoint_resume_preserves_provenance_and_budget` | 9, 10, 14 (persists & reloads via `SQLAlchemyCheckpointSaver`, preserves iter-1 metadata unchanged, enforces `max_searches=3`) | PASS |
| `test_w441_english_only_mixed_and_unknown_language_preserved` | 12, 13 (English excludes Persian and stays `original_variant` at iter 2; `mixed` and Arabic-script `unknown` keep exact original first) | PASS |
| `test_w441_gap_analysis_clears_pending_metadata_when_not_looping` | Budget exhaustion clears both `pending_queries` and `pending_query_metadata` | PASS |

---

## 8. Before vs After Behavior

| Case | Before (Wave 4.4) | After (Wave 4.4.1) |
|---|---|---|
| Initial `original_variant` executed in iteration 2 | `follow_up` (defect) | `original_variant` |
| Initial `english_equivalent` executed in iteration 2 | `follow_up` (defect) | `english_equivalent` |
| Genuine follow-up from `evidence_evaluation` | `follow_up` only if `iteration > 1` | `follow_up` (via `source_stage == "evidence_evaluation"` & not in `initial_planned_keys`) |
| Repeated initial query returned by `evidence_evaluation` | Could become `follow_up` | Stays `original` / `original_variant` / `english_equivalent` |
| `gap_analysis` filtering | Left stale `pending_query_metadata` | Keeps `pending_query_metadata` synced; clears to `[]` when not looping |

---

## 9. Backend & Frontend Quality Results
- **Backend Ruff (`ruff check app tests`):** `All checks passed!` (exit `0`)
- **Backend Mypy (`mypy app`):** `Success: no issues found in 71 source files` (exit `0`)
- **Alembic (`alembic heads`):** `a1c4e9f2b801 (head)` (single head, zero migrations)
- **Backend Pytest (`pytest -m "not live" --cov=app --cov-report=term-missing`):** **`174 passed in 19.73s`**, coverage **`88%`** (`5623` stmts, `688` missed = `87.76%`; `evidence_evaluation.py` `82%`, `gap_analysis.py` `94%`, `search.py` `92%`, `planning.py` `95%`, `multilingual.py` `91%`, `checkpointer.py` `86%`)
- **Frontend Typecheck (`npm.cmd run typecheck`):** exit `0`
- **Frontend Vitest (`npm.cmd test`):** **`8 passed (8)`** (`6.99s`)
- **Frontend Build (`npm.cmd run build`):** exit `0` (`6.88s`, `4507` modules)

---

## 10. Checkpoint Resume & Persistence Results
- Verified end-to-end with isolated SQLite `SQLAlchemyCheckpointSaver`: iteration-1 `executed_query_metadata` reloaded identically from checkpoint, remained unchanged during iteration 2, enforced `max_searches=3`, and labeled only the newly created `evidence_evaluation` query as `follow_up`.
- Existing Wave 4.1–4.4 checkpoint secret-redaction tests all passed untouched.

---

## 11. Database & Data Integrity Comparison
- PostgreSQL `16.16` was **not started, modified, or queried** in Wave 4.4.1 (no schema change, no live DB test required for this purely deterministic provenance correction).
- All 6 `data/reports/*` SHA-256 hashes verified **6/6 identical** pre-test vs post-test.

---

## 12. Remaining Limitations & Unexecuted Validations
- **NOT EXECUTED in Wave 4.4.1:**
  - Live PostgreSQL `16.16` runtime check (database untouched; offline SQLite checkpoint saver tested).
  - Live Ollama / DuckDuckGo search run (deterministic fake LLM & search used as required).
  - Playwright E2E and OS-level FastAPI crash-kill drill (no frontend/lifecycle code modified).
  - Python `3.12` GitHub Actions CI run on Wave 4.4.1 changes (no push performed; local runtime is Python `3.15.3`).
- Minor known behavior: if an external caller manually crafts a `pending_query_metadata` dict outside the graph with both a non-planned query and `source_stage == "evidence_evaluation"`, `search.py` trusts that internal state field by design (no LLM node can write `source_stage`).

---

## 13. Git Status & Confirmation
- `## main...origin/main` at `ac027ff8e5c4d951e9f4eccfb19d3e81f33614e7`
- Modified: `backend/app/agents/nodes/evidence_evaluation.py`, `backend/app/agents/nodes/gap_analysis.py`, `backend/app/agents/nodes/search.py`
- Untracked: `backend/tests/test_wave4_4_1_iteration_provenance.py`, `reports/PHASE_5_5_WAVE_4_4_1_QUERY_PROVENANCE_ITERATION_CORRECTION_REPORT.md`
- **Confirmed:** Zero `git commit`, `git push`, or other Git write operations were performed. Wave 4.5 was not started.

---

## 14. Final Verdict
**`PASS`** — The confirmed `iteration > 1` provenance defect is cleanly fixed using the authoritative lifecycle signal (`research_plan.planned_queries` + `evidence_evaluation` `source_stage`) with zero schema changes, `3` minimal file edits (`+69 / -5`), `5` comprehensive integration tests (`174/174` backend tests passing, `88%` coverage), green frontend checks, and 100% preserved user data.
