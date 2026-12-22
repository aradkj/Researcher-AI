# Phase 5.17 — Wave 5.0.2: Benchmark V7 Results

**Test Module:** `backend/tests/test_wave5_0_2_multi_evidence_benchmark_v7.py`  
**Full Suite Command:** `pytest -m "not live" --cov=app --cov-report=term-missing -q` → **`494 passed in 27.63s`**, **90% total coverage**  
**External Boundaries Stubbed:** Ollama HTTP transport & search/fetch only — **never** `SemanticReasoningEngine`.

---

## 1. Honest Count & Execution-Level Breakdown

| Section | Numbered IDs | Execution Level | Result |
|---|---|---|---|
| Multi-Evidence Resolution, Ordering, Dedup & Missing IDs | `01`–`12` (12 IDs) | `unit` | **PASS** |
| Cross-Source Claim Aggregation Matrix | `13`–`26` (14 IDs) | `unit` | **PASS** |
| Multi-Evidence Node Execution & `contested` Preservation | `27`–`30` (4 IDs) | `component` | **PASS** |
| Mixed Verified & Unverified Evidence | `31`–`32` (2 IDs) | `component` | **PASS** |
| Fair Round-Robin Scheduling Within Budget | `33`–`36` (4 IDs) | `component` | **PASS** |
| Exact Accounting Beyond 50-Record Storage Limit (55 pairs) | `37`–`42` (6 IDs) | `component` | **PASS** |
| Configured Budgets (`1`, `12`, `40`, `50`) | `43`–`46` (4 IDs) | `component` | **PASS** |
| Model Readiness Helper | `47`–`50` (4 IDs) | `unit` | **PASS** |
| Readiness & Status End-to-End Node Matrix | `51`–`57` (7 IDs) | `component` | **PASS** |
| Cancellation Propagation (`CancelledError` & Pre-cancel) | `58`–`61` (4 IDs) | `component` | **PASS** |
| Full Compiled LangGraph Multi-Source & Unavailable Runs | `62`–`76` (15 IDs) | `langgraph_integration` | **PASS** |
| **Total** | **76 numbered IDs (`01`–`76`)** | `unit` / `component` / `langgraph_integration` | **PASS** |

*(Total backend offline test count increased from `460` in Wave 5.0.1 to **`494`** in Wave 5.0.2 — `+34` Pytest test items representing `76` numbered scenarios.)*

---

## 2. Initial Failures Caught & Reconciled

All 3 initial failures in Benchmark V7 were test-fixture issues confirming strict production behavior:

1. `test_v7_full_graph_multi_source_support_and_metadata_62_to_68`: The fake Ollama transport accidentally extracted `"supports"` from the prompt instruction text rather than the evidence excerpt; the verbatim span validator correctly rejected it (`status="failed"`). Fixed the fake transport to slice after `UNTRUSTED_EVIDENCE_EXCERPT_`.
2. `test_v7_multi_evidence_contested_preserved_27_to_30`: Confirmed our hard-constraint rule keeps `finding["verification_status"] == "unsupported"` when deterministic verification has zero lexical overlap, while `claim_aggregations[0]["aggregated_status"] == "contested"` preserves both supporting and contradicting LLM evidence IDs.
3. `test_v7_fairness_round_robin_budget_33_to_36`: Distinct non-overlapping evidence text used so `f1` and `f2` genuinely had `2 + 2 = 4` linked pairs, proving exact round-robin scheduling (`f1`, then `f2`).
