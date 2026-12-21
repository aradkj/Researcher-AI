# PHASE 5.13 — WAVE 4.9: BENCHMARK V3 RESULTS

**Project:** Researcher AI  
**Baseline HEAD:** `13e13add7746de2611628903f41542b2bfb3aaf5`  
**Test Module:** `backend/tests/test_wave4_9_benchmark_v3.py`  
**Result:** **`37 / 37 passed`** (32 parametrized scenarios + 5 distinct full LangGraph runs, within full suite `312 passed in 22.16s`)

> [!IMPORTANT]
> All scenarios execute **offline** with deterministic fixtures. Results validate implementation behavior only and must **not** be interpreted as real-world live web research accuracy.

## Scenarios 01–32 (Honest Test-Level Labels)

| # | Scenario ID | Actual Test Level | Result |
|---:|---|---|---|
| 1 | `01_simple_supported_claim` | `unit` | **PASS** |
| 2 | `02_unsupported_factual_claim` | `unit` | **PASS** |
| 3 | `03_partially_supported_claim` | `unit` | **PASS** |
| 4 | `04_contradicted_claim` | `unit` | **PASS** |
| 5 | `05_persian_factual_claim` | `unit` | **PASS** |
| 6 | `06_mixed_fa_en_technical` | `unit` | **PASS** |
| 7 | `07_negation_sensitive_claim` | `unit` | **PASS** |
| 8 | `08_version_specific_claim` | `unit` | **PASS** |
| 9 | `09_historical_research` | `unit` | **PASS** |
| 10 | `10_current_stale_evidence` | `component_integration` | **PASS** |
| 11 | `11_recent_mixed_freshness` | `component_integration` | **PASS** |
| 12 | `12_unknown_publication_dates` | `component_integration` | **PASS** |
| 13 | `13_future_publication_dates` | `component_integration` | **PASS** |
| 14 | `14_numeric_mismatch` | `unit` | **PASS** |
| 15 | `15_unit_mismatch` | `unit` | **PASS** |
| 16 | `16_bound_mismatch` | `unit` | **PASS** |
| 17 | `17_unrelated_source_same_number` | `unit` | **PASS** |
| 18 | `18_unrelated_high_lexical_overlap` | `unit` | **PASS** |
| 19 | `19_qualitative_overclaim` | `unit` | **PASS** |
| 20 | `20_unsupported_causal_claim` | `unit` | **PASS** |
| 21 | `21_invalid_citation` | `unit` | **PASS** |
| 22 | `22_valid_citation_insufficient_attribution` | `unit` | **PASS** |
| 23 | `23_multiple_evidence_supporting_one_claim` | `unit` | **PASS** |
| 24 | `24_contradictory_evidence_diff_sources` | `unit` | **PASS** |
| 25 | `25_prompt_injection_boundary` | `unit` | **PASS** |
| 26 | `26_unicode_delimiter_spoofing` | `unit` | **PASS** |
| 27 | `27_provider_fallback_failure` | `component_integration` | **PASS** |
| 28 | `28_secret_sanitization` | `unit` | **PASS** |
| 29 | `29_partial_with_existing_findings` | `component_integration` | **PASS** |
| 30 | `30_cross_format_report_consistency` | `component_integration` | **PASS** |
| 31 | `31_legacy_report_compatibility` | `component_integration` | **PASS** |
| 32 | `32_complete_claim_trace_preservation` | `component_integration` | **PASS** |

## Scenarios 33–37 (Full Compiled LangGraph Executions)

| # | Test Function | Actual Test Level | Result |
|---:|---|---|---|
| 33 | `test_33_full_graph_successful_execution` | `langgraph_integration` | **PASS** |
| 34 | `test_34_full_graph_insufficient_evidence_execution` | `langgraph_integration` | **PASS** |
| 35 | `test_35_full_graph_provider_unconfigured_execution` | `langgraph_integration` | **PASS** |
| 36 | `test_36_full_graph_cancelled_execution` | `langgraph_integration` | **PASS** |
| 37 | `test_37_full_graph_partial_max_iterations_execution` | `langgraph_integration` | **PASS** |
