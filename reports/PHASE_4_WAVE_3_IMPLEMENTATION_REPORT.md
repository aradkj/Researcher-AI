# PHASE 4 — WAVE 3: RESEARCH QUALITY ENGINEERING, CLAIM VERIFICATION, CONFIDENCE CALIBRATION & BENCHMARK CERTIFICATION

**Project:** Researcher Agent  
**Workspace:** `C:\AI\resercher-agent`  
**Date:** 2026-12-18  
**Scope:** Wave 3 ONLY (`AUD-M-003`, `AUD-H-001`, `AUD-H-007`, `AUD-H-002`, `B01–B10`)  
**Verdict:** **PASS** (all Wave 3 deterministic engineering deliverables implemented and verified; live PostgreSQL/Ollama/Playwright execution explicitly noted as not re-executed in this offline wave)

---

## 1. Executive Summary

Wave 3 refactored the monolithic 949-line LangGraph workflow into 11 cohesive, unit-testable node modules under `backend/app/agents/nodes/`, introduced a pure deterministic research-quality engine (`backend/app/agents/research_quality.py`), added a dedicated `claim_verification` stage between evidence extraction and evidence evaluation, replaced opaque LLM-supplied confidence scores with deterministic explainable confidence calibration, and added a 10-scenario offline research quality benchmark suite (`B01–B10`).

Two real defects were discovered and fixed during Wave 3 test execution:
1. **`NUMBER_UNIT_RE` regex missed `%`/`€` and single-letter `s`/`h` units** (due to `\b` after non-word characters), which prevented numeric conflict detection on percentages (`50%` vs `10%`, `85%` vs `40%`) and `20 s` vs `20 ms`. Fixed with `(?![A-Za-z0-9_])` and explicit unit alternatives.
2. **`verify_claim_against_evidence` left `numeric_consistency=True` on contradicted numeric mismatches** because the early `if clause_contradicted:` branch bypassed setting `all_num_ok = False`. Fixed so numeric and temporal flags always reflect detected mismatches even when a contradiction is also present.

All automated offline gates pass: Ruff (0 errors), Mypy (0 errors across 64 source files), Pytest (`86 passed in 5.75s`, `85%` coverage), Frontend `tsc --noEmit` (0 errors), Vitest (`6/6 passed`), and Vite production build (exit 0).

---

## 2. Scope Compliance & Out-of-Scope Confirmation

### Implemented (In Scope)
| Finding / Item | Status | Summary |
|---|---|---|
| `AUD-M-003` | **RESOLVED** | LangGraph workflow modularized into `nodes/*.py`; `graph.py` reduced from 949 lines to ~115-line assembler |
| `AUD-H-001` | **RESOLVED** | Per-source independent chunked extraction, exact excerpt recoverability check, semantic/token deduplication preserving corroboration & never merging contradictions |
| `AUD-H-007` | **RESOLVED** | Dedicated `claim_verification` node with strict Pydantic models (`extra="forbid"`), 5 statuses, compound-claim decomposition, numeric/unit/date/version checks, and report separation |
| `AUD-H-002` | **RESOLVED** | Deterministic explainable confidence calibration with exact thresholds (`>=0.80` high, `0.55–0.79` medium, `0.30–0.54` low, `<0.30` insufficient), mandatory penalties, and hard safety caps |
| `B01–B10` | **RESOLVED** | Deterministic offline benchmark suite with explicit assertions and metric formulas |

### Explicitly NOT Started (Out of Scope / Deferred to Wave 4)
- `AUD-M-007` (PostgreSQL LangGraph checkpointing)
- `AUD-M-008` (Memory Management DB/API/Dashboard)
- `AUD-M-011` (Dashboard & SSE improvements)
- `AUD-M-012` (Standalone coverage expansion project)
- `AUD-M-002` (Dependency cleanup / Python runtime migration)
- Redis, Celery, Kubernetes, authentication/RBAC, multi-agent orchestration.

---

## 3. Baseline Before Wave 3 vs Final State

| Metric | Pre-Wave-3 Baseline (End of Wave 2) | Post-Wave-3 Actual |
|---|---|---|
| `backend/app/agents/graph.py` size | 949 lines | 115 lines (thin assembler) |
| Node modules under `backend/app/agents/nodes/` | 0 (empty `__init__.py`) | 12 modules (`common`, `intake`, `question_analysis`, `planning`, `search`, `source_collection`, `evidence_extraction`, `claim_verification`, `evidence_evaluation`, `gap_analysis`, `synthesis`, `report_generation`, plus `__init__.py`) |
| Backend Ruff | 0 errors | 0 errors (`All checks passed!`) |
| Backend Mypy | 0 issues (51 files) | 0 issues (64 source files) |
| Backend Pytest (`-m "not live"`) | 67 passed | **86 passed** (`+19` tests) |
| Backend Coverage | 83% | **85%** (`4408` stmts, `655` missed) |
| Frontend `typecheck` / `vitest` / `build` | 0 / 6 passed / exit 0 | 0 / 6 passed / exit 0 |
| Alembic migrations | `6002eabf88ba_initial_schema.py` only | Unchanged (no schema migration required) |
| `data/reports/` existing files | 6 files | 6 files (all untouched) |
| Git repository (`.git`) | `False` | `False` (zero Git operations performed) |

---

## 4. Safety & Integrity Verification

- No Git initialization or write operations executed (`Has .git: False`).
- No database migrations created or executed; only `6002eabf88ba_initial_schema.py` exists in `backend/migrations/versions/`.
- All 6 pre-existing report artifacts in `data/reports/` remain untouched:
  - `b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.{html,json,md}`
  - `b-tree-vs-gin-indexes-in-postgresql-16-77b15309.{html,json,md}`
- No new Python or npm dependencies installed.
- No Python runtime or Windows ExecutionPolicy modifications performed.
- All Wave 1 protections (semaphores, queued lifecycle, startup recovery, shielded cancellation, agent config enforcement, threadpool DB hygiene, atomic report persistence/cleanup) and Wave 2 protections (DDG UTF-8/structural parser/fallback, `canonicalize_url`, metadata & tiered scoring, nonce prompt-injection boundaries, `extra="forbid"`, `PinnedPublicIPBackend`, `_safe_markdown_url`) preserved and passing.

---

## 5. Architecture Note & Modular Graph (`AUD-M-003`)

**Classification:** Modular single-agent LangGraph research workflow with specialized pipeline nodes (**NOT** a multi-agent orchestration platform).

```text
START -> intake -> question_analysis -> research_planning -> search
      -> source_collection -> evidence_extraction -> claim_verification
      -> evidence_evaluation -> gap_analysis
           |-- (needs_more & budget left) -> additional_research -> search
           |-- (cancelled) -> completion -> END
           `-- (done) -> synthesis -> report_generation -> completion -> END
```

### Files Created / Modified
- **Created:**
  - `backend/app/agents/research_quality.py` (440 stmts, 92% coverage)
  - `backend/app/agents/nodes/common.py` (92 stmts, 95% coverage)
  - `backend/app/agents/nodes/intake.py` (14 stmts, 93% coverage)
  - `backend/app/agents/nodes/question_analysis.py` (22 stmts, 91% coverage)
  - `backend/app/agents/nodes/planning.py` (24 stmts, 92% coverage)
  - `backend/app/agents/nodes/search.py` (41 stmts, 90% coverage)
  - `backend/app/agents/nodes/source_collection.py` (62 stmts, 77% coverage)
  - `backend/app/agents/nodes/evidence_extraction.py` (124 stmts, 88% coverage)
  - `backend/app/agents/nodes/claim_verification.py` (34 stmts, 97% coverage)
  - `backend/app/agents/nodes/evidence_evaluation.py` (50 stmts, 78% coverage)
  - `backend/app/agents/nodes/gap_analysis.py` (30 stmts, 93% coverage)
  - `backend/app/agents/nodes/synthesis.py` (44 stmts, 98% coverage)
  - `backend/app/agents/nodes/report_generation.py` (23 stmts, 87% coverage)
  - `backend/tests/test_wave3_quality.py` (18 tests)
  - `backend/tests/test_wave3_benchmark.py` (`B01–B10` suite)
- **Modified:**
  - `backend/app/agents/state.py` (added `EvidenceItem` and additive provenance/verification/calibration fields)
  - `backend/app/agents/nodes/__init__.py` (re-exports)
  - `backend/app/agents/graph.py` (thin assembler; preserves `_fetch_metadata_proxy` so existing `patch("app.agents.graph.fetch_and_extract_source_metadata")` tests continue working unchanged)
  - `backend/app/services/report_service.py` (additive verification column, Unverified/Unsupported section, Confidence Calibration Breakdown section, `report_json` schema_version `1.1`)
  - `backend/app/services/research_service.py` (stores `confidence_breakdown`, `verification_results`, `duplicate_findings_removed`, `truncated_sources_count`, `extraction_failures` in `research_sessions.state_snapshot_json`)

---

## 6. Workstream B — Per-Source Evidence Extraction (`AUD-H-001`)

- Each usable source is processed in its **own** LLM call with **only** that source's chunks wrapped via `wrap_untrusted_sources(...)` (Wave 2 random-nonce isolation preserved).
- `chunk_source_text(...)` deterministically splits on paragraph -> sentence -> space boundaries with controlled overlap (defaults: `chunk_size=1200`, `overlap=120`, `max_chunks=4`) and returns `(chunks, truncated)`. Truncated sources are explicitly flagged (`extraction_status="truncated"`, `truncated=True`, incremented `truncated_sources_count`).
- `verify_excerpt_in_source(...)` confirms excerpts are recoverable via whitespace/case-normalized substring match (with 90% sentence content-token overlap fallback) and records `excerpt_verified` and `excerpt_location`. Fabricated quotes are marked `excerpt_verified=False`.
- Schema validation failures (including injected unexpected fields) mark only that source `extraction_status="failed"`, record an entry in `extraction_failures`, emit the preserved warning `"Rejected malformed or unexpected fields..."`, and do not crash the graph.
- `deduplicate_findings(...)` merges exact and high-similarity (`>=0.68` Jaccard) paraphrases **only when qualifiers match** (same polarity, years, versions, and numbers/units), preserves all independent `supporting_source_urls`, `supporting_source_ids`, and `evidence_ids`, and **never** merges contradictory claims.

---

## 7. Workstream C — Dedicated Claim Verification (`AUD-H-007`)

- Implemented in `backend/app/agents/nodes/claim_verification.py` and `verify_claim_against_evidence(...)`.
- Strict Pydantic models (`extra="forbid"`): `DecomposedClauseResult`, `VerificationResult`.
- Five explicit verification statuses: `supported`, `partially_supported`, `unsupported`, `contradicted`, `unverifiable`.
- Compound claims are decomposed into independently verifiable clauses (`decompose_claim`). One supported clause cannot validate an unsupported sibling clause (yields `partially_supported`).
- Checks numeric values + normalized units (`%`, `s`, `ms`, `min`, `h`, `d`, `yr`, `bytes`, `x`, etc.), ISO dates, years, product versions, and negation polarity.
- Contradictions are scanned across **all** collected evidence items (not only the cited source).
- Final report rendering (`report_service.py`) places `unsupported` and `unverifiable` findings in a separate **Unverified / Unsupported Claims (Excluded from Definitive Conclusions)** section, and `synthesis.py` separates verified, contradicted, and unverified claims in the synthesis prompt.

---

## 8. Workstream D — Deterministic Confidence Calibration (`AUD-H-002`)

- Exact thresholds (`classify_confidence`):
  - `>= 0.80` -> `high`
  - `0.55–0.79` -> `medium`
  - `0.30–0.54` -> `low`
  - `< 0.30` -> `insufficient`
- Strict determinism: zero randomness, zero current clock, zero opaque LLM numeric override (raw LLM `confidence_level` / `confidence_score` is overridden in `evidence_evaluation_node`).
- Positive components: `base_support` (max `0.60`), `source_corroboration` across **unique independent domains** (max `0.25`), `source_quality` (max `0.15`).
- Mandatory penalties: `single_source` (`-0.18`), `contradictions` (`-0.22` per, cap `0.40`), `unsupported_claims` (`-0.12` per, cap `0.35`), `partial_support` (`-0.08` per, cap `0.25`), `unverifiable_claims` (`-0.12` per, cap `0.30`), `numeric_or_temporal_mismatch` (`-0.15` per, cap `0.35`), `unanswered_subquestions` (proportional up to `-0.15`), `incomplete_extraction` (`-0.08`), `missing_publication_dates` (`-0.05` when freshness required).
- Hard safety caps: zero support/partial -> `<=0.25`; any contradiction -> `<=0.64`; single domain -> `<=0.74`; any unsupported/partial -> `<=0.78`.
- Full explainable `ConfidenceBreakdown` stored in state, `research_sessions.state_snapshot_json`, `report_json.confidence.breakdown`, and rendered in Markdown/HTML reports.

*Limitation note:* Confidence is a deterministic measure of internal evidence support, not a calibrated mathematical probability of ground-truth correctness.

---

## 9. Workstream E — Deterministic Benchmark Suite (`B01–B10`)

Executed via `backend/tests/test_wave3_benchmark.py` (strictly offline, zero network/Ollama dependency):

| ID | Scenario | Verified Assertion | Result |
|---|---|---|---|
| `B01` | Simple factual research | Exact excerpt verified as `supported` with `ev-b01` linkage | PASS |
| `B02` | Complex technical research | Long multi-paragraph doc deterministically chunked with `max_chunks=4`, `truncated=True` | PASS |
| `B03` | Multi-source comparison | Duplicate paraphrase merged across 2 domains preserving both source URLs (`removed=1`) | PASS |
| `B04` | Contradictory evidence | `50%` vs `10%` preserved unmerged (`removed=0`), status `contradicted`, confidence `<=0.64` | PASS |
| `B05` | Time-sensitive missing dates | Freshness query with `published_date=None` applies `missing_publication_dates` penalty, blocks `high` | PASS |
| `B06` | Unsupported claims | Unverified `300%` claim rejected as `unsupported` with `numeric_consistency=False` | PASS |
| `B07` | Missing evidence | Unconfigured search yields `insufficient`, `findings=[]`, honest summary | PASS |
| `B08` | Outdated information | `PostgreSQL 14` (2025) vs `PostgreSQL 16` (2023) flagged `temporal_ok=False` with version mismatch | PASS |
| `B09` | Ambiguous questions | Scope decomposed, partial finding triggers bounded `additional_research` (`iteration=2`) | PASS |
| `B10` | Adversarial web content | Forged nonce delimiter neutralized; injected `execute_command` field rejected by strict schema | PASS |

### Computed Benchmark Metrics
| Metric | Formula | Value |
|---|---|---|
| Benchmark pass rate | `passed_scenarios / total_scenarios` | `10 / 10` (`100%`) |
| Duplicate reduction rate (`B03`) | `duplicates_removed / expected_duplicates` | `1 / 1` (`100%`) |
| Contradiction preservation (`B04`) | `unmerged_conflicting_claims / conflicting_claims` | `2 / 2` (`100%`) |
| Numeric/version mismatch detection (`B06`, `B08`) | `detected_mismatches / injected_mismatches` | `2 / 2` (`100%`) |
| Adversarial field rejection (`B10`) | `rejected_injected_outputs / injected_outputs` | `1 / 1` (`100%`) |

---

## 10. Verification Classification (Honesty Matrix)

| Verification Layer | Executed in Wave 3? | Result |
|---|---|---|
| Unit tests (nodes, chunking, excerpt, dedup, verification, calibration) | **Yes** | 18/18 passed (`test_wave3_quality.py`) |
| Offline workflow integration tests (mocked LLM & search) | **Yes** | Passed (`test_langgraph_workflow.py`, `test_wave2_hardening.py`, `test_wave3_quality.py`, `test_wave3_benchmark.py`) |
| Wave 1 & security regression tests | **Yes** | 100% passed (`86/86` total backend tests) |
| Static analysis (`ruff`, `mypy`) | **Yes** | 0 errors / 0 issues (64 source files) |
| Frontend `tsc --noEmit`, Vitest, `vite build` | **Yes** | 0 errors / 6/6 passed / built in 12.57s |
| Live PostgreSQL 16 execution | **Not executed** | Service was stopped at Wave 3 baseline; no schema changes made |
| Live Ollama (`qwen2.5:7b-instruct`) research run | **Not executed** | Wave 3 benchmark & tests are strictly offline/deterministic |
| Live Playwright E2E | **Not executed** | No frontend UI layout changes in Wave 3 |

---

## 11. Defects Found & Fixed During Wave 3

1. **`NUMBER_UNIT_RE` non-word boundary bug (`research_quality.py`):** `\b` failed after `%`/`€` and single-letter `s`/`h` were absent, breaking percentage conflict detection and `s` vs `ms` unit detection. Fixed with `(?![A-Za-z0-9_])` and explicit unit alternatives.
2. **`numeric_consistency` / `temporal_consistency` flag omission (`research_quality.py`):** Contradicted branch skipped updating `all_num_ok` / `all_temp_ok`. Fixed so flags always reflect mismatches.
3. **Ruff cleanup (`research_quality.py`):** Removed unused `dataclasses.field`, simplified `SIM102`/`SIM103`.
4. **Benchmark `B09` fixture (`test_wave3_benchmark.py`):** Initial fixture had empty findings, which hit the honest no-evidence fast path before LLM evaluation. Updated with 1 partial finding so `gap_analysis` genuinely routes to `additional_research`.

---

## 12. Residual Risks & Next Steps (Wave 4 Candidates)

- **Heuristic grounding limits:** Deterministic lexical/numeric claim verification catches fabricated excerpts, negation flips, version/year/unit mismatches, and numeric conflicts reliably offline, but cannot catch subtle paraphrased semantic distortions without an independent live-model verifier or curated corpus.
- **No schema migration yet for per-source verification columns:** Wave 3 persists verification results and confidence breakdowns in `report_json` and `research_sessions.state_snapshot_json` without altering SQLAlchemy tables. Dedicated relational columns can be considered only if query filtering becomes a requirement.
- **Next Phase (Wave 4, when authorized):**
  - `AUD-M-007` (PostgreSQL LangGraph checkpointing)
  - `AUD-M-008` (Memory Management DB/API/Dashboard)
  - `AUD-M-011` (Dashboard & SSE improvements, including displaying verification status & confidence breakdown badges)
  - `AUD-M-012` (Coverage expansion on `ollama_service.py`, `ollama/client.py`, `repositories.py`)
  - Live end-to-end PostgreSQL + Ollama certification run of the Wave 3 pipeline on the original PostgreSQL indexing benchmark question.
