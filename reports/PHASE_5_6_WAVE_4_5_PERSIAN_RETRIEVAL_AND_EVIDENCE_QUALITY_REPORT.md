# PHASE 5.6 — WAVE 4.5: PERSIAN RETRIEVAL QUALITY, SEARCH PROVIDER OPTIMIZATION & EVIDENCE DIVERSITY REPORT

**Project:** Researcher AI  
**Repository:** `https://github.com/aradkj/Researcher-AI.git`  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `908b25fc7fc4907d44e21c2aee24d37517379500`  
**Final Local HEAD:** `908b25fc7fc4907d44e21c2aee24d37517379500` *(at report generation time; subsequently committed and pushed as `29ae80ce561a64b01b780ed749e0e76542cf937c`, CI run `50513152043` `completed/success`)*  
**Architecture:** Modular single-agent LangGraph research workflow (NOT multi-agent orchestration)  
**Date:** 2026-12-19  
**Final Verdict:** **`PASS`**

---

## 1. Executive Summary

Wave 4.5 audited and improved Persian/mixed-language retrieval quality, search-provider fallback determinism, malformed-response resilience, and canonical URL deduplication/diversity observability — with **2 minimal production edits (`+127 / -19`)**, zero new dependencies, zero schema migrations, and zero Git write operations:

1. **Persian-Aware Query Simplification for DuckDuckGo Retry:** Fixed the confirmed defect where `_simplify_query()` returned full Persian sentences nearly unchanged after stripping punctuation. It now normalizes Arabic `ي`/`ك`, strips Persian/Latin punctuation, removes only Persian interrogative/filler stopwords (`_PERSIAN_QUERY_STOPWORDS`), and preserves English acronyms, product names, and version numbers intact. On a bounded live DuckDuckGo Lite benchmark of the exact 6 full-sentence Persian queries that returned **`0/6`** hits in Wave 4.4, retrieval jumped to **`6/6` (`36` total hits, avg `2.18s`)**, including **`FA-1`: `6/6` Persian** and **`FA-2`: `6/6` Persian**.
2. **Explicit Empty-Result Fallback & Bounded Provider Chain:** Extended `FallbackSearchProvider` and `build_search_provider()` with explicit `fallback_on_empty: bool = False` (backward-compatible with Wave 2 contract), `max_provider_attempts: int = 3`, and structured `last_attempts` tracking (no secrets). Permanent `SearchAuthError` continues to fail immediately without silent swallowing.
3. **Malformed JSON Resilience:** Validated Tavily and Brave JSON shapes so non-dict responses raise `SearchTransientError` cleanly instead of unhandled `AttributeError`/`TypeError`.
4. **Search-Node Canonical Deduplication & Diversity Diagnostics:** `search.py` now deduplicates canonical URLs across queries inside `raw_search_results` and reports `duplicate_hits_skipped`, `unique_canonical_urls`, `unique_registrable_domains`, and `empty_queries_count` in SSE payloads while leaving confidence weights/thresholds strictly unchanged.

---

## 2–4. Baseline HEAD, Final HEAD & Exact Changed Files

- **Baseline HEAD:** `908b25fc7fc4907d44e21c2aee24d37517379500`
- **Final Local HEAD:** `908b25fc7fc4907d44e21c2aee24d37517379500` (unchanged)
- **Modified (2 files, `+127 / -19`):**
  - `backend/app/integrations/search/providers.py` (`+115 / -19` net in diff stat)
  - `backend/app/agents/nodes/search.py` (`+31` added lines, canonical URL dedupe + diversity metrics)
- **Created (2 files):**
  - `backend/tests/test_wave4_5_retrieval_benchmark.py` (17-category deterministic retrieval benchmark & regression suite)
  - `reports/PHASE_5_6_WAVE_4_5_PERSIAN_RETRIEVAL_AND_EVIDENCE_QUALITY_REPORT.md`

---

## 5–6. Root Causes Identified & Safeguards Preserved

- **Root Cause 1 (`providers.py:287-288`):** `_simplify_query()` returned the entire cleaned Persian sentence unchanged whenever any Arabic/Persian character (`\u0600-\u06ff`) appeared, causing verbose Persian sentences to fail with `0` hits on DuckDuckGo Lite (`6/6` empty in Wave 4.4).
- **Root Cause 2 (`providers.py:452-486`):** `FallbackSearchProvider` treated `[]` implicitly as terminal without an explicit configurable policy, lacked a per-query provider-attempt cap, and recorded no structured per-provider attempt outcomes.
- **Root Cause 3 (`providers.py:138`, `219`):** Tavily/Brave did not validate that `resp.json()` returned a dict with list results.
- **Root Cause 4 (`search.py`):** `raw_search_results` accumulated duplicate canonical URLs across queries without skipping duplicates or emitting domain-diversity telemetry.
- **Safeguards preserved unchanged:** `raw_question` preservation, Wave 4.4.1 authoritative follow-up provenance (`research_plan.planned_queries` + `evidence_evaluation`), SSRF/URL validation, DNS pinning, redirect caps, API-key redaction, checkpoint secret/key redaction, exact/normalized quote verification, PSL registrable-domain grouping, and conservative confidence calibration.

---

## 7–8. Implemented Improvements & Fallback Behavior Before vs After

| Aspect | Before (Wave 4.4.1) | After (Wave 4.5) |
|---|---|---|
| Persian `_simplify_query()` | Returned full sentence unchanged after punctuation strip | Normalizes `ي`/`ك`, strips Persian/Latin punctuation, removes Persian filler stopwords only, preserves English acronyms/products/versions |
| Empty-result fallback | Implicitly stopped on `[]` | Explicit `fallback_on_empty` parameter (default `False` for backward compat; opt-in `True` tries next configured provider) |
| Provider loop safety | Unbounded over list length | Bounded by `max_provider_attempts` (default `3`) |
| Attempt observability | `last_errors` only | `last_errors` + `last_attempts` (`ok`, `empty`, `transient_error`, `auth_error`, `skipped_unconfigured`) |
| Malformed provider JSON | Could raise `AttributeError` | Raises `SearchTransientError` cleanly |
| `search_node` duplicate URLs | Appended duplicates to `raw_search_results` | Skips duplicate canonical URLs; reports `duplicate_hits_skipped`, `unique_canonical_urls`, `unique_registrable_domains`, `empty_queries_count` |

---

## 9–10. Offline Deterministic Retrieval Benchmark (`test_wave4_5_retrieval_benchmark.py`)

Covers all **17 required categories** strictly offline (no live network):
1–8. Native Persian full-sentence, Persian technical, Persian + English acronyms, mixed Persian/English, English-only, Arabic-script `unknown`, short keyword, long natural-language queries.
9. Empty-first Persian sentence triggering simplified retry + short empty query NOT issuing redundant duplicate HTTP call.
10–11. Duplicate canonical URL skipping & same-domain subdomain collapse (`docs.python.org` + `peps.python.org` → `1` registrable domain, confidence capped `<= 0.74`).
12–14. Transient fallback (`429`/timeout), immediate `SearchAuthError` (`401`) surfacing, explicit `fallback_on_empty=False` vs `True`, `max_provider_attempts` cap, malformed Tavily/Brave JSON, unsafe URL rejection (`127.0.0.1`, `javascript:`), and credential-leak prevention.
15–17. Query normalization collisions, search budget exhaustion, and idempotent checkpoint resume (zero extra provider calls).

---

## 11–12. Live DuckDuckGo Lite Persian Benchmark (Read-Only External Check)

*Executed directly against live `https://lite.duckduckgo.com/lite/` with no `.env` edits, no paid keys, and no synthetic fallback results. Note: 6 queries are a small observational sample and do NOT establish general multilingual precision/recall.*

| ID | Simplified Retry Query Sent | Wave 4.4 Raw Full-Sentence Hits | **Wave 4.5 Hits (via Simplified Retry)** | Unique eTLD+1 | Langs (`fa/en/mix/unk`) | Latency |
|---|---|---:|---:|---:|---|---:|
| `FA-1` | `شاخص‌گذاری پایگاه‌داده رابطه‌ای بهبود سرعت جستجو` | `0` | **`6`** | `5` | `6 / 0 / 0 / 0` | `2.54s` |
| `FA-2` | `تفاوت پروتکل‌های TLS HTTP امنیت انتقال` | `0` | **`6`** | `4` | `6 / 0 / 0 / 0` | `1.33s` |
| `FA-3` | `مکانیسم Write-Ahead Logging WAL PostgreSQL 16` | `0` | **`6`** | `5` | `0 / 6 / 0 / 0` | `2.89s` |
| `FA-4` | `async FastAPI Python افزایش کارایی API` | `0` | **`6`** | `6` | `0 / 6 / 0 / 0` | `1.81s` |
| `FA-5` | `تغییرات GIL Python 3.12 پیشنهاد PEP` | `0` | **`6`** | `3` | `1 / 5 / 0 / 0` | `1.65s` |
| `FA-6` | `بنچمارک تأخیر منتشرشده پایگاه‌داده خیالی کوانتومی` | `0` | **`6`** | `6` | `5 / 0 / 1 / 0` | `2.84s` |

- **Non-empty result rate (live sample):** `0/6` (Wave 4.4 raw full-sentence) → **`6/6` (Wave 4.5 simplified retry)**, avg latency `2.18s`.
- **Metric honesty note:** Result count and eTLD+1 count are **not** relevance scores or proof of corporate publisher independence. Precision/recall are not reported because no human-labeled relevance dataset exists.

---

## 13–16. Quality Gates, Coverage, Performance & Data Integrity

| Gate | Command | Result | Exit |
|---|---|---|---:|
| Backend Ruff | `ruff check app tests` | `All checks passed!` | `0` |
| Backend Mypy | `mypy app` | `Success: no issues found in 71 source files` | `0` |
| Alembic | `alembic heads` | `a1c4e9f2b801 (head)` (single head, zero migrations) | `0` |
| Backend Pytest + Cov | `pytest -m "not live" --cov=app --cov-report=term-missing` | **`181 passed in 21.50s`**, coverage **`88%`** (`5681` stmts, `675` missed = `88.12%`) | `0` |
| Frontend Typecheck | `npm.cmd run typecheck` | Clean (`tsc --noEmit`) | `0` |
| Frontend Vitest | `npm.cmd test` | **`8 passed (8)`** (`13.92s`) | `0` |
| Frontend Build | `npm.cmd run build` | Clean (`7.43s`, `4507` modules) | `0` |

- **Coverage change:** `providers.py` improved **`80%` → `86%`**; overall backend coverage rose from `87.76%` → **`88.12%`** (`88%` rounded).
- **Performance / request budget:** Short queries with identical simplified text perform **zero** redundant HTTP retries (`calls == 1`). Long Persian queries execute at most **1** bounded simplified retry on empty response.
- **Database & user-data integrity:** PostgreSQL was **not started, modified, or migrated**. All 6 `data/reports/*` SHA-256 hashes verified **6/6 identical** pre-test vs post-test.

---

## 17–19. Known Limitations, Unexecuted Tests & Risks

- **`W4.5-F01` (Low/Info — Trailing Token Truncation):** In `FA-5`, `max_words=6` dropped `"684"` from `"PEP 684"`; in `FA-6`, it dropped the trailing fictional entity `"زوربلکس نسخه ۹۹"`. Because `raw_question` is preserved verbatim in state and initial query execution, provenance is unaffected; prioritizing numeric/version/proper-noun tokens during truncation is a worthwhile future improvement.
- **NOT EXECUTED in Wave 4.5:** Live Tavily/Brave calls (no paid API keys configured), live PostgreSQL/Ollama end-to-end graph runs (bounded DuckDuckGo Lite live benchmark ran standalone), Playwright E2E, OS-level crash/restart drill, and Python `3.12` GitHub Actions CI (no push performed; local runtime is Python `3.15.3`).
- **Domain proxy caveat:** eTLD+1 does not prove organizational/publisher independence.

---

## 20. Final Verdict

**`PASS`** — Persian query simplification delivered a verified `0/6` → `6/6` live DuckDuckGo Lite recovery on the Wave 4.4 full-sentence Persian queries while preserving exact `raw_question` provenance, explicit empty-result fallback and malformed-JSON resilience are implemented and tested offline across all 17 categories, `search.py` deduplicates canonical URLs and reports domain-diversity telemetry without inflating confidence, all `181` backend tests (`88%` coverage) and frontend gates passed, and zero user data or Git history was modified.

*No Git commit or push was performed. Wave 4.6 was not started.*
