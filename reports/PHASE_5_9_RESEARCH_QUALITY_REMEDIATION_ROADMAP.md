# PHASE 5.9 — RESEARCH QUALITY REMEDIATION ROADMAP

**Project:** Researcher AI  
**Baseline HEAD:** `41b61632a5c3c7c5adebde0acf7009f2db3dc272`  
**Source Audit:** [PHASE_5_9_COMPREHENSIVE_RESEARCH_QUALITY_AND_EVIDENCE_INTEGRITY_AUDIT.md](file:///C:/AI/resercher-agent/reports/PHASE_5_9_COMPREHENSIVE_RESEARCH_QUALITY_AND_EVIDENCE_INTEGRITY_AUDIT.md)  
**Status:** Proposed Roadmap Only — **Not Implemented in Phase 5.9**  
**Date:** 2026-12-21

---

## 1. Executive Summary

This roadmap translates the **15 confirmed findings** (`4 HIGH`, `5 MEDIUM`, `2 LOW`, `4 INFORMATIONAL`) from the Phase 5.9 audit into narrow, incremental, testable waves preserving the existing single-agent LangGraph architecture, database schema, and security safeguards. No architectural rewrite is recommended.

---

## 2. Overall Research Quality Assessment

| Dimension | Current Maturity | Primary Gap |
|---|---|---|
| Search Fallback & Provenance | **Strong** | Minor raw error sanitization (`F59-07`), blocked-source attrs (`F59-13`) |
| Exact-Quote Recoverability | **Strong (EN/literal)** | Needs Persian digit/lexicon parity (`F59-01`) |
| Claim Verification | **Moderate (EN) / Weak (FA)** | English-only lexicons & no cross-lingual alignment (`F59-01`) |
| Synthesized Prose Citations | **Weak** | No automated validation on summary/notes (`F59-03`) |
| Stopping-Reason Honesty | **Weak** | Missing `stop_reason`, always `status="completed"` (`F59-02`) |
| Contradiction Detection | **Moderate** | Entity/version scoping & low-Jaccard recall (`F59-04`) |
| Freshness Checking | **Weak** | English-only regex, presence-only check (`F59-05`) |
| Security & Trust Boundaries | **Strong** | Add nonce wrapping on synthesis/eval inputs (`F59-14`) |

---

## 3. Prioritized Remediation Waves

| Wave | Priority | Findings | Objective |
|---|---|---|---|
| **Wave 4.6** | P0 (First) | `F59-02`, `F59-06`, `F59-10` | Explicit `stop_reason`, honest completion outcomes, omitted-count disclosure, and report table separation. |
| **Wave 4.7** | P1 | `F59-03` | Deterministic claim/citation validator for synthesized prose (`executive_summary`, `synthesis_notes`, `key_takeaways`). |
| **Wave 4.8** | P1 | `F59-01`, `F59-08`, `F59-05` | Persian lexicons/digits in `research_quality.py` & `web_extractor.py`, Persian freshness cues, RTL HTML/UI rendering. |
| **Wave 4.9** | P2 | `F59-04`, `F59-11` | Entity/version-scoped contradiction guardrails and question-analysis negation preservation check. |
| **Wave 4.10** | P2 | `F59-07`, `F59-13`, `F59-14`, `F59-09` | Error message sanitization, blocked-source provenance parity, nonce wrapping in eval/synthesis, configurable chunk cap review. |
| **Wave 4.11** | P3 | Benchmark | Implement the 14-case deterministic Research Quality Benchmark (Section 10). |

---

## 4. Wave 4.6 — Stopping-Reason Honesty & Truncation Transparency (`F59-02`, `F59-06`, `F59-10`)

- **Objective:** Never conflate sufficient evidence with iteration/search caps, zero findings, or provider failures.
- **Affected modules:** `state.py`, `nodes/gap_analysis.py`, `nodes/report_generation.py`, `nodes/evidence_extraction.py`, `nodes/synthesis.py`, `services/report_service.py`.
- **Expected changes:**
  - Add `stop_reason: str` to `ResearchGraphState` (`sufficient_evidence`, `max_iterations_reached`, `max_searches_reached`, `no_new_queries`, `provider_unconfigured`, `search_failed`, `insufficient_evidence`, `cancelled`).
  - Add `omitted_sources_count` / `omitted_findings_count` disclosures when slicing `usable[:10]`, `findings[:25]`, `verified[:20]`.
  - Move `contradicted` claims out of `established_findings` table into `Conflicting Information`.
- **Acceptance criteria:** Zero-finding/error runs never emit `"Research workflow completed successfully."` without disclosing incomplete/insufficient outcome and exact `stop_reason`.
- **Non-goals:** No database schema migration unless persisted `stop_reason` column is explicitly approved later (store in `report_json` first).

## 5. Wave 4.7 — Claim-Level Citation Validation for Synthesized Prose (`F59-03`)

- **Objective:** Ensure `executive_summary`, `synthesis_notes`, and `key_takeaways` cannot introduce fabricated URLs or unsupported numbers/dates.
- **Affected modules:** `nodes/synthesis.py`, `research_quality.py`, `services/report_service.py`.
- **Expected changes:** Add a pure deterministic post-synthesis validator that extracts URLs and numeric/date literals from synthesis output, checks membership against collected sources and verified `EvidenceItem`s, strips/flags ungrounded citations, and appends any warnings to `limitations`.
- **Acceptance criteria:** Fabricated URLs or ungrounded statistics in mocked synthesis responses are flagged deterministically and surfaced in `report_json`.

## 6. Wave 4.8 — Persian Research Quality, Freshness & RTL (`F59-01`, `F59-08`, `F59-05`)

- **Objective:** Bring Persian verification, query relevance, freshness detection, and RTL rendering to baseline parity with English.
- **Affected modules:** `research_quality.py`, `tools/web_extractor.py`, `nodes/evidence_evaluation.py`, `services/report_service.py`, `frontend/src/pages/ReportDetailPage.tsx`.
- **Expected changes:**
  - Add Persian stopwords, negation (`نه`, `نیست`, `نمی‌شود`, `بدون`, `عدم`, `فاقد`), hedging (`ممکن است`, `احتمالاً`), causal/conditional markers, and Persian digit (`۰-۹`) normalization.
  - Update `_compute_query_relevance()` regex to include Arabic/Persian script tokens.
  - Replace presence-only freshness check with recency window evaluation + Persian temporal cues (`جدیدترین`, `اخیر`, `امروز`, `امسال`).
  - Render `lang="fa" dir="rtl"` in HTML export and `dir="auto"` / `dir="rtl"` in `ReportDetailPage.tsx` when `question_language == "fa"`.

## 7. Wave 4.9 — Contradiction Scoping & Question Preservation (`F59-04`, `F59-11`)

- **Objective:** Reduce false-positive contradictions across versions/entities and detect dropped negations in question rewriting.
- **Affected modules:** `research_quality.py`, `nodes/question_analysis.py`.
- **Expected changes:** Require compatible product/version/entity scope before flagging numeric contradictions; add deterministic negation-token comparison between `raw_question` and `normalized_question` with fallback to `raw_question` if polarity flips.

## 8. Wave 4.10 — Defense-in-Depth & Hygiene (`F59-07`, `F59-13`, `F59-14`, `F59-09`)

- Sanitize non-keyed provider exception messages before storing in `search_errors`.
- Forward `matched_queries` / `matched_providers` / `query_attributions` on blocked source records.
- Wrap untrusted derived claim strings in `evidence_evaluation` and `synthesis` prompts using existing `wrap_untrusted_sources()` / nonce boundaries.

---

## 9. Deterministic Research Quality Benchmark Proposal (14 Cases)

*Design only — not implemented in Phase 5.9.*

| # | Case | Key Expected Behavior | Deterministic? | LLM Judge Needed? |
|---|---|---|---|---|
| 1 | Simple factual question | Single verified claim, exact quote, valid URL | Yes | No |
| 2 | Complex multi-part question | Subquestion decomposition, coverage report | Partially | Optional |
| 3 | Persian factual question | Persian negation/digits preserved, RTL output | Yes | No |
| 4 | Mixed FA-EN technical question | Original query preserved, tech tokens intact | Yes | No |
| 5 | Time-sensitive question | Stale sources penalized on recency window | Yes | No |
| 6 | Conflicting sources | Both sides preserved, `contradicted`, capped confidence | Yes | No |
| 7 | Insufficient evidence | `stop_reason="insufficient_evidence"`, score ≤ `0.25` | Yes | No |
| 8 | Irrelevant search results | Low relevance score, unsupported claims rejected | Yes | No |
| 9 | Duplicate / syndicated sources | Canonical URLs deduped; domain proxy disclosed | Yes | No |
| 10 | Misleading / injected page | Nonce boundary blocks instruction override | Yes | No |
| 11 | Primary source required | Official doc outranks blog/aggregator | Yes | No |
| 12 | Technical spec comparison | Versions separated (no false contradiction) | Yes | No |
| 13 | Ambiguous wording | Ambiguity warning disclosed (no silent guess) | Partially | Optional |
| 14 | Unanswerable question | Honest refusal / insufficient conclusion | Yes | No |

### Proposed Measurable Metrics (No Scores Invented)
- **Question Intent Preservation Rate:** Fraction of cases retaining negation, entities, versions, and dates between `raw_question` and `normalized_question` (automated).
- **Evidence Relevance Score:** Token/semantic overlap between query tokens (FA+EN) and retrieved body (automated).
- **Provenance Preservation Rate:** Fraction of `EvidenceItem`s retaining `source_id`, `chunk_id`, `actual_provider`, and `matched_queries` through final `report_json` (automated).
- **Claim Support Rate / Unsupported Claim Rate:** `supported / total_claims` and `unsupported / total_claims` (automated).
- **Prose Citation Validity Rate:** Fraction of URLs and numeric/date literals in synthesis prose matching retrieved evidence (automated).
- **Contradiction Precision / Recall:** Against labeled conflict pairs including version-distinct non-conflicts (automated on benchmark fixture).
- **Persian Semantic Preservation Rate:** Correct polarity/number/technical-token handling on Persian fixtures (automated; human review for nuance).

---

## 10. Dependencies, Implementation Order & Risks

- **Order:** `4.6` → `4.7` → `4.8` → `4.9` → `4.10` → `4.11`.
- **Key Risks:**
  - Overly aggressive prose citation stripping in Wave 4.7 could make summaries terse (mitigate by flagging/warning first before stripping).
  - Persian lexical rules in Wave 4.8 can introduce false-positive negations on prefix `ن` words (mitigate with explicit allow/word-boundary lists and regression tests).
  - Tighter contradiction scoping in Wave 4.9 may lower recall on unversioned conflicts (mitigate with labeled benchmark fixtures).

---

## 11. Acceptance Criteria & Definition of Done (Per Wave)

1. Narrow minimal diff touching only listed modules.
2. Zero regressions across existing `208` backend and `8` frontend tests.
3. New deterministic offline tests covering each fixed finding.
4. `ruff`, `mypy`, `alembic heads`, `pytest`, `typecheck`, `vitest`, `build` all pass cleanly.
5. Updated phase report clearly distinguishing offline vs. live verification.
