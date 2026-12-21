# PHASE 5.14 — WAVE 4.9.1: BENCHMARK V4 RESULTS

**Project:** Researcher AI  
**Baseline HEAD:** `8b16c4c30e5599a5cdf7483988dcc2faa87260b2`  
**Test Module:** `backend/tests/test_wave4_9_1_benchmark_v4.py`  
**Result:** **`42 / 42 passed`** (within full backend run `354 passed in 19.52s`)

> [!IMPORTANT]
> All 42 cases run **offline** on deterministic fixtures. They validate rule-based verification and graph integration behavior and do **not** represent live web accuracy or neural semantic entailment.

## Cases 01–09: Fail-Closed `excerpt_verified` Matrix (`unit`)

| # | Case ID | Input `excerpt_verified` | Expected `supported`? | Result |
|---:|---|---|---:|---|
| 1 | `01_ev_true` | `True` | Yes | **PASS** |
| 2 | `02_ev_false` | `False` | No | **PASS** |
| 3 | `03_ev_missing` | *(omitted)* | No | **PASS** |
| 4 | `04_ev_null` | `None` | No | **PASS** |
| 5 | `05_ev_empty_str` | `""` | No | **PASS** |
| 6 | `06_ev_str_true` | `"true"` | No | **PASS** |
| 7 | `07_ev_str_yes` | `"yes"` | No | **PASS** |
| 8 | `08_ev_int_one` | `1` | No | **PASS** |
| 9 | `09_ev_int_zero` | `0` | No | **PASS** |

## Cases 10–39: Attribution, Overclaims, Truncation & Compatibility (`unit` / `component`)

| # | Case ID | Level | Result |
|---:|---|---|---|
| 10 | `10_malformed_non_dict_evidence` | `unit` | **PASS** |
| 11 | `11_valid_url_no_verified_excerpt` | `unit` | **PASS** |
| 12 | `12_verified_excerpt_irrelevant_to_claim` | `unit` | **PASS** |
| 13 | `13_compound_claim_partial_support` | `unit` | **PASS** |
| 14 | `14_compound_claim_full_support` | `unit` | **PASS** |
| 15 | `15_causal_overclaim_from_correlation` | `unit` | **PASS** |
| 16 | `16_comparative_overclaim_unverified` | `unit` | **PASS** |
| 17 | `17_universal_guarantee_overclaim` | `unit` | **PASS** |
| 18 | `18_numeric_coincidence_unrelated_source` | `unit` | **PASS** |
| 19 | `19_unit_mismatch_seconds_vs_years` | `unit` | **PASS** |
| 20 | `20_bound_mismatch_at_least_vs_up_to` | `unit` | **PASS** |
| 21 | `21_persian_mixed_technical_claim` | `unit` | **PASS** |
| 22 | `22_persian_negation_preserved` | `unit` | **PASS** |
| 23 | `23_version_specific_disjoint_not_contradicted` | `unit` | **PASS** |
| 24 | `24_contradictory_evidence_preserved` | `unit` | **PASS** |
| 25 | `25_stale_source_penalized_for_current` | `component` | **PASS** |
| 26 | `26_future_date_not_counted_fresh` | `component` | **PASS** |
| 27 | `27_duplicate_publisher_syndication` | `component` | **PASS** |
| 28 | `28_zero_claims_completeness` | `unit` | **PASS** |
| 29 | `29_one_claim_completeness` | `unit` | **PASS** |
| 30 | `30_exact_40_claims_complete` | `unit` | **PASS** |
| 31 | `31_41_claims_truncated_incomplete` | `unit` | **PASS** |
| 32 | `32_120_claims_bounded_and_consistent` | `unit` | **PASS** |
| 33 | `33_duplicate_claims_counted_deterministically` | `unit` | **PASS** |
| 34 | `34_cross_format_truncation_consistency` | `component` | **PASS** |
| 35 | `35_legacy_report_compatibility` | `component` | **PASS** |
| 36 | `36_unknown_status_fails_closed` | `component` | **PASS** |
| 37 | `37_malformed_claim_whitespace_only` | `unit` | **PASS** |
| 38 | `38_negative_and_decimal_numbers` | `unit` | **PASS** |
| 39 | `39_currency_unit_distinction` | `unit` | **PASS** |

## Cases 40–42: Full Compiled LangGraph Executions (`langgraph_integration`)

| # | Test Function | Result |
|---:|---|---|
| 40 | `test_40_full_graph_unverified_excerpt_fails_closed` | **PASS** |
| 41 | `test_41_full_graph_truncated_synthesis_validation_disclosed` | **PASS** |
| 42 | `test_42_full_graph_contradicted_sources_never_marked_established` | **PASS** |
