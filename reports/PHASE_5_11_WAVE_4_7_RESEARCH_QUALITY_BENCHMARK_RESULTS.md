# PHASE 5.11 — WAVE 4.7: DETERMINISTIC RESEARCH QUALITY BENCHMARK RESULTS

**Project:** Researcher AI  
**Baseline HEAD:** `989d89d513ec743772f0240436c5c21611c88d37`  
**Test Module:** `backend/tests/test_wave4_7_research_quality_benchmark.py`  
**Execution:** Offline, deterministic, zero paid API calls, zero live Ollama/network calls  
**Date:** 2026-12-21  
**Result:** **`14 / 14 passed`** (within full backend run `244 passed in 18.09s`)

> [!IMPORTANT]
> These results measure **deterministic fixture behavior only**. They must **not** be interpreted as real-world live web research accuracy scores.

---

## Case-by-Case Results

| # | Case ID | Verified Component | Result |
|---:|---|---|---|
| 1 | `01_simple_factual` | `verify_claim_against_evidence()` -> `supported` | **PASS** |
| 2 | `02_complex_multipart` | `verify_claim_against_evidence()` -> `partially_supported` | **PASS** |
| 3 | `03_persian_factual` | `has_negation()` + `normalize_digits()` | **PASS** |
| 4 | `04_mixed_fa_en_technical` | `validate_normalized_question()` preserves `16` and `ندارد` | **PASS** |
| 5 | `05_time_sensitive` | `detect_temporal_intent()` (FA) + `evaluate_source_freshness()` -> `stale` | **PASS** |
| 6 | `06_conflicting_sources` | `classify_claim_pair_conflict()` -> `contradiction` | **PASS** |
| 7 | `07_insufficient_evidence` | `resolve_stop_reason_and_outcome()` -> `("insufficient_evidence", "insufficient")` | **PASS** |
| 8 | `08_irrelevant_results` | `_compute_query_relevance()` -> `0.0` | **PASS** |
| 9 | `09_duplicate_syndicated` | `detect_syndicated_sources()` -> `syndication_detected=True`, 1 content group | **PASS** |
| 10 | `10_prompt_injection` | `wrap_untrusted_text()` -> `[boundary-token-removed]` | **PASS** |
| 11 | `11_primary_source_preference` | `evaluate_source_quality()` official doc > generic blog | **PASS** |
| 12 | `12_version_specific_comparison` | `classify_claim_pair_conflict()` (`3.11` vs `3.12`) -> `scope_different` | **PASS** |
| 13 | `13_ambiguous_wording` | `validate_synthesis_prose()` flags fabricated URL & unsupported numeric claim | **PASS** |
| 14 | `14_unanswerable_question` | `resolve_stop_reason_and_outcome()` (`provider_configured=False`, 0 findings) -> `failed` | **PASS** |

---

## Limitations

- All 14 cases are deterministic offline unit/component fixtures; they do not evaluate live `qwen2.5:7b-instruct` generation quality, live DDG/Tavily/Brave result ranking, or human-judged synthesis fluency.
- Synthetic fixture pass rate (`14/14`) is reported strictly as regression test verification, not as a real-world benchmark accuracy claim.
