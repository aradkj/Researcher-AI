# PHASE 5.12 — WAVE 4.8: RESEARCH QUALITY BENCHMARK V2 RESULTS

**Project:** Researcher AI  
**Baseline HEAD:** `71d3aa4c873453c0c59b6ebdabbf414f222b65de`  
**Test Module:** `backend/tests/test_wave4_8_benchmark_v2.py`  
**Execution:** Offline, deterministic, zero paid API calls, zero live network/Ollama calls  
**Date:** 2026-12-21  
**Result:** **`24 / 24 passed`** (within full backend suite `275 passed in 21.17s`)

> [!IMPORTANT]
> These results measure **deterministic offline fixtures only**. They must **not** be presented as real-world live research accuracy or scientific-grade verification scores.

---

## Scenario-by-Scenario Results (24 Scenarios)

| # | Scenario ID | Level | Verified Capability | Result |
|---:|---|---|---|---|
| 1 | `01_simple_factual` | unit | Supported claim verification | **PASS** |
| 2 | `02_multipart_technical` | unit | Partial clause support | **PASS** |
| 3 | `03_persian_factual` | unit | Persian digit normalization & hedging | **PASS** |
| 4 | `04_mixed_fa_en_technical` | unit | Question negation/version preservation | **PASS** |
| 5 | `05_negation_sensitive` | unit | Persian negation without false positive | **PASS** |
| 6 | `06_version_specific_comparison` | unit | Disjoint version scope (`3.11` vs `3.12`) | **PASS** |
| 7 | `07_current_information_stale` | integration | Stale penalty + cap `<= 0.69` | **PASS** |
| 8 | `08_historical_research` | integration | Historical source not penalized for age | **PASS** |
| 9 | `09_contradictory_sources` | unit | Same-scope numeric contradiction | **PASS** |
| 10 | `10_insufficient_evidence` | integration | `insufficient_evidence` outcome | **PASS** |
| 11 | `11_unanswerable_no_provider` | integration | `provider_unconfigured` / `failed` | **PASS** |
| 12 | `12_irrelevant_search_results` | unit | Zero relevance on unrelated doc | **PASS** |
| 13 | `13_syndicated_sources` | unit | Near-duplicate syndication detection | **PASS** |
| 14 | `14_primary_source_preference` | unit | Official docs outrank generic blog | **PASS** |
| 15 | `15_long_document_extraction` | unit | Intro + conclusion chunk selection | **PASS** |
| 16 | `16_unsupported_numeric_claim` | unit | Ungrounded numeric literal flagged | **PASS** |
| 17 | `17_fabricated_url` | unit | Unretrieved URL flagged | **PASS** |
| 18 | `18_numeric_unit_mismatch` | unit | `3 years` vs `3 seconds` mismatch | **PASS** |
| 19 | `19_unsupported_qualitative_claim` | unit | Qualitative overclaim flagged | **PASS** |
| 20 | `20_prompt_injection_boundary` | unit | Fullwidth delimiter neutralization | **PASS** |
| 21 | `21_provider_fallback_failure` | integration | Empty → transient failure raises | **PASS** |
| 22 | `22_secret_error_sanitization` | unit | Bare `api_key=` and `Bearer` scrubbed | **PASS** |
| 23 | `23_partial_with_existing_findings` | integration | `provider_unconfigured` → `partial` | **PASS** |
| 24 | `24_report_cross_format_consistency` | integration | RTL HTML + JSON partition + MD freshness | **PASS** |

## Separate Full-Graph Tests
In addition to the 24 scenarios above, `backend/tests/test_wave4_8_reliability_and_traceability.py::test_full_langgraph_successful_and_insufficient_and_unconfigured_flows` exercises the complete compiled `build_research_graph()` workflow across 3 end-to-end paths (successful, unconfigured provider, empty search).
