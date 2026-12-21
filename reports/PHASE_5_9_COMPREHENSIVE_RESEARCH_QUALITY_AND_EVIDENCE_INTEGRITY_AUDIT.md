# PHASE 5.9 — COMPREHENSIVE RESEARCH QUALITY, EVIDENCE INTEGRITY & END-TO-END RESEARCH PIPELINE AUDIT

**Project:** Researcher AI  
**Repository:** `https://github.com/aradkj/Researcher-AI.git`  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `41b61632a5c3c7c5adebde0acf7009f2db3dc272` (`origin/main` identical)  
**Previous Completed Wave:** Wave 4.5.2 — Fallback Failure Semantics, Empty-Result Integrity & Post-Push Report Correction  
**Audit Type:** Audit-Only (Zero production code, test, migration, dependency, or Git writes)  
**Date:** 2026-12-21  
**Final Audit Verdict:** **`PARTIAL PASS`**

---

## 1. Executive Summary

Researcher AI implements a well-structured, **modular single-agent LangGraph research workflow** (not multi-agent orchestration) with notable deterministic safeguards: SSRF-safe fetching, URL canonicalization, multi-query/multi-provider provenance tracking, strict fallback failure semantics (Wave 4.5.2), nonce-delimited untrusted-source extraction prompts, strict Pydantic schemas (`extra="forbid"`), clause-level deterministic verification for English claims, and deterministic confidence calibration with hard safety caps.

However, green offline tests (`208` backend / `8` frontend) do **not** prove end-to-end research quality. Source-code inspection reveals **4 HIGH**, **5 MEDIUM**, **2 LOW**, and **4 INFORMATIONAL** findings (15 total) that materially limit quality guarantees—especially for **Persian-language research**, **synthesized narrative citations**, **stopping-reason honesty**, and **nuanced contradiction detection**.

Because of these important weaknesses and the absence of live PostgreSQL/Ollama/search-provider runtime verification in this audit, the verdict is **`PARTIAL PASS`**.

---

## 2. Audit Scope

This audit inspects the entire research lifecycle strictly from repository evidence:
- Intake, language detection, question analysis, planning, query simplification
- Search provider selection, fallback semantics (Waves 4.5, 4.5.1, 4.5.2), URL deduplication, provenance
- Web fetching, metadata extraction, source quality scoring
- Chunked evidence extraction, exact-quote recoverability, retry logic
- Claim decomposition, deterministic verification, contradiction detection
- Evidence evaluation, freshness checks, gap analysis, stopping conditions
- Synthesis, Markdown/HTML/JSON report generation, frontend rendering
- LangGraph state schema, checkpoint sanitization/resumption
- Trust boundaries / indirect prompt injection defenses
- Test suite coverage and validation status

Out of scope / untouched: production code edits, new dependencies, `.env` changes, DB migrations, live paid API calls, and Git commits/pushes.

---

## 3. Repository and Environment Baseline

### 3.1 Git Verification
- **Repository Root:** `C:/AI/resercher-agent`
- **Branch:** `main`
- **HEAD:** `41b61632a5c3c7c5adebde0acf7009f2db3dc272`
- **`origin/main`:** `41b61632a5c3c7c5adebde0acf7009f2db3dc272` (in sync)
- **Working Tree Before Audit:** Clean (zero modified/untracked files)
- **Recent Commits:**
  - `41b6163` — `fix(search): preserve unresolved fallback failures and update Wave 4.5.1 report addendum`
  - `86657b5` — Wave 4.5.1
  - `29ae80c` — Wave 4.5
  - `908b25f` — Wave 4.4.1
  - `ac027ff` — Wave 4.4
  - `2de9cbe` — Wave 4.3

### 3.2 Environment Inventory (Observed Locally)
- **OS:** Windows (`Microsoft Windows NT 10.0.22631.0`)
- **Python:** `Python 3.15.3` (`backend\.venv` absent; system `python` used)
- **Node.js / npm:** `v26.15.0` / `11.21.3`
- **Ollama CLI:** `0.40.24` (installed; live model execution not tested in this offline audit)
- **PostgreSQL CLI (`psql`):** Not found in `PATH` (live PostgreSQL runtime not tested)
- **Test Infrastructure:** `pytest` (offline `-m "not live"`), `ruff`, `mypy`, `alembic`, `vitest`, `tsc`, `vite`

---

## 4. Architecture Overview

Researcher AI is a **single-agent, multi-node LangGraph `StateGraph`** compiled in `backend/app/agents/graph.py` with typed shared state (`ResearchGraphState` in `backend/app/agents/state.py`).

```mermaid
flowchart TD
    START([START]) --> intake[intake]
    intake -->|valid| qa[question_analysis]
    intake -->|invalid/cancelled| END_NODE([END])
    qa --> plan[research_planning]
    plan --> search[search]
    search --> collect[source_collection]
    collect --> extract[evidence_extraction]
    extract --> verify[claim_verification]
    verify --> eval[evidence_evaluation]
    eval --> gap[gap_analysis]
    gap -->|can_loop| more[additional_research]
    more --> search
    gap -->|stop| synth[synthesis]
    gap -->|cancelled| done[completion]
    synth --> report[report_generation]
    report --> done
    done --> END_NODE
```

### Data-Lineage & Provenance Flow

```mermaid
flowchart LR
    Q[raw_question] --> L[detect_language + normalize]
    L --> P[planned_queries + query_metadata]
    P --> S[FallbackSearchProvider.search]
    S --> U[raw_by_canon dedupe + matched_queries/providers]
    U --> C[CollectedSource + final_url + quality_breakdown]
    C --> E[EvidenceItem + chunk_id + excerpt_match_type]
    E --> V[VerificationResult + supporting/contradicting_evidence_ids]
    V --> K[ConfidenceBreakdown + deterministic caps]
    K --> R[Markdown / HTML / JSON report]
```

---

## 5. Actual End-to-End Research Lifecycle

| Stage | Module | Primary Symbols | State Mutations / Notes |
|---|---|---|---|
| 1. Intake | `nodes/intake.py` | `make_intake_node` | Validates `len(raw) >= 5`, sets `question_language` via `detect_language()`. |
| 2. Question Analysis | `nodes/question_analysis.py` | `make_question_analysis_node` | Single LLM JSON call -> `title`, `normalized_question`, `objective`, `key_concepts`, `subquestions`. |
| 3. Planning | `nodes/planning.py` | `make_planning_node` | Prioritizes exact `raw_question` for `fa`/`mixed`/`unknown`; ignores LLM `origin`; dedupes queries. |
| 4. Search | `nodes/search.py` | `make_search_node` | Calls `FallbackSearchProvider`, tracks `configured_provider`, `actual_provider`, sanitized `provider_attempts`, canonical URL dedupe with `matched_queries`/`matched_providers`/`query_attributions`. |
| 5. Source Collection | `nodes/source_collection.py` | `make_source_collection_node` | SSRF check, safe HTTP fetch, HTML text extraction, date/author parsing, heuristic scoring. |
| 6. Evidence Extraction | `nodes/evidence_extraction.py` | `make_evidence_extraction_node` | Per-source chunking (`usable[:10]`), nonce-wrapped LLM JSON extraction, exact-quote match + bounded retry, `deduplicate_findings()`. |
| 7. Claim Verification | `nodes/claim_verification.py` | `make_claim_verification_node` | Deterministic clause decomposition + grounding in `research_quality.verify_claim_against_evidence()`. |
| 8. Evidence Evaluation | `nodes/evidence_evaluation.py` | `make_evidence_evaluation_node` | LLM identifies gaps/contradictions/follow-ups; deterministic `calibrate_confidence()` overrides LLM score. |
| 9. Gap Analysis | `nodes/gap_analysis.py` | `make_gap_analysis_node`, `route_after_gap_analysis` | Loops if `needs_more_research`, under `max_iterations`/`max_searches`, configured provider, and unseen queries. |
| 10. Synthesis | `nodes/synthesis.py` | `make_synthesis_node` | Separates verified/contradicted/unverified claims in prompt; LLM produces `executive_summary`, `synthesis_notes`, `key_takeaways`. |
| 11. Report Generation | `nodes/report_generation.py`, `services/report_service.py` | `build_structured_report` | Renders MD/HTML/JSON with XSS escaping and atomic non-overwriting file writes. |
| 12. Completion | `nodes/report_generation.py` | `make_completion_node` | Sets `status="completed"` for all non-cancelled runs (see `F59-02`). |

---

## 6. Research Planning Findings

- **Source-code verified strengths:**
  - Exact normalized `raw_question` is retained and prioritized first for `fa`, `mixed`, and `unknown` questions (`planning.py:72-86`).
  - LLM-supplied `origin` labels are never trusted; `classify_query_origin()` determines origin deterministically (`multilingual.py:167-182`).
  - Genuine follow-ups require both non-membership in `initial_planned_keys` and `source_stage == "evidence_evaluation"` (`search.py:92-96`, Wave 4.4.1).
  - Persian query simplification preserves technical/version/numeric tokens (`PEP 684`, `Python 3.12`, `PostgreSQL 16`, `WAL`, `TLS 1.3`, `۹۹`).
- **Weaknesses (`F59-11`):**
  - `question_analysis.py` has no deterministic check ensuring negation, dates, or constraints survive LLM rewriting into `normalized_question`.
  - No ambiguity/clarification-needed detector exists.

---

## 7. Search Quality Findings

- **Source-code verified strengths (Waves 4.5, 4.5.1, 4.5.2):**
  - `search_fallback_on_empty` defaults to `False` and is wired cleanly into `build_search_provider()`.
  - `FallbackSearchProvider.search()` enforces deterministic outcome precedence: `[]` is returned only when the configured chain completes without unresolved transient errors or attempt-limit truncation on configured providers (`providers.py:540-632`).
  - `last_provider_used` resets per call; `provider_attempts` records only `{"provider", "outcome"}`.
  - Canonical URL deduplication preserves `matched_queries`, `matched_providers`, and `query_attributions`.
- **Weaknesses:**
  - `F59-07`: Raw `str(exc)` from non-keyed providers (e.g., DuckDuckGo) flows into `search_errors` and report `limitations`.
  - `F59-12`: `eTLD+1` (`registrable_domain`) is only a domain-level proxy—syndicated articles and shared ownership are not detected.

---

## 8. Evidence Quality Findings

- **Relevance (`F59-01`):** `web_extractor._compute_query_relevance()` (`web_extractor.py:240-258`) extracts only `[a-z0-9]+` tokens, blinding relevance scoring for pure-Persian queries/documents.
- **Reliability:** `evaluate_source_quality()` applies a transparent static host list (`OFFICIAL_DOC_DOMAINS`) without blanket `.org` or HTTPS bonuses. It does **not** detect primary vs. secondary citations, sponsored/marketing content, or author credentials.
- **Freshness (`F59-05`):** `_FRESHNESS_RE` (`evidence_evaluation.py:18-21`) is English-only and limited to `2024–2029`. Even when triggered, `calibrate_confidence()` only checks whether **any** source has a non-empty `published_date`—it never verifies recency.
- **Completeness (`F59-06`, `F59-09`):** `usable[:10]` silently skips sources beyond 10; HTML text extraction caps at 12,000 chars and chunking defaults to `4 * 1200` (4,800 chars).
- **Exact-Quote Integrity:** Strong case-preserving normalization (`_norm_for_quote_match`) distinguishes `exact`, `normalized`, `approximate`, and `unverified` quotes; approximate matches are excluded from `verified_quotes_count`.

---

## 9. Evidence Provenance Findings

- Valid collected sources preserve `url`, `canonical_url`, `final_url`, `redirect_chain`, `provider`, `query_used`, `query_language`, `query_origin`, `matched_queries`, `matched_providers`, `query_attributions`, `published_date`, `author`, `retrieved_at`.
- `EvidenceItem` preserves `source_id`, `chunk_id`, `excerpt_match_type`, `excerpt_location`.
- Minor gap (`F59-13`): `status="blocked"` records in `source_collection.py:59-124` omit `matched_queries`, `matched_providers`, and `query_attributions`.

---

## 10. Contradiction Detection Findings (`F59-04`)

- **Deterministic strengths:** `are_claims_contradictory()` catches opposite polarity, bound direction conflicts (`at least` vs `up to`), and disjoint numeric values for matching units when topic Jaccard ≥ `0.40`. `deduplicate_findings()` checks contradiction **before** merging.
- **Gaps:**
  - Low-Jaccard paraphrases of conflicting facts slip past deterministic detection.
  - `are_claims_contradictory()` does not verify entity/version/period equality before flagging conflicts, risking false positives across product versions (e.g., PostgreSQL 15 vs. 16).
  - Persian negations and Persian digits are not recognized.
  - LLM-generated `contradictions` strings in `evidence_evaluation.py:78-84` are appended without verification.

---

## 11. Research Completeness and Stopping Logic (`F59-02`)

- `gap_analysis.py:28-44` evaluates `can_loop` but does **not** record a typed `stop_reason` (`sufficient_evidence`, `max_iterations_reached`, `max_searches_reached`, `no_new_queries`, `provider_unconfigured`, `search_failed`).
- `completion_node` (`report_generation.py:81-98`) always emits `status="completed"` and `"Research workflow completed successfully."` for non-cancelled runs, including runs with zero findings, provider errors, or `insufficient` confidence.

---

## 12. Final Answer and Citation Findings (`F59-03`, `F59-10`)

- The structured findings table ties each finding to `source_url`, `supporting_source_urls`, and `verification_status`.
- **Major Gap (`F59-03`):** Synthesized narrative prose (`executive_summary`, `synthesis_notes`, `key_takeaways`) has **no** deterministic claim-level citation validator. Hallucinated URLs, misattached citations, or unsupported statistics inside summary prose are not automatically caught.
- **Presentation Gap (`F59-10`):** `report_service.py:119-123` includes `contradicted` findings inside `established_findings` (`Main Findings & Supporting Evidence` table) rather than strictly isolating them in `Conflicting Information`.

---

## 13. Persian and Multilingual Quality (`F59-01`, `F59-08`)

- **Strengths:** Honest script/lexical `detect_language()`, Arabic `ي`/`ك` normalization, original Persian query preservation, technical-token prioritization in `_simplify_query()`, and explicit English-only-sources disclosure in reports.
- **Major Gaps:**
  - `research_quality.py` verification lexicons (`STOPWORDS`, `NEGATION_WORDS`, `HEDGING_WORDS`, `CAUSAL_TERMS`, `CONDITIONAL_PHRASE_RE`, `NUMBER_UNIT_RE`, `ENTITY_RE`) are English-only.
  - `web_extractor._compute_query_relevance()` ignores Persian tokens.
  - Cross-lingual grounding (Persian claim supported by English quote) lacks translation-aware alignment and frequently falls back to `unsupported`.
  - HTML export (`report_service.py:34`) hardcodes `<html lang="en">` with LTR CSS; `ReportDetailPage.tsx` lacks `dir="rtl"` / `dir="auto"`.

---

## 14. State and Checkpoint Integrity

- `checkpointer.py` implements fail-closed recursive secret scrubbing (known secret markers, credential-pattern keys, cycle detection, depth limit `_MAX_SANITIZE_DEPTH = 8`).
- `quote_metric_records` (`evidence_extraction.py:86-93`) prevents double-counting quote metrics across checkpoint resume.
- `search.py` canonical URL dedupe is idempotent on replay.
- **Untested live boundary:** Real PostgreSQL 16 checkpoint round-trip under process crash/restart was not executed in this offline audit.

---

## 15. Security and Trust Boundaries (`F59-07`, `F59-14`)

- **Confirmed strong protections:**
  - SSRF validation (`validate_external_url`), DNS resolution controls, safe redirect validation, content-type filtering, XSS escaping (`html.escape` before Markdown rendering), atomic non-overwriting report writes, path-traversal guards on deletion.
  - Extraction prompts wrap external pages in random-nonce boundaries (`<<<UNTRUSTED_SOURCE_DATA_{nonce}>>>`) and neutralize delimiter forgery.
  - Strict Pydantic output schemas (`extra="forbid"`) reject injected fields.
- **Defense-in-depth note (`F59-14`):** Downstream `evidence_evaluation` and `synthesis` prompts embed extracted `claim`, `contradictions`, and `gaps` strings without nonce boundaries.

---

## 16. Test Suite Assessment

- Backend suite: **19 test modules**, **`208 passed`**, **88% coverage** (`5763` stmts, `668` miss).
- Frontend suite: **1 test module** (`dashboard.test.tsx`), **`8 passed`**.
- **Strength:** Excellent coverage of security, URL canonicalization, fallback semantics, quote integrity, query provenance, and checkpoint sanitization.
- **Weakness:** Almost all workflow tests use stubbed LLMs/providers. Live model behavior (`qwen2.5:7b-instruct`), end-to-end Persian semantic fidelity, and synthesized-prose citation accuracy are not measured by the existing suite.

---

## 17. Performance and Reliability

- Up to 10 sources × (1 extraction call + up to 3 quote-retry calls) = up to **40 LLM calls** in `evidence_extraction` alone, plus `question_analysis` (1), `planning` (1), `evidence_evaluation` (1), `synthesis` (1), plus JSON-parse retries — significant latency on local Ollama `qwen2.5:7b-instruct`.
- Bounded `fetch_semaphore`, `max_chunks_per_source=4`, and `max_provider_attempts=3` prevent runaway memory/network usage.

---

## 18. Confirmed Findings Summary

| ID | Severity | Component | File / Location | Summary |
|---|---|---|---|---|
| `F59-01` | **HIGH** | Evidence Verification & Relevance | `research_quality.py:25-75`, `web_extractor.py:240-258` | English-only verification/negation/hedging/numeric/entity/relevance engines; Persian claims & docs bypass checks. |
| `F59-02` | **HIGH** | Completion / Stopping Logic | `gap_analysis.py:28-44`, `report_generation.py:81-98` | Missing `stop_reason`; `completion_node` always emits `status="completed"` even on failure/insufficient evidence. |
| `F59-03` | **HIGH** | Synthesis Citation Integrity | `synthesis.py:68-100`, `report_service.py:186-215` | No claim-level citation validation on synthesized narrative prose (`executive_summary`, `synthesis_notes`, `key_takeaways`). |
| `F59-04` | **HIGH** | Contradiction Detection | `research_quality.py:468-493, 534-580` | Jaccard-based detector misses nuanced conflicts, ignores entity/version scoping (false-positive risk), and accepts unverified LLM contradictions. |
| `F59-05` | **MEDIUM** | Freshness Evaluation | `evidence_evaluation.py:18-21, 102-113` | English-only `2024–2029` regex; `published_date` presence checked instead of actual recency. |
| `F59-06` | **MEDIUM** | Silent Prompt Truncation | `evidence_extraction.py:97`, `evidence_evaluation.py:69`, `synthesis.py:60-76` | Hard caps (`usable[:10]`, `findings[:25]`, `verified[:20]`) drop items without disclosing omitted counts. |
| `F59-07` | **MEDIUM** | Error Sanitization | `search.py:166-175`, `providers.py:433-439` | `search_errors` stores raw `str(exc)` from non-keyed providers (DDG) into report `limitations`. |
| `F59-08` | **MEDIUM** | Persian RTL Rendering | `report_service.py:34-70`, `ReportDetailPage.tsx:98-102` | Hardcoded `<html lang="en">` / LTR layout degrades mixed FA/EN readability and citation placement. |
| `F59-09` | **MEDIUM** | Deep-Page Truncation | `web_extractor.py:394, 407-419`, `common.py:94-96` | Default `4 * 1200` (4,800 chars) chunk cap skips deep sections of long technical pages. |
| `F59-10` | **LOW** | Report Table Grouping | `report_service.py:119-123` | `contradicted` claims appear inside `established_findings` table alongside `supported` claims. |
| `F59-11` | **LOW** | Question Analysis | `question_analysis.py:23-29`, `templates.py:68-83` | No deterministic negation/constraint check on LLM-rewritten `normalized_question`; no ambiguity detector. |
| `F59-12` | **INFORMATIONAL** | Source Independence | `research_quality.py:908-935` | `eTLD+1` domain proxy does not detect syndication, shared ownership, or shared primary source. |
| `F59-13` | **INFORMATIONAL** | Blocked Source Provenance | `source_collection.py:59-124` | `status="blocked"` records omit `matched_queries`/`matched_providers`/`query_attributions`. |
| `F59-14` | **INFORMATIONAL** | Secondary Prompt Injection | `synthesis.py:60-87`, `evidence_evaluation.py:64-77` | Derived claims/contradictions/gaps enter downstream prompts without nonce delimiters. |
| `F59-15` | **INFORMATIONAL** | Live Runtime Gap | Local Environment | `psql` absent; live PostgreSQL, Ollama, Tavily/Brave, and Playwright E2E not executed. |

**Counts:** 0 CRITICAL, 4 HIGH, 5 MEDIUM, 2 LOW, 4 INFORMATIONAL (**15 total**).

---

## 19. Architectural Limitations

- Single-pass LLM extraction per source chunk limits deep multi-hop reasoning across long documents.
- No semantic embedding model or cross-lingual NLI verifier is present; all deterministic verification is lexical/rule-based.
- No publisher-ownership or article-syndication graph exists.

---

## 20. Missing Tests

- End-to-end Persian claim verification with Persian negation/hedging/digits.
- Cross-lingual (Persian claim + English verbatim quote) grounding tests.
- Entity-scoped contradiction tests (e.g., PostgreSQL 15 vs. 16 non-contradictory differences).
- Synthesized-prose citation validation tests (fabricated URLs / unsupported numbers in `executive_summary`).
- Explicit `stop_reason` tests (`sufficient_evidence` vs `max_iterations_reached` vs `provider_failed`).
- RTL rendering verification in `ReportDetailPage`.
- Live PostgreSQL 16 + Ollama `qwen2.5:7b-instruct` integration tests (marked `@pytest.mark.live`).

---

## 21. Validation Results (Actually Executed — Offline Local)

| Command | Exit | Result |
|---|---|---|
| `python -m ruff check app tests` | 0 | **PASS** — `All checks passed!` |
| `python -m mypy app` | 0 | **PASS** — `Success: no issues found in 71 source files` |
| `python -m alembic heads` | 0 | **PASS** — `a1c4e9f2b801 (head)` |
| `python -m pytest -m "not live" --cov=app --cov-report=term-missing -q` | 0 | **PASS** — `208 passed in 22.24s`, **88% coverage** (`5763` stmts, `668` miss) |
| `npm.cmd run typecheck` | 0 | **PASS** (`tsc --noEmit`) |
| `npm.cmd test` | 0 | **PASS** — `1 passed (1)`, `8 passed (8)` in `7.13s` |
| `npm.cmd run build` | 0 | **PASS** — `✓ built in 7.10s` |

### Not Executed (Environmental / Policy)
- Live PostgreSQL 16 runtime checks (`psql` not in `PATH`; offline audit)
- Live Ollama `qwen2.5:7b-instruct` end-to-end runs (resource-intensive / outside offline audit)
- Live Tavily / Brave API calls (no paid API calls in audit)
- Playwright E2E tests (not run in this audit)

---

## 22. Risk Assessment

- **Highest User-Trust Risk:** Users reading Persian reports or executive summaries may mistake fluent LLM prose or `status="completed"` for verified, complete factual certainty when deterministic checks were bypassed (`F59-01`, `F59-02`, `F59-03`).
- **Moderate Quality Risk:** Stale sources passing freshness checks (`F59-05`), silent dropping of sources/findings beyond hard slice limits (`F59-06`), and false-positive/false-negative contradictions (`F59-04`).
- **Security Posture:** Strong baseline (SSRF, XSS, secret scrubbing, nonce extraction boundaries); residual secondary-injection surface (`F59-14`) is defense-in-depth.

---

## 23. Final Audit Verdict

**`PARTIAL PASS`**

The underlying architecture, fallback failure semantics (Wave 4.5.2), provenance tracking (Wave 4.5.1), security boundaries, and deterministic confidence calibration are sound and well-tested offline. However, **4 HIGH-severity research-quality/evidence-integrity gaps** (`F59-01` through `F59-04`) and the absence of live runtime verification prevent a full `PASS` verdict.
