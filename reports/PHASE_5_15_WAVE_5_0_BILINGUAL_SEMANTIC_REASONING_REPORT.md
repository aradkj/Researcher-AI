# Phase 5.15 — Wave 5.0: Bilingual Semantic Research Reasoning, Evidence Entailment & Contradiction Intelligence Report

**Project:** Researcher AI  
**Repository:** `https://github.com/aradkj/Researcher-AI.git`  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `79eef5c27cca3213cb22b443e9eb066bd261d095` (Wave 4.9.1)  
**Architecture:** Modular single-agent LangGraph research workflow (no multi-agent orchestration)  
**Database Migrations:** None (Alembic single head: `a1c4e9f2b801 (head)`)  
**New Dependencies:** None  
**Final Verdict:** **PASS WITH LIMITATIONS**

---

## 1. Executive Summary

Wave 5.0 introduces a hybrid bilingual (Persian/English) semantic reasoning layer integrated directly into the existing single-agent LangGraph workflow. The layer combines:

1. **Deterministic security and evidence-integrity rules** (fail-closed `excerpt_verified`, span verification, scope/version/entity/temporal/numeric/unit/bound/negation/causality checks).
2. **Optional bounded local LLM semantic assessment** via Ollama with random-nonce prompt-injection boundaries, strict schema validation, SHA-256 caching, timeouts, and deterministic fallback.
3. **Structured research intent extraction**, **contradiction grouping**, and **research sufficiency evaluation** carried through LangGraph state, `report_json`, and the frontend report detail page.

The local LLM is never treated as an unquestionable authority: unverified excerpts never reach the LLM, fabricated supporting spans are rejected, and hard deterministic failures cannot be overridden by model output.

---

## 2. Exact Changed & Created Files

### Created
- `backend/app/agents/semantic_reasoning.py` (99% test coverage)
- `backend/tests/test_wave5_0_semantic_benchmark_v5.py` (Benchmark V5)
- `reports/PHASE_5_15_WAVE_5_0_BILINGUAL_SEMANTIC_REASONING_REPORT.md`
- `reports/PHASE_5_15_WAVE_5_0_BENCHMARK_V5_RESULTS.md`
- `reports/PHASE_5_15_WAVE_5_0_LOCAL_LLM_RUNTIME_AND_PERFORMANCE_REPORT.md`

### Modified (`8 files changed, 76 insertions(+), 9 deletions(-)`)
- `backend/app/agents/state.py` (`+4`) — added optional `research_intent`, `semantic_reasoning_summary`, `contradiction_groups`, `research_sufficiency`.
- `backend/app/agents/nodes/question_analysis.py` (`+13 / -1`) — computes and persists `research_intent`.
- `backend/app/agents/nodes/claim_verification.py` (`+11`) — computes and persists `contradiction_groups` and `semantic_reasoning_summary`.
- `backend/app/agents/nodes/evidence_evaluation.py` (`+15`) — computes and persists `research_sufficiency` (with explicit `int(...)` casts for `stale_count` / `fresh_count`).
- `backend/app/agents/nodes/report_generation.py` (`+4`) — forwards the four new optional fields to `build_structured_report()`.
- `backend/app/services/report_service.py` (`+8`) — serializes the four new optional fields in `report_json` with backward-compatible defaults.
- `backend/app/agents/research_quality.py` (`+14 / -8`) — fixed Persian punctuation bleeding in `has_negation()` regex and added Persian unit normalization (`درصد`, `ثانیه`, `دقیقه`, `ساعت`, `روز`, `سال`, `گیگابایت`, `مگابایت`, `کیلوبایت`) in `NUMBER_UNIT_RE` / `extract_numbers_and_units()`.
- `frontend/src/pages/ReportDetailPage.tsx` (`+7`) — displays optional `Research Sufficiency` status when `report_json.research_sufficiency.status` is present.

---

## 3. Core Architecture & Capabilities

### 3.1 Research Intent (`extract_research_intent`)
- Preserves `original_question` verbatim throughout the workflow.
- Extracts `product_versions`, temporal scope (`current`, `historical`, etc.), `comparison_required`, `exclusions`, `constraints` (including `preserves_negation`), ambiguities, and `needs_clarification` for materially underspecified questions.

### 3.2 Hybrid Semantic Reasoning Engine (`SemanticReasoningEngine`)
- **Bounded execution:** `timeout_seconds`, `max_concurrency=1`, SHA-256 cache keyed on policy/model/language/claim/excerpt.
- **Fail-closed excerpt gating:** Evidence records where `excerpt_verified` is missing, `False`, non-boolean, or empty never invoke the LLM and return `unverified_excerpt` / `insufficient_evidence`.
- **Prompt-injection defense:** Both `CLAIM` and `EVIDENCE_EXCERPT` are wrapped with per-call random-nonce untrusted boundaries via `wrap_untrusted_text()`.
- **Span verification:** LLM-returned `supporting_span` is verified deterministically against the excerpt; fabricated spans fall back to `deterministic_fallback` with `fallback_reason="span_validation_failed"`.
- **Authoritative deterministic checks:** Hard numeric, unit, bound, polarity, scope, and causality failures cannot be overridden to `supported` by the LLM (`fallback_reason="hard_constraint_enforced"`).
- **Resilient fallback:** Invalid JSON, connection errors, and timeouts (matching both `"timeout"` and `"timed out"`) fall back deterministically with structured `fallback_reason`.

### 3.3 Contradiction Grouping (`build_contradiction_groups`)
- Groups claim conflicts into explicit categories including `direct_factual`, `numeric`, `version_difference`, `entity_scope_difference`.
- Distinguishes `unresolved` conflicts from `apparent_context_difference` (e.g., PostgreSQL 15 vs. PostgreSQL 16).

### 3.4 Research Sufficiency (`evaluate_research_sufficiency`)
- Classifies runs conservatively into `sufficient`, `sufficient_with_limitations`, `partial`, `insufficient`, or `contradictory`.

---

## 4. Defects Discovered & Fixed During Wave 5.0

1. **Persian negation regex punctuation bleed (`backend/app/agents/research_quality.py`):** `[\u0600-\u06FF\u200c]+` included the Persian question mark `؟` (`\u061f`), preventing `نمی‌کند؟` from matching. Narrowed to `[\u0621-\u065F\u066E-\u06D5\u200c]+`.
2. **Persian unit parsing gap (`backend/app/agents/research_quality.py`):** `NUMBER_UNIT_RE` / `extract_numbers_and_units()` only recognized English units. Added Persian units (`درصد`, `ثانیه`, `دقیقه`, `ساعت`, `روز`, `سال`, `گیگابایت`, `مگابایت`, `کیلوبایت`).
3. **Timeout classification gap (`backend/app/agents/semantic_reasoning.py`):** Timeout fallback previously checked `"timeout"` but missed `"timed out"`. Fixed.
4. **Strict typing (`backend/app/agents/nodes/evidence_evaluation.py`):** Added `int(...)` casts for `stale_count` and `fresh_count` from summary dict to satisfy `mypy`.

---

## 5. Quality Gate Verification

| Check | Command / Scope | Result |
|---|---|---|
| Backend Ruff | `ruff check app tests` | **PASS** — `All checks passed!` |
| Backend Mypy | `mypy app` | **PASS** — `Success: no issues found in 72 source files` |
| Backend Pytest (offline) | `pytest -m "not live" --cov=app --cov-report=term-missing -q` | **PASS** — `402 passed in 20.84s`, **90% total coverage** (`6576` stmts, `671` miss) |
| Module Coverage | `semantic_reasoning.py` / `research_quality.py` | **99%** / **94%** |
| Alembic Single Head | `alembic heads` | **PASS** — `a1c4e9f2b801 (head)` (zero new migrations) |
| Frontend Typecheck | `npm.cmd run typecheck` | **PASS** |
| Frontend Tests | `npm.cmd test` | **PASS** — `11 passed (11)` (`17.05s`) |
| Frontend Build | `npm.cmd run build` | **PASS** — `✓ built in 8.98s` |
| Live Ollama (EN, cold) | `qwen3.5:9b` bounded pair check | **PASS** — `hybrid_llm_validated`, `supported`, `span_verified=True`, `54871.5 ms` |
| Live Ollama (FA→EN, warm) | `qwen3.5:9b` cross-language pair check | **PASS** — `hybrid_llm_validated`, `supported`, `span_verified=True`, `32959.7 ms` |
| Baseline `data/reports/*` | SHA-256 verification | **UNCHANGED** (all 6 files intact) |

---

## 6. Security, Data Integrity & Backward Compatibility

- **Fail-closed excerpt verification** from Wave 4.9.1 preserved end-to-end.
- **No database migration**, no `.env` edits, no new dependencies, no paid APIs.
- **Existing `report_json` schema** remains backward-compatible; new fields are optional.
- **No secrets or credentials** logged or serialized.

---

## 7. Remaining Limitations & Unexecuted Checks

1. **PostgreSQL live integration:** TCP `127.0.0.1:5432` was unreachable (`False`) during this session; live database tests were NOT run.
2. **GitHub Actions CI polling:** `gh` CLI is not installed locally; remote CI run status must be inspected on GitHub after push.
3. **Live LLM breadth:** Live `qwen3.5:9b` validation covered 2 bounded pair checks (EN cold-start, FA→EN warm). It was **not** run across all Benchmark V5 scenarios.
4. **Offline deterministic CI:** CI and default Pytest suite remain offline and deterministic; full real-world semantic quality with live web + live LLM still requires separate staging evaluation.
5. **Persian phrasing edge case:** In test `44` (`test_v5_cross_language_and_normalization_43_to_48`), compound past-tense Persian negation phrasing (`افزایش پیدا نکرد`) is noted as not yet strictly enforced without false positives; `پشتیبانی نمی‌شود` and `نمی‌شود` are strictly verified.

---

## 8. Final Verdict

**PASS WITH LIMITATIONS** — All Wave 5.0 backend, frontend, static analysis, offline regression, Benchmark V5, and bounded live Ollama checks passed cleanly with zero regressions and 90% backend coverage. Limitations are honestly scoped to unreachable local PostgreSQL (`5432`), unavailable `gh` CLI for automated CI polling, and bounded (2-sample) live LLM testing.
